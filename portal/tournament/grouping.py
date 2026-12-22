"""Gruppen bilden: Kostenfunktion, Vorschlag für kleine Turniere und Einteilung nach offiziellen Klassen.

Es gibt keine harten Grenzen: Jeder Zielwert aus den Einstellungen ist nur eine Vorliebe. Überschreitungen kosten,
bei Gewicht und Alter quadratisch mit dem Abstand zum Ziel, beim Kyu linear; die Turnierleitung passt den Vorschlag
danach von Hand an.

``cost`` und ``propose`` arbeiten nur auf ``Candidate`` (rein, ohne Datenbank, deterministisch); nur ``official``
liest die Alters- und Gewichtsklassen des Turniers.
"""

from __future__ import annotations

import bisect
import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from . import classes
from .models import AgeClass, Tournament

if TYPE_CHECKING:
    from .services import Settings

# Reihenfolge der Graduierungen (wie ``portal.members``, hier bewusst lokal): höher ist weiter.
GRADES = (
    "kyu9",
    "kyu8",
    "kyu7",
    "kyu6",
    "kyu5",
    "kyu4",
    "kyu3",
    "kyu2",
    "kyu1",
    "dan1",
    "dan2",
    "dan3",
    "dan4",
    "dan5",
    "dan6",
    "dan7",
    "dan8",
    "dan9",
)

SINGLE_COST = 8.0
SIZE_FACTOR = 1.0
# Gewicht: je 2,5 Prozentpunkte über dem Ziel eine Einheit. So kostet ein Paar ab etwa 18 % Abstand mehr als eine
# Einzelgruppe (Spec 5.4: „nächste Gruppe +18 % Gewicht“ -> Einzelgruppe); mit 5 läge die Grenze erst bei etwa 21,5 %.
WEIGHT_UNIT_PCT = 2.5
MAX_PASSES = 50
NEIGHBOURS = 10  # Gruppen, mit denen eine Gruppe beim Neuaufteilen verglichen wird
EPS = 1e-9
GENDER_ORDER = {"m": 0, "w": 1}


def grade_rank(value: str) -> int:
    """Rang der Graduierung (höher = weiter), ``-1`` wenn unbekannt."""
    try:
        return GRADES.index(value)
    except ValueError:
        return -1


@dataclass(frozen=True)
class Candidate:
    id: int
    gender: str
    birth_year: int | None
    kg: Decimal | None
    grade_rank: int
    club: str = ""


@dataclass
class GroupCost:
    total: float
    weight_pct: float | None
    age_span: int
    grade_span: int
    mixed: bool
    flags: list[str] = field(default_factory=list)


def _is_open(gender: str | None) -> bool:
    return gender not in GENDER_ORDER


def cost(members: Sequence[Candidate], s: Settings) -> GroupCost:
    """Kosten einer Gruppe: Überschreitung ``x`` kostet bei Gewicht und Alter ``Faktor · x²``, beim Kyu ``Faktor · x``.

    Der Kyu zählt bewusst nur linear: Graduierungen dürfen weiter auseinander liegen, das regelt der Verein selbst.
    """
    n = len(members)
    kgs = [float(m.kg) for m in members if m.kg is not None]
    years = [m.birth_year for m in members if m.birth_year is not None]
    grades = [m.grade_rank for m in members if m.grade_rank >= 0]
    genders = {m.gender for m in members if not _is_open(m.gender)}

    total = 0.0
    flags: list[str] = []

    weight_pct: float | None = None
    if kgs:
        lightest = min(kgs)
        weight_pct = round((max(kgs) - lightest) / lightest * 100, 1) if lightest > 0 else 0.0
        over = weight_pct - s.weight_spread_pct
        if over > EPS:
            total += s.weight_factor * (over / WEIGHT_UNIT_PCT) ** 2
            flags.append(f"Gewicht {math.ceil(weight_pct)} % – über dem Ziel")

    age_span = max(years) - min(years) if years else 0
    if age_span > s.age_years:
        total += s.age_factor * (age_span - s.age_years) ** 2
        flags.append(f"{age_span} Jahre auseinander")

    grade_span = max(grades) - min(grades) if grades else 0
    if grade_span > s.grade_steps:
        total += s.grade_factor * (grade_span - s.grade_steps)

    mixed = len(genders) > 1
    if mixed:
        total += s.gender_penalty
        flags.append("gemischt")

    if len(kgs) < n:
        flags.append("Gewicht fehlt")

    if n == 1:
        total += SINGLE_COST
        flags.append("Einzelgruppe")
    elif n:
        total += SIZE_FACTOR * abs(n - s.group_size)
        if n > s.group_size:
            flags.append(f"Größe {n} – über dem Ziel")

    return GroupCost(
        total=total, weight_pct=weight_pct, age_span=age_span, grade_span=grade_span, mixed=mixed, flags=flags
    )


