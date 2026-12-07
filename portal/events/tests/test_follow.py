"""Veranstaltungen folgen (Stern, ADR 0033) und ICS-Anhänge für externe Teilnehmer."""

from __future__ import annotations

import pytest
from django.core import mail
from django.urls import reverse
from icalendar import Calendar

from portal.events import calendar, guests, notices, services
from portal.events.models import Event, EventFollow, Guest, ParticipationStatus, TargetGroup, TargetMode
from portal.events.tests.test_calendar import take_part
from portal.events.tests.test_guests import DATA
from portal.privacy import services as privacy

from .conftest import event_type, make_member, make_occurrence

pytestmark = pytest.mark.django_db


def adults_only(**extra) -> Event:
    event = Event.objects.create(title="Kreismeisterschaft", event_type=event_type("Wettkampf"), **extra)
    TargetGroup.objects.create(event=event, min_age=18)
    return event


def vevents(content: bytes) -> dict[str, dict]:
    return {str(e["summary"]): e for e in Calendar.from_ical(content).walk("VEVENT")}


def test_followed_event_shows_under_for_me_and_filter(client, parent, child):
    event = adults_only()
    occurrence = make_occurrence(event, in_days=4)
    make_occurrence(in_days=5)  # Training ohne Zielgruppe: passt immer
    client.force_login(parent)
    entries = client.get(reverse("agenda")).context["page"].object_list
    assert [e.occurrence.event.title for e in entries] == ["Training"]

    response = client.post(
        reverse("event_follow", args=[occurrence.pk, child.pk]), {"folgen": "1", "next": reverse("agenda")}
    )
    assert response.status_code == 302 and response.url == reverse("agenda")
    assert services.is_following(child, event)
    page = client.get(reverse("agenda"))
    assert [e.occurrence.event.title for e in page.context["page"].object_list] == ["Kreismeisterschaft", "Training"]
    assert 'aria-pressed="true"' in page.content.decode()
    gefolgt = client.get(reverse("agenda"), {"f": "1", "fuer_mich": "1", "gefolgt": "1"}).context["page"]
    assert [e.occurrence.event.title for e in gefolgt.object_list] == ["Kreismeisterschaft"]

    for evil in ("/\\evil.example", "https://evil.example/", "//evil.example"):
        response = client.post(reverse("event_follow", args=[occurrence.pk, child.pk]), {"folgen": "1", "next": evil})
        assert response.url == reverse("agenda")
    client.post(reverse("event_follow", args=[occurrence.pk, child.pk]), {"folgen": "0"})
    assert not services.is_following(child, event)


def test_follow_only_own_members(client, parent, child):
    other = make_member("Ole", age=9)
    occurrence = make_occurrence()
    client.force_login(parent)
    assert client.post(reverse("event_follow", args=[occurrence.pk, other.pk]), {"folgen": "1"}).status_code == 403
    assert not EventFollow.objects.exists()
    client.logout()
    response = client.post(reverse("event_follow", args=[occurrence.pk, child.pk]), {"folgen": "1"})
    assert response.status_code == 302 and "login" in response.url
    assert not EventFollow.objects.exists()


def test_followed_occurrences_tentative_in_feed(parent, child):
    event = adults_only()
    upcoming = make_occurrence(event, in_days=4)
    registered = make_occurrence(event, in_days=6)
    cancelled = make_occurrence(event, in_days=8)
    make_occurrence(event, in_days=-3)  # vergangen und nicht angemeldet: nicht im Abo
    take_part(registered, child)
    services.cancel(cancelled, notify=False)
    services.set_follow(child, event, True)
    feed = calendar.feeds(parent)[0].feed
    entries = vevents(calendar.render(feed, "Termine von Mia"))
    assert set(entries) == {
        "Kreismeisterschaft (unter Vorbehalt)",
        "Kreismeisterschaft",
        "Abgesagt: Kreismeisterschaft",
    }
    tentative = entries["Kreismeisterschaft (unter Vorbehalt)"]
    assert tentative["status"] == "TENTATIVE" and tentative["transp"] == "TRANSPARENT"
    assert tentative.decoded("dtstart") == upcoming.starts_at
    assert entries["Kreismeisterschaft"]["status"] == "CONFIRMED"


