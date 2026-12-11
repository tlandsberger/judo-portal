"""Einzige Stelle, die Termine, Mitglieder und Gäste aus anderen Apps kennt (Querverweise nur über Services)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from django.utils import timezone

from portal.events.models import Occurrence, Participation, ParticipationStatus
from portal.events.services import MANAGE_EVENTS, team_participation
from portal.members.models import Gender, Grade

__all__ = [
    "GENDER_CHOICES",
    "GRADE_CHOICES",
    "MANAGE_EVENTS",
    "MEMBER_CLUB",
    "OccurrenceInfo",
    "OccurrenceNotFound",
    "ParticipantData",
    "is_team_member",
    "occurrence_info",
    "participants",
]

MEMBER_CLUB = "Wedeler TSV Judo"
GENDER_CHOICES = list(Gender.choices)
GRADE_CHOICES = list(Grade.choices)


class OccurrenceNotFound(LookupError):
    """Der Termin existiert nicht (mehr)."""


@dataclass(frozen=True)
class OccurrenceInfo:
    title: str
    day: date


def occurrence_info(occurrence_id: int) -> OccurrenceInfo:
    # abgesagte Termine bekommen kein Turnier (die Oberfläche bietet es dort nicht an)
    occurrence = Occurrence.objects.select_related("event").filter(pk=occurrence_id, cancelled_at__isnull=True).first()
    if occurrence is None:
        raise OccurrenceNotFound(occurrence_id)
    return OccurrenceInfo(title=occurrence.event.title, day=timezone.localdate(occurrence.starts_at))


def is_team_member(occurrence_id: int, user: Any) -> bool:
    """Ist der Benutzer Übungsleiter (Rolle mit ``is_team``) an diesem Termin?"""
    if not getattr(user, "is_authenticated", False):
        return False
    occurrence = Occurrence.objects.filter(pk=occurrence_id).first()
    return occurrence is not None and team_participation(user, occurrence) is not None


@dataclass(frozen=True)
class ParticipantData:
    member_id: int | None
    guest_id: int | None
    first_name: str
    last_name: str
    club: str
    birth_year: int | None
    gender: str
    grade: str
    weight: Decimal | None


def participants(occurrence_id: int) -> list[ParticipantData]:
    """Angemeldete Teilnahmen ohne Übungsleiter-Rolle; Geschlecht und Graduierung nur mit bekannten Werten."""
    rows = (
        Participation.objects.filter(occurrence_id=occurrence_id, status=ParticipationStatus.REGISTERED)
        .exclude(role__is_team=True)
        .select_related("member", "guest")
        .order_by("created_at", "pk")
    )
    result = []
    for row in rows:
        person = row.member or row.guest
        if person is None:  # pragma: no cover - die Datenbank verlangt Mitglied oder Gast
            continue
        member = row.member
        gender = person.gender if person.gender in Gender.values else ""
        grade = person.grade if person.grade in Grade.values else ""
        result.append(
            ParticipantData(
                member_id=member.pk if member else None,
                guest_id=row.guest.pk if row.guest else None,
                first_name=person.first_name,
                last_name=person.last_name,
                club=MEMBER_CLUB if member else person.club,  # type: ignore[union-attr]
                birth_year=member.birth_date.year if member else row.guest.birth_year,  # type: ignore[union-attr]
                gender=gender,
                grade=grade,
                weight=row.weight if row.weight is not None else person.weight,
            )
        )
    return result
