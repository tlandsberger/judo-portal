"""Auslosung: Reihenfolge der Wettkämpfer einer Gruppe.

Die Reihenfolge ist eine Setzliste, aus der ``systems.build`` die Plätze ableitet: Im K.-o. landet Platz ``i`` auf der
Position ``bitrev(i)`` des Baums. Aufeinanderfolgende Plätze stehen dadurch möglichst weit auseinander (0 und 1 in
verschiedenen Hälften, 0–3 in verschiedenen Vierteln), Runde 1 paart Platz ``j`` mit ``j + P/2``. Im vorgepoolten K.-o.
gehen gerade Plätze in Pool A, ungerade in Pool B; im Pool bestimmen die Plätze nur die Reihenfolge der Kämpfe.
"""

from __future__ import annotations

import random
from collections.abc import Iterable

RANDOM = "random"
CLUBS = "clubs"


def _club_key(competitor: object, index: int) -> str:
    club = (getattr(competitor, "club", "") or "").strip().casefold()
    return club or f"\x00{index}"  # ohne Verein: jeder für sich


def order[T](competitors: Iterable[T], mode: str, seed: int) -> list[T]:
    """Ausgeloste Reihenfolge; gleicher Seed und gleiche Eingabe ergeben dieselbe Reihenfolge.

    ``random``: einfach gemischt. ``clubs``: gemischt, danach stehen die Wettkämpfer eines Vereins direkt
    hintereinander (Vereine in zufälliger Reihenfolge). Über die Setzliste kommen sie so in Runde 1 nicht
    gegeneinander (solange ein Verein höchstens die Hälfte des Baums stellt) und verteilen sich gleichmäßig auf die
    Hälften und Pools.
    """
    rng = random.Random(seed)  # noqa: S311 – reproduzierbar per Seed, keine Kryptografie
    items = list(competitors)
    rng.shuffle(items)
    if mode != CLUBS:
        return items
    clubs: dict[str, list[T]] = {}
    for index, competitor in enumerate(items):
        clubs.setdefault(_club_key(competitor, index), []).append(competitor)
    blocks = list(clubs.values())
    rng.shuffle(blocks)
    return [competitor for block in blocks for competitor in block]
