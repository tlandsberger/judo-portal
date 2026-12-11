"""Fachlogik des Turniermanagements: Turnier am Termin anlegen, Einstellungen, Protokoll."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

from django.db import transaction

from . import source
from .models import Tournament, TournamentLog

DRAW_MODES = (("random", "zufällig"), ("clubs", "Vereine trennen"))


@dataclass
class Settings:
    """Zielwerte für den Vorschlag der Gruppen; keine harten Grenzen (Einteilen von Hand geht immer)."""

    group_size: int = 4
    weight_spread_pct: int = 15
    age_years: int = 2
    grade_steps: int = 3
    weight_factor: float = 3.0
    age_factor: float = 2.0
    grade_factor: float = 0.5
    gender_penalty: float = 20.0
    pool_max: int = 5
    prepool_max: int = 8
    draw_mode: str = "random"
    min_rest: int = 2
    pair_bouts: int = 3


def settings_of(tournament: Tournament) -> Settings:
    """Gespeicherte Einstellungen; fehlende oder unbekannte Werte fallen auf die Voreinstellung zurück."""
    defaults = Settings()
    stored = tournament.settings if isinstance(tournament.settings, dict) else {}
    values: dict[str, Any] = {}
    for field in fields(Settings):
        default = getattr(defaults, field.name)
        value = stored.get(field.name, default)
        try:
            values[field.name] = type(default)(value)
        except TypeError, ValueError:
            values[field.name] = default
    return Settings(**values)


def save_settings(tournament: Tournament, settings: Settings) -> None:
    tournament.settings = asdict(settings)
    tournament.save(update_fields=["settings"])


def log(
    tournament: Tournament, actor: Any, action: str, summary: str, changes: dict[str, Any] | None = None
) -> TournamentLog:
    """Protokolleintrag; ``actor`` ist ein Benutzer oder (später) ein gekoppeltes Gerät."""
    name = getattr(actor, "display_name", None) or (str(actor) if actor is not None else "")
    return TournamentLog.objects.create(
        tournament=tournament, actor_name=name, action=action, summary=summary, changes=changes or {}
    )


def for_occurrence(occurrence_id: int) -> Tournament | None:
    return Tournament.objects.filter(occurrence_id=occurrence_id).first()


def create_for_occurrence(occurrence_id: int, by: Any) -> Tournament:
    """Turnier zum Termin anlegen; gibt es schon eins, kommt es unverändert zurück."""
    existing = for_occurrence(occurrence_id)
    if existing is not None:
        return existing
    info = source.occurrence_info(occurrence_id)
    with transaction.atomic():
        tournament, created = Tournament.objects.get_or_create(
            occurrence_id=occurrence_id, defaults={"title": info.title, "day": info.day}
        )
        if created:
            save_settings(tournament, Settings())
            log(tournament, by, "created", "Turnier angelegt")
    return tournament
