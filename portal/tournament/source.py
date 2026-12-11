"""Einzige Stelle, die Termine, Mitglieder und Gäste aus anderen Apps kennt (Querverweise nur über Services)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from django.utils import timezone

from portal.events.models import Occurrence
from portal.events.services import MANAGE_EVENTS

__all__ = ["MANAGE_EVENTS", "OccurrenceInfo", "OccurrenceNotFound", "occurrence_info"]


class OccurrenceNotFound(LookupError):
    """Der Termin existiert nicht (mehr)."""


@dataclass(frozen=True)
class OccurrenceInfo:
    title: str
    day: date


def occurrence_info(occurrence_id: int) -> OccurrenceInfo:
    occurrence = Occurrence.objects.select_related("event").filter(pk=occurrence_id).first()
    if occurrence is None:
        raise OccurrenceNotFound(occurrence_id)
    return OccurrenceInfo(title=occurrence.event.title, day=timezone.localdate(occurrence.starts_at))
