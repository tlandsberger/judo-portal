"""Wettkämpfer eines Turniers: vom Termin übernehmen, nachmelden, korrigieren, Status setzen."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import results, services, source
from .models import Competitor, CompetitorStatus, Match, Tournament

EDITABLE = (
    "first_name",
    "last_name",
    "club",
    "birth_year",
    "gender",
    "grade",
    "reported_kg",
    "weighed_kg",
)


@dataclass(frozen=True)
class SyncResult:
    added: int
    unchanged: int


def _fields(data: source.ParticipantData) -> dict[str, Any]:
    return {
        "first_name": data.first_name,
        "last_name": data.last_name,
        "club": data.club,
        "birth_year": data.birth_year,
        "gender": data.gender,
        "grade": data.grade,
        "reported_kg": data.weight,
    }


def sync(tournament: Tournament, by: Any) -> SyncResult:
    """Angemeldete Teilnehmer des Termins übernehmen; Vorhandene bleiben unangetastet (idempotent)."""
    added = unchanged = 0
    with transaction.atomic():
        known_members = set(tournament.competitors.exclude(member_id=None).values_list("member_id", flat=True))
        known_guests = set(tournament.competitors.exclude(guest_id=None).values_list("guest_id", flat=True))
        for data in source.participants(tournament.occurrence_id):
            if data.member_id in known_members or data.guest_id in known_guests:
                unchanged += 1
            else:
                Competitor.objects.create(
                    tournament=tournament, member_id=data.member_id, guest_id=data.guest_id, **_fields(data)
                )
                added += 1
        if added:
            services.log(tournament, by, "competitors_synced", f"{added} Wettkämpfer vom Termin übernommen")
    return SyncResult(added=added, unchanged=unchanged)


def _text(value: Any) -> Any:
    return str(value) if isinstance(value, Decimal) else value


def add_late(tournament: Tournament, data: dict[str, Any], by: Any) -> Competitor:
    """Nachmeldung ohne Bezug zu Mitglied oder Gast."""
    values = {k: v for k, v in data.items() if k in EDITABLE and v is not None}
    competitor = Competitor(tournament=tournament, late=True, **values)
    if competitor.weighed_kg is not None:
        competitor.weighed_at = timezone.now()
    competitor.save()
    services.log(tournament, by, "competitor_added", f"Nachmeldung: {competitor}", {"competitor": competitor.pk})
    return competitor


def update(competitor: Competitor, data: dict[str, Any], by: Any) -> dict[str, list[Any]]:
    """Angaben korrigieren; protokolliert alt -> neu und gibt die Änderungen zurück."""
    changes: dict[str, list[Any]] = {}
    before = competitor.weight
    for name in EDITABLE:
        if name not in data:
            continue
        old, new = getattr(competitor, name), data[name]
        if new is None and name in ("first_name", "last_name", "club", "gender", "grade"):
            new = ""
        if old != new:
            changes[name] = [_text(old), _text(new)]
            setattr(competitor, name, new)
    if not changes:
        return changes
    if "weighed_kg" in changes and competitor.weighed_kg is not None:
        competitor.weighed_at = timezone.now()
    if competitor.group_id is not None and competitor.weight != before:
        competitor.weight_changed_after_grouping = True
    competitor.save()
    services.log(
        competitor.tournament,
        by,
        "competitor_updated",
        f"Wettkämpfer korrigiert: {competitor}",
        {"competitor": competitor.pk, **changes},
    )
    return changes


def in_draw(competitor: Competitor) -> bool:
    """Ist der Wettkämpfer schon ausgelost (seine Gruppe hat Kämpfe oder er steht in einem Kampf)?"""
    if competitor.group_id is not None and Match.objects.filter(group_id=competitor.group_id).exists():
        return True
    return Match.objects.filter(Q(white=competitor) | Q(blue=competitor)).exists()


@transaction.atomic
def set_status(competitor: Competitor, status: str, by: Any) -> None:
    """Status setzen; wer ausfällt („nicht erschienen“, „ausgeschieden“), verliert seine offenen Kämpfe mit
    Fusen-gachi bzw. Kiken (``results.withdraw``). Zurück auf „dabei“ geht nur vor der Auslosung."""
    if status not in CompetitorStatus.values:
        raise ValueError(status)
    if competitor.status == status:
        return
    if status == CompetitorStatus.PRESENT and in_draw(competitor):
        raise ValueError("Ein Ausfall nach der Auslosung lässt sich nicht zurücknehmen.")
    old = competitor.status
    competitor.status = status
    competitor.save(update_fields=["status"])
    services.log(
        competitor.tournament,
        by,
        "competitor_status",
        f"{competitor}: {CompetitorStatus(status).label}",
        {"competitor": competitor.pk, "status": [old, status]},
    )
    if status != CompetitorStatus.PRESENT:
        results.withdraw(competitor, by)


def weigh(competitor: Competitor, kg: Decimal, by: Any) -> None:
    """Gewicht beim Wiegen eintragen; wer gewogen wird, ist da."""
    old = competitor.weighed_kg
    before = competitor.weight
    competitor.weighed_kg = kg
    competitor.weighed_at = timezone.now()
    fields = ["weighed_kg", "weighed_at"]
    if competitor.group_id is not None and kg != before:
        competitor.weight_changed_after_grouping = True
        fields.append("weight_changed_after_grouping")
    competitor.save(update_fields=fields)
    services.log(
        competitor.tournament,
        by,
        "competitor_weighed",
        f"{competitor} gewogen: {kg.normalize():f} kg",
        {"competitor": competitor.pk, "weighed_kg": [_text(old), str(kg)]},
    )
    # nach der Auslosung bleibt „nicht erschienen“: die Kämpfe sind schon an die Gegner gegangen
    if competitor.status == CompetitorStatus.ABSENT and not in_draw(competitor):
        set_status(competitor, CompetitorStatus.PRESENT, by)
