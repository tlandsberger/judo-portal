from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from icalendar import Calendar

from portal.core.models import AuditEntry
from portal.events import calendar, services
from portal.events.models import CalendarFeed, Event, Participation, ParticipationStatus
from portal.members.models import LinkKind, MemberLink
from portal.privacy import services as privacy

from .conftest import make_member, make_occurrence, make_trainer, make_user, role

pytestmark = pytest.mark.django_db


def family():
    """Mutter mit eigenem Profil und Tochter Mia (10); Vater ebenfalls erziehungsberechtigt."""
    mother, father = make_user("mama@example.org"), make_user("papa@example.org")
    own = make_member("Maria", last_name="Muster", age=40)
    mia = make_member("Mia", last_name="Muster", age=10)
    MemberLink.objects.create(user=mother, member=own, kind=LinkKind.SELF)
    for parent in (mother, father):
        MemberLink.objects.create(user=parent, member=mia, kind=LinkKind.GUARDIAN)
    return mother, father, own, mia


def take_part(occurrence, member, status=ParticipationStatus.REGISTERED, role_name="Teilnehmer"):
    return Participation.objects.create(occurrence=occurrence, member=member, role=role(role_name), status=status)


def events_of(content: bytes) -> dict[str, dict]:
    parsed = Calendar.from_ical(content)
    return {str(e["summary"]): e for e in parsed.walk("VEVENT")}


def test_one_feed_per_user_and_member(client):
    mother, father, _own, _mia = family()
    rows = calendar.feeds(mother)
    assert [row.title for row in rows] == ["Meine Termine", "Termine von Mia"]
    assert rows[0].webcal_url.startswith("webcal://") and rows[0].url.endswith(".ics")
    papa = calendar.feeds(father)
    assert [row.title for row in papa] == ["Termine von Mia"]
    assert papa[0].feed.token != rows[1].feed.token  # eigener Link je Elternteil
    assert calendar.feeds(mother)[1].feed == rows[1].feed  # bleibt beim erneuten Aufruf

    client.force_login(mother)
    page = client.get(reverse("calendar_subscribe")).content.decode()
    assert "Termine von Mia" in page and rows[1].url in page


def test_feed_content(client):
    mother, _, own, mia = family()
    training = make_occurrence(in_days=2)
    training.note = "Bitte Trinkflasche mitbringen"
    training.save()
    full = make_occurrence(Event.objects.create(title="Lehrgang", location="Halle 2"), in_days=5)
    cancelled = make_occurrence(Event.objects.create(title="Turnier"), in_days=8)
    old = make_occurrence(Event.objects.create(title="Uralt"), in_days=-200)
    recent = make_occurrence(Event.objects.create(title="Neulich"), in_days=-100)
    gone = make_occurrence(Event.objects.create(title="Abgemeldet"), in_days=4)
    take_part(training, mia)
    take_part(full, mia, ParticipationStatus.WAITLIST)
    take_part(cancelled, mia)
    take_part(old, mia)
    take_part(recent, mia)
    take_part(gone, mia, ParticipationStatus.CANCELLED)
    take_part(training, own)  # gehört ins Abo der Mutter, nicht in Mias
    services.cancel(cancelled, notify=False)

    feed = calendar.feeds(mother)[1].feed
    response = client.get(reverse("calendar_feed", args=[feed.token]))  # ohne Login
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/calendar")
    parsed = Calendar.from_ical(response.content)
    assert str(parsed["x-wr-calname"]) == "Termine von Mia – Wedeler TSV Judo"
    entries = events_of(response.content)
    assert set(entries) == {"Training", "Lehrgang (Warteliste)", "Abgesagt: Turnier", "Neulich"}
    assert entries["Abgesagt: Turnier"]["status"] == "CANCELLED"
    assert str(entries["Lehrgang (Warteliste)"]["location"]) == "Halle 2"
    description = str(entries["Training"]["description"])
    assert "Trinkflasche" in description and "Abmelden bis" in description
    assert str(entries["Training"]["url"]).endswith(reverse("occurrence_detail", args=[training.pk]))
    assert entries["Training"].decoded("dtstart") == training.starts_at
    assert "Maria" not in response.content.decode()  # keine Daten anderer Personen
    feed.refresh_from_db()
    assert feed.last_fetched_at is not None


