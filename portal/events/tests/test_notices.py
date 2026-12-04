"""Benachrichtigungen rund um Termine (ohne Gerät für Push-Benachrichtigungen landen sie per Mail)."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from django.core import mail
from django.utils import timezone

from portal.events import notices, services
from portal.events.models import Event, ParticipationStatus, TargetGroup
from portal.members.models import LinkKind, MemberLink
from portal.notifications import services as notifications
from portal.notifications.models import SentNotification
from portal.notifications.services import Action

from .conftest import event_type, make_member, make_occurrence, make_user, role

pytestmark = pytest.mark.django_db


@pytest.fixture
def run(django_capture_on_commit_callbacks):
    """Führt einen Job aus und verschickt die Nachrichten (nach dem Commit)."""

    def runner(job, *args, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            job(*args, **kwargs)

    return runner


def competition(**extra) -> Event:
    return Event.objects.create(title="Kinderwettkampf", event_type=event_type("Wettkampf"), **extra)


def subjects() -> list[str]:
    return [m.subject.removeprefix("[Wedeler TSV Judo] ") for m in mail.outbox]


def test_registration_open_once_for_matching_members(run, parent, child):
    occurrence = make_occurrence(competition(), in_days=10)
    run(notices.notify_registration_open)
    run(notices.notify_registration_open)
    assert subjects() == ["Anmeldung offen: Kinderwettkampf"]
    assert mail.outbox[0].to == [parent.email]
    assert "Für Mia ist die Anmeldung" in mail.outbox[0].body
    assert SentNotification.objects.get().key == f"registration_open:{occurrence.pk}:{parent.pk}"


def test_registration_open_skips_series_registered_unmatched_and_closed(run, parent, child):
    training = Event.objects.create(title="Training")
    plan = training.schedules.create(weekday=0, start_time=time(17), end_time=time(18), valid_from=timezone.localdate())
    make_occurrence(training, in_days=2, schedule=plan)
    adults = competition()
    TargetGroup.objects.create(event=adults, name="Erwachsene", min_age=18)
    make_occurrence(adults, in_days=5)
    later = make_occurrence(competition(), in_days=10)
    later.registration_opens_at = later.starts_at - timedelta(days=3)
    later.save()
    registered = make_occurrence(competition(), in_days=6)
    services.register(registered, child, parent)
    run(notices.notify_registration_open)
    assert mail.outbox == []
    run(notices.notify_registration_open, now=later.starts_at - timedelta(days=2))
    assert subjects() == ["Anmeldung offen: Kinderwettkampf"]


def test_one_message_for_two_children_without_button(run, parent, child, monkeypatch):
    sibling = make_member("Ole", age=8)
    MemberLink.objects.create(user=parent, member=sibling, kind=LinkKind.GUARDIAN)
    make_occurrence(competition(), in_days=10)
    captured = []
    monkeypatch.setattr(notifications, "notify", lambda user, **kwargs: captured.append(kwargs) or True)
    notices.notify_registration_open()
    [message] = captured
    assert "Für Mia und Ole" in message["body"] or "Für Ole und Mia" in message["body"]
    assert message["actions"] == []


def test_register_button(parent, child):
    occurrence = make_occurrence(competition(), in_days=10)
    token = Action("register", "Anmelden", {"o": occurrence.pk, "m": child.pk}).token(parent)
    result = notifications.run_action(token)
    assert result.ok and "Mia ist für Kinderwettkampf angemeldet" in result.message
    assert occurrence.participations.get().status == ParticipationStatus.REGISTERED
    # fremdes Kind, Pflichtgewicht, geschlossene Anmeldung
    stranger = make_user("fremd@example.org")
    assert not notifications.run_action(Action("register", "x", {"o": occurrence.pk, "m": child.pk}).token(stranger)).ok
    weighed = make_occurrence(competition(weight_required=True), in_days=10)
    result = notifications.run_action(Action("register", "x", {"o": weighed.pk, "m": child.pk}).token(parent))
    assert not result.ok and result.url.endswith(f"/anmelden/{child.pk}/")
    closed = make_occurrence(competition(), in_days=10, registration_closes_at=timezone.now() - timedelta(hours=1))
    result = notifications.run_action(Action("register", "x", {"o": closed.pk, "m": child.pk}).token(parent))
    assert not result.ok and "geschlossen" in result.message


def test_deadline_reminder(run, parent, child):
    closes = timezone.now() + timedelta(hours=20)
    occurrence = make_occurrence(competition(), in_days=10, registration_closes_at=closes)
    run(notices.notify_registration_open)
    run(notices.notify_deadlines)
    assert subjects() == ["Anmeldung offen: Kinderwettkampf"]  # gerade erst informiert
    SentNotification.objects.update(created_at=timezone.now() - timedelta(hours=13))
    run(notices.notify_deadlines)
    run(notices.notify_deadlines)
    assert subjects()[1:] == ["Nur noch kurz: Kinderwettkampf"]
    assert "Mia ist noch nicht angemeldet" in mail.outbox[1].body
    services.register(occurrence, child, parent)
    assert len(mail.outbox) == 2


def test_confirm_hours_reminder_right_after_the_end(run, trainer):
    day = timezone.localdate() - timedelta(days=1)
    starts = timezone.make_aware(datetime.combine(day, time(17)))
    event = Event.objects.create(title="Training")
    occurrence = event.occurrences.create(starts_at=starts, ends_at=starts + timedelta(hours=1, minutes=30))
    team = services.set_team(occurrence, services.own_member(trainer), role("Trainer"))
    run(notices.notify_confirm_hours, now=starts + timedelta(hours=1, minutes=25))  # läuft noch
    assert mail.outbox == []
    run(notices.notify_confirm_hours, now=starts + timedelta(hours=1, minutes=30))  # gerade zu Ende
    assert subjects() == ["Stunden bestätigen"]
    run(notices.notify_confirm_hours, now=starts + timedelta(hours=3))
    assert subjects() == ["Stunden bestätigen"]  # nur einmal
    result = notifications.run_action(Action("confirm", "Bestätigen", {"p": team.pk}).token(trainer))
    assert result.ok and "90 Minuten" in result.message
    team.refresh_from_db()
    assert team.is_confirmed


def test_confirm_hours_reminder_also_for_late_occurrence(run, trainer):
    day = timezone.localdate() - timedelta(days=1)
    starts = timezone.make_aware(datetime.combine(day, time(20)))
    event = Event.objects.create(title="Training")
    occurrence = event.occurrences.create(starts_at=starts, ends_at=starts + timedelta(hours=1, minutes=30))
    services.set_team(occurrence, services.own_member(trainer), role("Trainer"))
    run(notices.notify_confirm_hours, now=occurrence.ends_at + timedelta(minutes=5))  # 21:35 Uhr, nicht erst morgens
    assert subjects() == ["Stunden bestätigen"]


def test_changed_notifies_participants_and_team_but_not_editor(run, parent, child, trainer, head):
    occurrence = make_occurrence(in_days=4)
    services.register(occurrence, child, parent)
    services.set_team(occurrence, services.own_member(trainer), role("Trainer"))
    occurrence.location = "Turnhalle Nord"
    run(services.update_occurrence, occurrence, ["location"], trainer)
    assert sorted(m.to[0] for m in mail.outbox) == [parent.email]
    assert "Turnhalle Nord" in mail.outbox[0].body
    occurrence.note = "Bitte Gürtel mitbringen"
    run(services.update_occurrence, occurrence, ["note"], head)
    assert len(mail.outbox) == 1  # nur der Hinweis: keine Nachricht


def test_promoted_button_unregisters(parent, child, django_capture_on_commit_callbacks):
    other_parent = make_user("zwei@example.org")
    other = make_member("Ben")
    MemberLink.objects.create(user=other_parent, member=other, kind=LinkKind.GUARDIAN)
    occurrence = make_occurrence(Event.objects.create(title="Lehrgang", event_type=event_type("Lehrgang"), capacity=1))
    first = services.register(occurrence, other, other_parent)
    second = services.register(occurrence, child, parent)
    with django_capture_on_commit_callbacks(execute=True):
        services.unregister(first, other_parent)
    assert subjects() == ["Nachgerückt: Lehrgang"]
    result = notifications.run_action(Action("unregister", "Doch absagen", {"p": second.pk}).token(parent))
    assert result.ok
    second.refresh_from_db()
    assert second.status == ParticipationStatus.CANCELLED
    assert not notifications.run_action(Action("unregister", "x", {"p": second.pk}).token(other_parent)).ok


def test_cancellation_names_the_day_in_subject(run, parent, child):
    start = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=4), time(17, 0)))
    occurrence = make_occurrence(competition(), in_days=4)
    occurrence.starts_at, occurrence.ends_at = start, start + timedelta(hours=1)
    occurrence.save()
    services.register(occurrence, child, parent)
    mail.outbox.clear()
    run(services.cancel, occurrence)
    day = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][start.weekday()]
    assert subjects() == [f"Abgesagt: Kinderwettkampf am {day}, {start:%d.%m.}"]
