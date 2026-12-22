"""Wer gilt als Übungsleiter, und wann endet die Tätigkeit (ADR 0037)."""

from __future__ import annotations

from datetime import date, timedelta

from django.db.models import Q, QuerySet
from django.utils import timezone

from portal.accounts.models import Role
from portal.events.models import Participation, ParticipationStatus, ScheduleTeam
from portal.members.models import LinkKind, Member, MemberLink

from .models import Proof, Statement, TrainerActivity

LOOKBACK_DAYS = 365


def _today(today: date | None) -> date:
    return today or timezone.localdate()


def _running_schedule_team(today: date) -> QuerySet[ScheduleTeam]:
    """Feste Einteilungen in Zeitplänen, die noch laufen (wie ``events.services.can_add_occurrence``)."""
    return ScheduleTeam.objects.filter(Q(schedule__valid_until__isnull=True) | Q(schedule__valid_until__gte=today))


def _team_participations(today: date) -> QuerySet[Participation]:
    """Teilnahmen mit Übungsleiter-Rolle an nicht abgesagten Terminen der letzten zwölf Monate."""
    since = today - timedelta(days=LOOKBACK_DAYS)
    return Participation.objects.filter(
        role__is_team=True,
        member__isnull=False,
        occurrence__starts_at__date__gte=since,
        occurrence__cancelled_at__isnull=True,
    ).exclude(status__in=[ParticipationStatus.CANCELLED, ParticipationStatus.WAITLIST])


def trainer_ids(today: date | None = None) -> set[int]:
    """Ids aller Mitglieder, die Übungsleiter sind (drei Abfragen, unabhängig von der Mitgliederzahl).

    Ausgetretene sind hier noch enthalten; ``is_trainer`` und ``trainer_members`` filtern sie heraus."""
    today = _today(today)
    ids: set[int] = set()
    links = MemberLink.objects.filter(kind=LinkKind.SELF, user__is_active=True).select_related("user")
    for link in links:
        if link.user.has_role(Role.TRAINER):
            ids.add(link.member_id)
    ids.update(_team_participations(today).values_list("member_id", flat=True))
    ids.update(_running_schedule_team(today).values_list("member_id", flat=True))
    return ids


def _active_members(today: date) -> QuerySet[Member]:
    return Member.objects.filter(Q(left_on__isnull=True) | Q(left_on__gt=today))


def is_trainer(member: Member, today: date | None = None, ids: set[int] | None = None) -> bool:
    """Ist das Mitglied Übungsleiter? Mit ``ids`` (aus ``trainer_ids``) ohne weitere Abfragen."""
    today = _today(today)
    if member.left_on is not None and member.left_on <= today:
        return False
    if ids is not None:
        return member.pk in ids
    links = MemberLink.objects.filter(member=member, kind=LinkKind.SELF, user__is_active=True).select_related("user")
    if any(link.user.has_role(Role.TRAINER) for link in links):
        return True
    if _team_participations(today).filter(member=member).exists():
        return True
    return _running_schedule_team(today).filter(member=member).exists()


def trainer_members(today: date | None = None) -> list[Member]:
    today = _today(today)
    return list(_active_members(today).filter(pk__in=trainer_ids(today)).order_by("first_name", "last_name", "pk"))


def update_activity(today: date | None = None) -> None:
    """Setzt das Ende der Tätigkeit für Mitglieder mit Erklärung oder Nachweis, die nicht mehr Übungsleiter sind."""
    today = _today(today)
    trainers = {m.pk for m in trainer_members(today)}
    relevant = set(Statement.objects.values_list("member_id", flat=True)) | set(
        Proof.objects.values_list("member_id", flat=True)
    )
    existing = {a.member_id: a for a in TrainerActivity.objects.filter(member_id__in=relevant)}
    for member_id in relevant:
        activity = existing.get(member_id)
        if member_id in trainers:
            if activity is not None and activity.ended_on is not None:
                activity.ended_on = None
                activity.save(update_fields=["ended_on"])
        elif activity is None:
            TrainerActivity.objects.create(member_id=member_id, ended_on=today)
        elif activity.ended_on is None:
            activity.ended_on = today
            activity.save(update_fields=["ended_on"])