def test_registration_open_reaches_followers_who_may_register(parent, child, django_capture_on_commit_callbacks):
    required = adults_only()
    make_occurrence(required, in_days=10)
    recommended = adults_only(target_mode=TargetMode.RECOMMENDED)
    recommended.title = "Offenes Turnier"
    recommended.save()
    make_occurrence(recommended, in_days=12)
    services.set_follow(child, required, True)
    services.set_follow(child, recommended, True)
    with django_capture_on_commit_callbacks(execute=True):
        notices.notify_registration_open()
    # Vorgabe: Mia kann sich nicht selbst anmelden, also keine Nachricht; Empfehlung: schon
    assert [m.subject.split("] ")[-1] for m in mail.outbox] == ["Anmeldung offen: Offenes Turnier"]


def test_privacy_export_and_delete(child):
    event = adults_only()
    services.set_follow(child, event, True)
    assert privacy.export_member(child)["Gefolgte Veranstaltungen"][0]["Veranstaltung"] == "Kreismeisterschaft"
    child.delete()
    assert not EventFollow.objects.exists()


# ICS-Anhänge für externe Teilnehmer

GUEST = DATA


def ics_of(message) -> bytes:
    (name, content, mimetype) = message.attachments[0]
    assert name == "termine.ics" and mimetype.startswith("text/calendar")
    return content.encode() if isinstance(content, str) else content


def test_guest_mails_carry_ics(client, django_capture_on_commit_callbacks):
    event = Event.objects.create(title="Randori-Lehrgang", guests_welcome=True, capacity=5, location="Halle 1")
    guests.enable_link(event)
    first, second = make_occurrence(event, in_days=5), make_occurrence(event, in_days=12)
    with django_capture_on_commit_callbacks(execute=True):
        guest = guests.register(event, GUEST, [first])
    assert not mail.outbox[0].attachments  # „Bitte bestätigen“: Platz noch nicht sicher

    with django_capture_on_commit_callbacks(execute=True):
        guests.confirm(guest)
        guests.confirm(Guest.objects.get(pk=guest.pk))  # Doppelklick: nur eine Mail
    assert [m.subject.split("] ")[-1] for m in mail.outbox[1:]] == ["Angemeldet: Randori-Lehrgang"]
    welcome = mail.outbox[-1]
    assert welcome.subject.endswith("Angemeldet: Randori-Lehrgang") and "termine.ics" in welcome.body
    entry = vevents(ics_of(welcome))["Randori-Lehrgang"]
    assert str(entry["location"]) == "Halle 1"
    assert str(entry["url"]) == guests.page_url(guest)
    uid = str(entry["uid"])

    with django_capture_on_commit_callbacks(execute=True):
        guests.add(guest, second)
    added = mail.outbox[-1]
    assert "Angemeldet: Randori-Lehrgang am" in added.subject
    assert list(vevents(ics_of(added))) == ["Randori-Lehrgang"]

    with django_capture_on_commit_callbacks(execute=True):
        services.cancel(first)
    cancelled = vevents(ics_of(mail.outbox[-1]))["Abgesagt: Randori-Lehrgang"]
    assert cancelled["status"] == "CANCELLED" and str(cancelled["uid"]) == uid  # ersetzt den Eintrag


def test_promoted_guest_gets_ics(child, parent, django_capture_on_commit_callbacks):
    event = Event.objects.create(title="Randori-Lehrgang", guests_welcome=True, capacity=1)
    guests.enable_link(event)
    occurrence = make_occurrence(event, in_days=5)
    first = services.register(occurrence, child, parent)
    guest = guests.register(event, GUEST, [occurrence])
    guests.confirm(guest)
    assert guest.participations.get().status == ParticipationStatus.WAITLIST
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        services.unregister(first, parent)
    assert list(vevents(ics_of(mail.outbox[-1]))) == ["Randori-Lehrgang"]