def _sort_key(c: Candidate) -> tuple[float, float, int, int]:
    return (
        c.birth_year if c.birth_year is not None else math.inf,
        float(c.kg) if c.kg is not None else math.inf,
        c.grade_rank,
        c.id,
    )


class _Proposer:
    """Ein Lauf von ``propose`` mit Zwischenspeicher für Gruppenkosten."""

    def __init__(self, cands: Sequence[Candidate], s: Settings) -> None:
        self.s = s
        self.size = max(s.group_size, 1)
        self.cands = sorted(cands, key=_sort_key)
        self._cache: dict[tuple[int, ...], float] = {}

    def cost(self, members: Sequence[int]) -> float:
        """Kosten einer Gruppe aus Indizes in ``self.cands``; leere Gruppe kostet nichts."""
        if not members:
            return 0.0
        key = tuple(sorted(members))
        value = self._cache.get(key)
        if value is None:
            value = cost([self.cands[i] for i in key], self.s).total
            self._cache[key] = value
        return value

    # 1. Geschlechter trennen, offene dorthin, wo sie am wenigsten kosten
    def split_by_gender(self) -> list[list[int]]:
        lists: list[list[int]] = [[], []]
        open_ = []
        for i, c in enumerate(self.cands):
            if _is_open(c.gender):
                open_.append(i)
            else:
                lists[GENDER_ORDER[c.gender]].append(i)
        for i in open_:
            costs = [self.insertion_cost(lst, i) for lst in lists]
            target = lists[0] if costs[0] <= costs[1] else lists[1]
            bisect.insort(target, i)  # Indizes sind schon nach dem Sortierschlüssel geordnet
        return lists

    def insertion_cost(self, lst: list[int], i: int) -> float:
        """Mehrkosten, wenn ``i`` zu den nächsten Nachbarn in der sortierten Liste kommt."""
        p = bisect.bisect_left(lst, i)
        width = self.size - 1
        if not lst or width == 0:
            return self.cost([i])
        best = math.inf
        for start in range(max(0, p - width), min(p, len(lst) - 1) + 1):
            window = lst[start : start + width]
            best = min(best, self.cost([*window, i]) - self.cost(window))
        return best

    # 2. Zusammenhängende Abschnitte per dynamischer Programmierung
    def segment(self, lst: list[int]) -> list[list[int]]:
        n = len(lst)
        best = [0.0] + [math.inf] * n
        cut = [0] * (n + 1)
        for i in range(1, n + 1):
            for length in range(1, min(self.size + 2, i) + 1):
                j = i - length
                value = best[j] + self.cost(lst[j:i])
                if value < best[i] - EPS:
                    best[i], cut[i] = value, j
        groups = []
        i = n
        while i > 0:
            groups.append(lst[cut[i] : i])
            i = cut[i]
        return groups[::-1]

    # 3. Lokale Verbesserung: verschieben, tauschen, Einzelgruppen auflösen
    def near(self, i: int, group: list[int]) -> bool:
        """Nur Gruppen in Altersnähe prüfen, damit 200 Wettkämpfer schnell gehen."""
        year = self.cands[i].birth_year
        years = [self.cands[j].birth_year for j in group if self.cands[j].birth_year is not None]
        if year is None or not years:
            return True
        reach = self.s.age_years + 1
        return min(years) - reach <= year <= max(years) + reach  # type: ignore[type-var,operator]

    def improve(self, groups: list[list[int]]) -> list[list[int]]:
        """Abwechselnd einzelne Wettkämpfer verschieben/tauschen und benachbarte Gruppen neu aufteilen."""
        for _ in range(MAX_PASSES):
            moved = self.improve_members(groups)
            groups = [g for g in groups if g]
            regrouped = self.regroup(groups)
            groups = [g for g in groups if g]
            if not moved and not regrouped:
                break
        return groups

    def improve_members(self, groups: list[list[int]]) -> bool:
        improved = False
        for _ in range(MAX_PASSES):
            changed = False
            for a in range(len(groups)):
                for i in list(groups[a]):
                    if i in groups[a] and self.improve_one(groups, a, i):
                        changed = True
            if not changed:
                break
            improved = True
        return improved

    def regroup(self, groups: list[list[int]]) -> bool:
        """Zwei oder drei nahe Gruppen neu aufteilen (auch zusammenlegen), wenn das zusammen billiger ist.

        Einzelne Verschiebungen reichen nicht, um z. B. zwei Paare verschiedener Jahrgänge zu einer Vierergruppe zu
        machen: Der Zwischenschritt (Einzelgruppe + Dreiergruppe) kostet mehr. Die Vereinigung wird nach Gewicht bzw.
        nach Jahrgang und Gewicht sortiert und per dynamischer Programmierung neu in Abschnitte geteilt.
        """
        improved = False
        count = len(groups)
        neighbours = self.nearest_groups(groups)
        seen: set[tuple[int, ...]] = set()
        for a in range(count):
            for b in neighbours[a]:
                pair = (min(a, b), max(a, b))
                if pair not in seen:
                    seen.add(pair)
                    if self.try_regroup(groups, pair):
                        improved = True
            # Dreier nur um Gruppen, die nicht die Zielgröße haben: nur dort hilft Umverteilen, sonst kostet es Zeit
            if groups[a] and len(groups[a]) != self.s.group_size:
                for b, c in itertools.combinations(neighbours[a], 2):
                    triple = tuple(sorted((a, b, c)))
                    if triple not in seen:
                        seen.add(triple)
                        if self.try_regroup(groups, triple):
                            improved = True
        return improved

    def nearest_groups(self, groups: list[list[int]]) -> list[list[int]]:
        """Je Gruppe die ``NEIGHBOURS`` nächsten nahen Gruppen nach Jahrgang und Gewicht (Gleichstand: Index)."""
        centres: list[tuple[float | None, float | None]] = []
        for group in groups:
            members = [self.cands[i] for i in group]
            years = [m.birth_year for m in members if m.birth_year is not None]
            kgs = [float(m.kg) for m in members if m.kg is not None]
            centres.append((sum(years) / len(years) if years else None, sum(kgs) / len(kgs) if kgs else None))
        age_unit = max(self.s.age_years, 1)
        weight_unit = max(self.s.weight_spread_pct, 1)

        def distance(a: int, b: int) -> float:
            (year_a, kg_a), (year_b, kg_b) = centres[a], centres[b]
            value = 0.0
            if year_a is not None and year_b is not None:
                value += abs(year_a - year_b) / age_unit
            if kg_a is not None and kg_b is not None and min(kg_a, kg_b) > 0:
                value += abs(kg_a - kg_b) / min(kg_a, kg_b) * 100 / weight_unit
            return value

        result = []
        for a in range(len(groups)):
            near = [b for b in range(len(groups)) if b != a and self.groups_near(groups[a], groups[b])]
            near.sort(key=lambda b: (distance(a, b), b))
            result.append(near[:NEIGHBOURS])
        return result

    def try_regroup(self, groups: list[list[int]], slots: tuple[int, ...]) -> bool:
        parts = [groups[x] for x in slots]
        if not all(parts) or not all(self.groups_near(p, q) for p, q in itertools.pairwise(parts)):
            return False
        before = sum(self.cost(p) for p in parts)
        if before < EPS:
            return False  # schon ideal, billiger geht es nicht
        union = [i for p in parts for i in p]
        best, best_split = before, None
        for key in (self._weight_key, self._year_weight_key):
            split = self.segment(sorted(union, key=key))
            value = sum(self.cost(p) for p in split)
            if value < best - EPS:
                best, best_split = value, split
        if best_split is None:
            return False
        for x in slots:
            groups[x] = []
        for x, part in zip(slots, best_split, strict=False):
            groups[x] = part
        groups.extend(best_split[len(slots) :])
        return True

    def _year_weight_key(self, i: int) -> tuple[float, float, int]:
        c = self.cands[i]
        weight = float(c.kg) if c.kg is not None else math.inf
        return (c.birth_year if c.birth_year is not None else math.inf, weight, i)

    def _weight_key(self, i: int) -> tuple[float, float, int]:
        c = self.cands[i]
        return (
            float(c.kg) if c.kg is not None else math.inf,
            c.birth_year if c.birth_year is not None else math.inf,
            i,
        )

    def groups_near(self, a: list[int], b: list[int]) -> bool:
        """Grobe Vorauswahl: kein Junge-Mädchen-Paar, Jahrgänge und Gewichte nicht weit auseinander."""
        members = [self.cands[i] for i in (*a, *b)]
        genders = {m.gender for m in members if not _is_open(m.gender)}
        if len(genders) > 1:
            return False
        years = [m.birth_year for m in members if m.birth_year is not None]
        if years and max(years) - min(years) > self.s.age_years + 1:
            return False
        kgs = [float(m.kg) for m in members if m.kg is not None]
        if kgs and min(kgs) > 0:
            spread = (max(kgs) - min(kgs)) / min(kgs) * 100
            if spread > 2 * self.s.weight_spread_pct + WEIGHT_UNIT_PCT:
                return False
        return True

    def improve_one(self, groups: list[list[int]], a: int, i: int) -> bool:
        group_a = groups[a]
        rest_a = [x for x in group_a if x != i]
        before_a = self.cost(group_a)
        for b, group_b in enumerate(groups):
            if b == a or not group_b or not self.near(i, group_b):
                continue
            base = before_a + self.cost(group_b)
            if self.cost(rest_a) + self.cost([*group_b, i]) < base - EPS:
                group_a.remove(i)
                group_b.append(i)
                return True
            for j in group_b:
                new_a = [*rest_a, j]
                new_b = [x for x in group_b if x != j] + [i]
                if self.cost(new_a) + self.cost(new_b) < base - EPS:
                    group_a[group_a.index(i)] = j
                    group_b[group_b.index(j)] = i
                    return True
        return False

    def run(self) -> list[list[int]]:
        groups = [g for lst in self.split_by_gender() for g in self.segment(lst)]
        groups = self.improve(groups)
        return self.ordered(groups)

    # 4. Ausgabe: nach Geschlecht, kleinstem Jahrgang, kleinstem Gewicht
    def ordered(self, groups: list[list[int]]) -> list[list[int]]:
        def group_key(group: list[int]) -> tuple[int, float, float, int]:
            members = [self.cands[i] for i in group]
            genders = [GENDER_ORDER[m.gender] for m in members if not _is_open(m.gender)]
            years = [m.birth_year for m in members if m.birth_year is not None]
            kgs = [float(m.kg) for m in members if m.kg is not None]
            return (
                min(genders) if genders else len(GENDER_ORDER),
                min(years) if years else math.inf,
                min(kgs) if kgs else math.inf,
                min(m.id for m in members),
            )

        result = [sorted(g) for g in groups]  # Indizes in Sortierreihenfolge der Wettkämpfer
        result.sort(key=group_key)
        return [[self.cands[i].id for i in g] for g in result]