def test_team_role_in_title():
    trainer = make_trainer()
    member = trainer.member_links.get().member
    take_part(make_occurrence(), member, role_name="Co-Trainer")
    entries = events_of(calendar.render(calendar.feeds(trainer)[0].feed, "Meine Termine"))
    assert set(entries) == {"Training (Co-Trainer)"}
    assert "Abmelden bis" not in str(entries["Training (Co-Trainer)"]["description"])


def test_feed_ends_with_the_link(client):
    mother, father, _, mia = family()
    feed = calendar.feeds(father)[0].feed
    url = reverse("calendar_feed", args=[feed.token])
    assert client.get(url).status_code == 200
    MemberLink.objects.filter(user=father, member=mia).delete()
    assert client.get(url).status_code == 404
    assert client.get(reverse("calendar_feed", args=["unbekannt"])).status_code == 404
    assert client.post(reverse("calendar_feed", args=[calendar.feeds(mother)[0].feed.token])).status_code == 405


def test_feed_ends_when_child_turns_18(client):
    mother, _, _, mia = family()
    feed = calendar.feeds(mother)[1].feed
    mia.birth_date = timezone.localdate() - timedelta(days=18 * 366)
    mia.save()
    assert client.get(reverse("calendar_feed", args=[feed.token])).status_code == 404


def test_renew_link_only_own_and_only_after_confirming(client):
    mother, father, _, _ = family()
    mine, papas = calendar.feeds(mother)[1].feed, calendar.feeds(father)[0].feed
    old_url = reverse("calendar_feed", args=[mine.token])
    client.force_login(mother)
    response = client.post(reverse("calendar_renew", args=[mine.pk]))  # ohne JavaScript: erst der Dialog
    assert response.status_code == 200 and "Neuen Link erzeugen?" in response.content.decode()
    assert client.get(old_url).status_code == 200
    response = client.post(reverse("calendar_renew", args=[mine.pk]), {"confirmed": "1"})
    assert response.status_code == 302
    assert client.get(old_url).status_code == 404
    papas.refresh_from_db()
    assert client.get(reverse("calendar_feed", args=[papas.token])).status_code == 200  # Vater behält seinen Link
    assert AuditEntry.objects.filter(action="calendar_feed_renew", user_id=mother.pk).exists()
    assert client.post(reverse("calendar_renew", args=[papas.pk]), {"confirmed": "1"}).status_code == 404


def test_hint_on_agenda_until_dismissed_or_subscribed(client):
    mother, father, _, _ = family()
    nobody = make_user("ohne@example.org")
    client.force_login(nobody)
    page = client.get(reverse("agenda")).content.decode()
    assert "Termine im eigenen Kalender" not in page and "Kalender abonnieren" not in page

    client.force_login(mother)
    page = client.get(reverse("agenda")).content.decode()
    assert "Termine im eigenen Kalender" in page and reverse("calendar_subscribe") in page
    response = client.post(reverse("calendar_hint_dismiss"))
    assert response.status_code == 302
    page = client.get(reverse("agenda")).content.decode()
    assert "Termine im eigenen Kalender" not in page
    assert "Kalender abonnieren" in page  # bleibt im Menü

    assert calendar.show_hint(father)
    client.get(reverse("calendar_feed", args=[calendar.feeds(father)[0].feed.token]))
    assert not calendar.show_hint(father)  # abonniert: kein Hinweis mehr


def test_privacy_export_and_deletion():
    mother, _, _, mia = family()
    calendar.feeds(mother)
    calendar.dismiss_hint(mother)
    data = privacy.export_user(mother)
    assert [row["Mitglied"] for row in data["Kalender-Abos"]] == ["Maria Muster", "Mia Muster"]
    assert data["Hinweis auf das Kalender-Abo ausgeblendet"]
    assert "token" not in str(data).lower()
    mia.delete()
    assert CalendarFeed.objects.filter(user=mother).count() == 1


def test_moved_occurrence_shows_new_time():
    mother, _, _, mia = family()
    training = make_occurrence()
    take_part(training, mia)
    feed = calendar.feeds(mother)[1].feed
    training.starts_at += timedelta(hours=2)
    training.ends_at += timedelta(hours=2)
    training.save()
    event = events_of(calendar.render(feed, "Termine von Mia"))["Training"]
    assert event.decoded("dtstart") == training.starts_at
    assert "last-modified" not in event
