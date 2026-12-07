"""Abrechnungsrelevante Rollen nur mit Stundensatz: sonst weder angeboten noch auswählbar."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from portal.events import services as events
from portal.events.models import Event, Schedule
from portal.events.services import RegistrationError
from portal.events.tests.conftest import PASSWORD, event_type, make_occurrence

from .conftest import make_trainer, role, set_rate

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("rates_required")]


def training():
    return make_occurrence(Event.objects.create(title="Training", event_type=event_type("Training")))


def test_billable_role_needs_rate_on_the_day(trainer):
    occurrence = training()
    member = events.own_member(trainer)
    with pytest.raises(RegistrationError, match="kein Stundensatz"):
        events.set_team(occurrence, member, role("Trainer"))
    # Ein Satz, der erst nach dem Termin gilt, reicht nicht
    set_rate(trainer, "Trainer", valid_from=timezone.localdate(occurrence.starts_at) + timedelta(days=1))
    assert not events.can_take_role(member, role("Trainer"), occurrence.event, occurrence.starts_at.date())
    set_rate(trainer, "Trainer", valid_from=timezone.localdate() - timedelta(days=30))
    assert events.set_team(occurrence, member, role("Trainer")).role == role("Trainer")
    # Co-Trainer ist auch abrechnungsrelevant, Satz fehlt
    assert not events.can_take_role(member, role("Co-Trainer"), occurrence.event)


def test_roles_without_billing_need_no_rate(trainer):
    exam = make_occurrence(Event.objects.create(title="Prüfung", event_type=event_type("Prüfung")))
    assert events.set_team(exam, events.own_member(trainer), role("Prüfer")).role == role("Prüfer")


def test_hand_over_and_schedule_team_check_the_rate(trainer):
    other = make_trainer("ben@example.org", "Ben")
    set_rate(trainer, "Trainer")
    occurrence = training()
    participation = events.set_team(occurrence, events.own_member(trainer), role("Trainer"))
    with pytest.raises(RegistrationError, match="Für Ben ist als Trainer noch kein Stundensatz"):
        events.hand_over(participation, events.own_member(other), by=trainer)
    schedule = Schedule.objects.create(
        event=occurrence.event,
        weekday=0,
        start_time="17:00",
        end_time="18:30",
        valid_from=timezone.localdate(),
        valid_until=timezone.localdate() + timedelta(days=14),
    )
    with pytest.raises(RegistrationError, match="kein Stundensatz"):
        events.set_schedule_team(schedule, events.own_member(other), role("Co-Trainer"))


def test_occurrence_offers_only_roles_with_rate(client, trainer):
    occurrence = training()
    set_rate(trainer, "Co-Trainer")
    client.login(email=trainer.email, password=PASSWORD)
    response = client.get(reverse("occurrence_detail", args=[occurrence.pk]))
    assert [r.name for r in response.context["self_roles"]] == ["Co-Trainer"]


def _weekly_schedule(event: Event, weeks: int = 8) -> Schedule:
    today = timezone.localdate()
    schedule = Schedule.objects.create(
        event=event,
        weekday=today.weekday(),
        start_time=timezone.datetime(2000, 1, 1, 17).time(),
        end_time=timezone.datetime(2000, 1, 1, 18).time(),
        valid_from=today + timedelta(days=1),
        valid_until=today + timedelta(weeks=weeks),
    )
    events.generate(schedule)
    return schedule


def test_fixed_trainer_from_the_day_the_rate_starts(trainer):
    """#114: Stundensatz erst ab einem späteren Tag – fest einteilen geht, die Termine ab dann übernehmen ihn."""
    event = Event.objects.create(title="Training", event_type=event_type("Training"))
    schedule = _weekly_schedule(event)
    member = events.own_member(trainer)
    days = sorted(timezone.localdate(o.starts_at) for o in schedule.occurrences.all())
    with pytest.raises(RegistrationError, match="kein Stundensatz"):
        events.set_schedule_team(schedule, member, role("Trainer"))
    start = days[3]
    set_rate(trainer, "Trainer", valid_from=start)
    assert events.set_schedule_team(schedule, member, role("Trainer")) == start
    assigned = sorted(
        timezone.localdate(o.starts_at) for o in schedule.occurrences.filter(participations__member=member)
    )
    assert assigned == days[3:]
    # Später erzeugte Termine übernehmen ihn ebenso, frühere nicht
    schedule.occurrences.all().delete()
    events.generate(schedule)
    assigned = sorted(
        timezone.localdate(o.starts_at) for o in schedule.occurrences.filter(participations__member=member)
    )
    assert assigned == days[3:]


def test_create_weekly_event_with_trainer_whose_rate_starts_later(trainer):
    member = events.own_member(trainer)
    today = timezone.localdate()
    set_rate(trainer, "Trainer", valid_from=today + timedelta(weeks=3))
    event = Event.objects.create(title="Training", event_type=event_type("Training"))
    weekly = {
        "weekdays": [today.weekday()],
        "start_time": timezone.datetime(2000, 1, 1, 17).time(),
        "end_time": timezone.datetime(2000, 1, 1, 18).time(),
        "valid_from": today + timedelta(days=1),
        "valid_until": today + timedelta(weeks=8),
    }
    occurrences = events.create_event(event, dates="weekly", weekly=weekly, team=(member, role("Trainer")))
    with_trainer = [o for o in occurrences if o.participations.filter(member=member).exists()]
    assert with_trainer and len(with_trainer) < len(occurrences)
    assert all(o.starts_at.date() >= today + timedelta(weeks=3) for o in with_trainer)
