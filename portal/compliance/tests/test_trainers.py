from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from portal.accounts.models import Role
from portal.compliance import trainers
from portal.compliance.models import Statement, TrainerActivity
from portal.compliance.tests.conftest import make_member, make_template
from portal.events.models import Event, Participation, ParticipationStatus, Schedule, ScheduleTeam
from portal.events.tests.conftest import make_occurrence, make_trainer, role
from portal.members.models import MemberLink

pytestmark = pytest.mark.django_db


def _team_participation(member, days_ago: int, status: str = ParticipationStatus.REGISTERED):
    occ = make_occurrence(in_days=-days_ago)
    return Participation.objects.create(occurrence=occ, member=member, role=role("Trainer"), status=status)


def test_trainer_by_role():
    user = make_trainer()
    member = MemberLink.objects.get(user=user).member
    assert trainers.is_trainer(member)
    assert member in trainers.trainer_members()


def test_trainer_by_team_participation_within_12_months():
    member = make_member("Bea")
    assert not trainers.is_trainer(member)
    _team_participation(member, 300)
    assert trainers.is_trainer(member)


def test_cancelled_participation_does_not_count():
    member = make_member("Bea")
    _team_participation(member, 10, ParticipationStatus.CANCELLED)
    assert not trainers.is_trainer(member)


def test_not_trainer_after_13_months():
    member = make_member("Bea")
    _team_participation(member, 400)
    assert not trainers.is_trainer(member)


def test_participant_role_is_not_team():
    member = make_member("Bea")
    occ = make_occurrence(in_days=-5)
    Participation.objects.create(
        occurrence=occ, member=member, role=role("Teilnehmer"), status=ParticipationStatus.REGISTERED
    )
    assert not trainers.is_trainer(member)


def test_trainer_by_schedule_team():
    member = make_member("Cem")
    event = Event.objects.create(title="Training")
    schedule = Schedule.objects.create(event=event, **_schedule_kwargs())
    ScheduleTeam.objects.create(schedule=schedule, member=member, role=role("Trainer"))
    assert trainers.is_trainer(member)


def _schedule_kwargs():
    from datetime import time

    today = timezone.localdate()
    return {"weekday": 0, "start_time": time(18, 0), "end_time": time(19, 0), "valid_from": today}


def test_left_member_never_trainer():
    user = make_trainer("x@example.org", "Xaver")
    member = MemberLink.objects.get(user=user).member
    member.left_on = timezone.localdate()
    member.save()
    assert not trainers.is_trainer(member)
    assert member not in trainers.trainer_members()


def test_trainer_members_sorted_without_n_plus_one(django_assert_max_num_queries):
    for i, name in enumerate(["Zoe", "Anna", "Max"]):
        make_trainer(f"t{i}@example.org", name)
    with django_assert_max_num_queries(6):
        names = [m.first_name for m in trainers.trainer_members()]
    assert names == ["Anna", "Max", "Zoe"]


def test_update_activity_sets_and_clears_end():
    user = make_trainer()
    member = MemberLink.objects.get(user=user).member
    template = make_template()
    Statement.objects.create(template=template, version=template.current_version, member=member, year=2026)
    trainers.update_activity()
    assert not TrainerActivity.objects.filter(member=member, ended_on__isnull=False).exists()
    user.roles = []
    user.save()
    today = timezone.localdate()
    trainers.update_activity(today)
    assert TrainerActivity.objects.get(member=member).ended_on == today
    trainers.update_activity(today + timedelta(days=5))
    assert TrainerActivity.objects.get(member=member).ended_on == today
    user.roles = [Role.TRAINER]
    user.save()
    trainers.update_activity(today)
    assert TrainerActivity.objects.get(member=member).ended_on is None


def test_update_activity_ignores_members_without_records():
    make_trainer()
    trainers.update_activity()
    assert not TrainerActivity.objects.exists()


def test_ended_schedule_team_does_not_count():
    member = make_member("Cem")
    event = Event.objects.create(title="Training")
    kwargs = _schedule_kwargs()
    kwargs["valid_from"] -= timedelta(days=60)
    schedule = Schedule.objects.create(event=event, valid_until=timezone.localdate() - timedelta(days=1), **kwargs)
    ScheduleTeam.objects.create(schedule=schedule, member=member, role=role("Trainer"))
    assert not trainers.is_trainer(member)
    assert member.pk not in trainers.trainer_ids()
    schedule.valid_until = timezone.localdate()
    schedule.save()
    assert trainers.is_trainer(member)
    assert member.pk in trainers.trainer_ids()


def test_cancelled_occurrence_does_not_count():
    member = make_member("Bea")
    participation = _team_participation(member, 10)
    occurrence = participation.occurrence
    occurrence.cancelled_at = timezone.now()
    occurrence.save()
    assert not trainers.is_trainer(member)
    assert member.pk not in trainers.trainer_ids()


def test_is_trainer_with_precomputed_ids_needs_no_queries(django_assert_num_queries):
    member = make_member("Bea")
    _team_participation(member, 10)
    ids = trainers.trainer_ids()
    with django_assert_num_queries(0):
        assert trainers.is_trainer(member, ids=ids)
        assert not trainers.is_trainer(make_member_unsaved(), ids=ids)


def make_member_unsaved():
    from portal.members.models import Member

    return Member(pk=999999, first_name="Nie", last_name="Da")