def propose(cands: Sequence[Candidate], s: Settings) -> list[list[int]]:
    """Gruppenvorschlag als Listen von Candidate-IDs; jeder genau einmal, bei gleichen Daten gleiches Ergebnis."""
    if not cands:
        return []
    return _Proposer(cands, s).run()


def official(cands: Sequence[Candidate], t: Tournament) -> dict[tuple[int | None, str, int | None], list[int]]:
    """Einteilung nach Altersklasse, Geschlecht und Gewichtsklasse des Turniers.

    Ohne Gewicht oder bei offenem Geschlecht ist die Gewichtsklasse ``None``; ohne passende Altersklasse (oder
    ohne Jahrgang) auch die Altersklasse.
    """
    cached = Tournament.objects.prefetch_related("age_classes__weight_classes").get(pk=t.pk)
    by_age: dict[int, AgeClass | None] = {}
    result: dict[tuple[int | None, str, int | None], list[int]] = {}
    for c in sorted(cands, key=_sort_key):
        age_class = None
        if c.birth_year is not None:
            age = t.day.year - c.birth_year
            if age not in by_age:
                by_age[age] = classes.age_class_for(cached, age)
            age_class = by_age[age]
        weight_class = classes.weight_class_for(age_class, c.gender, c.kg) if age_class is not None else None
        key = (
            age_class.pk if age_class is not None else None,
            c.gender or "",
            weight_class.pk if weight_class is not None else None,
        )
        result.setdefault(key, []).append(c.id)
    return result
