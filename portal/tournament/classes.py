"""Altersklassen und Gewichtsklassen eines Turniers, mit der Vorlage des Deutschen Judo-Bundes (DJB).

Stand: aus Wissen (DJB-Wettkampfordnung und Jugendregeln), vor Turnier prüfen. Die Werte sind je Turnier
änderbar; ``None`` bei den Gewichten steht für die offene „+“-Klasse.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction

from .models import AgeClass, Tournament, WeightClass


class ClassesLocked(Exception):
    """Mindestens eine Gruppe hat schon ausgeloste Kämpfe; die Klassen bleiben, wie sie sind."""


def _w(*upper: int | None) -> list[int | None]:
    return list(upper)


DJB_TEMPLATE: list[dict[str, Any]] = [
    {
        "name": "U9",
        "min_age": 0,
        "max_age": 8,
        "fight_seconds": 90,
        "golden_score_seconds": 60,
        "osaekomi_ippon_seconds": 10,
        "osaekomi_wazaari_seconds": 5,
        "notes": "Spielerischer Wettkampf: keine Würgetechniken und Hebel, Haltegriffe verkürzt.",
        "weights": {
            "m": _w(22, 25, 28, 31, 34, 38, None),
            "w": _w(22, 25, 28, 31, 34, 38, None),
        },
    },
    {
        "name": "U11",
        "min_age": 9,
        "max_age": 10,
        "fight_seconds": 120,
        "golden_score_seconds": 60,
        "osaekomi_ippon_seconds": 15,
        "osaekomi_wazaari_seconds": 10,
        "notes": "Keine Würgetechniken und Hebel.",
        "weights": {
            "m": _w(24, 27, 30, 34, 38, 42, 46, 50, None),
            "w": _w(24, 27, 30, 33, 36, 40, 44, 48, None),
        },
    },
    {
        "name": "U13",
        "min_age": 11,
        "max_age": 12,
        "fight_seconds": 180,
        "golden_score_seconds": 60,
        "osaekomi_ippon_seconds": 20,
        "osaekomi_wazaari_seconds": 10,
        "notes": "Keine Würgetechniken und Hebel.",
        "weights": {
            "m": _w(28, 31, 34, 37, 40, 43, 46, 50, 55, None),
            "w": _w(28, 31, 34, 37, 40, 44, 48, 52, 57, None),
        },
    },
    {
        "name": "U15",
        "min_age": 13,
        "max_age": 14,
        "fight_seconds": 180,
        "golden_score_seconds": 120,
        "osaekomi_ippon_seconds": 20,
        "osaekomi_wazaari_seconds": 10,
        "notes": "Würgetechniken und Hebel nur nach Wettkampfordnung.",
        "weights": {
            "m": _w(34, 38, 42, 46, 50, 55, 60, 66, None),
            "w": _w(33, 36, 40, 44, 48, 52, 57, 63, None),
        },
    },
    {
        "name": "U18",
        "min_age": 15,
        "max_age": 17,
        "fight_seconds": 240,
        "golden_score_seconds": 0,
        "osaekomi_ippon_seconds": 20,
        "osaekomi_wazaari_seconds": 10,
        "notes": "",
        "weights": {
            "m": _w(43, 46, 50, 55, 60, 66, 73, 81, 90, None),
            "w": _w(40, 44, 48, 52, 57, 63, 70, 78, None),
        },
    },
    {
        "name": "U21",
        "min_age": 18,
        "max_age": 20,
        "fight_seconds": 240,
        "golden_score_seconds": 0,
        "osaekomi_ippon_seconds": 20,
        "osaekomi_wazaari_seconds": 10,
        "notes": "",
        "weights": {
            "m": _w(55, 60, 66, 73, 81, 90, 100, None),
            "w": _w(44, 48, 52, 57, 63, 70, 78, None),
        },
    },
    {
        "name": "Erwachsene",
        "min_age": 21,
        "max_age": 99,
        "fight_seconds": 240,
        "golden_score_seconds": 0,
        "osaekomi_ippon_seconds": 20,
        "osaekomi_wazaari_seconds": 10,
        "notes": "",
        "weights": {
            "m": _w(60, 66, 73, 81, 90, 100, None),
            "w": _w(48, 52, 57, 63, 70, 78, None),
        },
    },
]


def is_locked(tournament: Tournament) -> bool:
    """Gruppen mit Kämpfen gibt es erst ab dem Vorschlag der Gruppen (spätere Aufgabe); bis dahin nie gesperrt."""
    groups = getattr(tournament, "groups", None)
    if groups is None:
        return False
    return groups.filter(fights__isnull=False).exists()


def set_weights(age_class: AgeClass, gender: str, limits: list[Decimal | None]) -> None:
    """Gewichtsklassen eines Geschlechts ersetzen; ``None`` ist die offene „+“-Klasse (immer zuletzt)."""
    age_class.weight_classes.filter(gender=gender).delete()
    WeightClass.objects.bulk_create(
        WeightClass(age_class=age_class, gender=gender, upper_kg=kg, order=i) for i, kg in enumerate(limits)
    )


@transaction.atomic
def load_template(tournament: Tournament) -> None:
    """DJB-Vorlage laden und die bisherigen Klassen ersetzen, solange noch keine Gruppe Kämpfe hat."""
    if is_locked(tournament):
        raise ClassesLocked
    tournament.age_classes.all().delete()
    for order, spec in enumerate(DJB_TEMPLATE):
        age_class = AgeClass.objects.create(
            tournament=tournament,
            order=order,
            **{k: v for k, v in spec.items() if k != "weights"},
        )
        for gender, limits in spec["weights"].items():
            set_weights(age_class, gender, [None if kg is None else Decimal(kg) for kg in limits])


def age_class_for(tournament: Tournament, age: int) -> AgeClass | None:
    for age_class in tournament.age_classes.all():
        if age_class.min_age <= age <= age_class.max_age:
            return age_class
    return None


def weight_class_for(age_class: AgeClass, gender: str, kg: Decimal | None) -> WeightClass | None:
    """Kleinste Obergrenze ≥ Gewicht, sonst die „+“-Klasse; ohne Gewicht oder Geschlecht m/w ``None``."""
    if kg is None or gender not in ("m", "w"):
        return None
    # .all() statt .filter(), damit vorab geladene Gewichtsklassen (prefetch_related) ohne Abfrage reichen
    candidates = [w for w in age_class.weight_classes.all() if w.gender == gender]
    bounded = sorted((w for w in candidates if w.upper_kg is not None), key=lambda w: w.upper_kg)  # type: ignore[arg-type,return-value]
    for weight_class in bounded:
        if weight_class.upper_kg is not None and kg <= weight_class.upper_kg:
            return weight_class
    return next((w for w in candidates if w.upper_kg is None), None)


def format_weights(age_class: AgeClass, gender: str) -> str:
    parts = []
    for w in age_class.weight_classes.filter(gender=gender):
        parts.append("+" if w.upper_kg is None else f"-{w.upper_kg.normalize():f}")
    return ", ".join(parts)


def parse_weights(text: str) -> list[Decimal | None]:
    """„-24, -27, +50“ -> [24, 27, None]; die „+“-Klasse steht am Ende. Wirft ``ValueError`` bei Unlesbarem."""
    limits: list[Decimal | None] = []
    for raw in re.split(r"[;,\s]+", text.strip()):
        if not raw:
            continue
        token = raw.lstrip("-").replace(",", ".")
        if token.startswith("+"):
            limits.append(None)
            continue
        try:
            value = Decimal(token)
        except InvalidOperation as exc:
            raise ValueError(raw) from exc
        if value <= 0 or value >= 1000:
            raise ValueError(raw)
        limits.append(value)
    limits.sort(key=lambda v: (v is None, v or 0))
    return limits
