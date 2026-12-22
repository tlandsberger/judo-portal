from __future__ import annotations

import random
import time
from datetime import date
from decimal import Decimal

import pytest

from portal.tournament import classes
from portal.tournament.grouping import Candidate, cost, grade_rank, official, propose
from portal.tournament.models import Tournament
from portal.tournament.services import Settings


def c(id: int, gender: str, birth_year: int, kg: str | None, grade: int = 3, club: str = "") -> Candidate:
    return Candidate(
        id=id, gender=gender, birth_year=birth_year, kg=None if kg is None else Decimal(kg), grade_rank=grade, club=club
    )


def group_of(groups: list[list[int]], member_id: int) -> list[int]:
    return next(g for g in groups if member_id in g)


def by_id(cands: list[Candidate]) -> dict[int, Candidate]:
    return {x.id: x for x in cands}


def random_candidates(n: int, seed: int) -> list[Candidate]:
    rng = random.Random(seed)  # noqa: S311 – feste Testdaten
    result = []
    for i in range(1, n + 1):
        kg = None if rng.random() < 0.05 else f"{rng.uniform(18, 80):.1f}"
        result.append(
            c(
                i,
                rng.choice(["m", "m", "w", "w", "d", ""]),
                rng.randint(2008, 2019),
                kg,
                rng.randint(-1, 12),
                rng.choice(["A", "B", "C"]),
            )
        )
    return result


def test_grade_rank() -> None:
    assert grade_rank("kyu9") < grade_rank("kyu1") < grade_rank("dan1") < grade_rank("dan9")
    assert grade_rank("") == -1 and grade_rank("foo") == -1


def test_cost_flags_and_values() -> None:
    s = Settings()
    group = [c(1, "m", 2013, "30"), c(2, "m", 2016, "35.4"), c(3, "w", 2015, "32"), c(4, "m", 2015, None)]
    result = cost(group, s)
    assert result.weight_pct == 18.0
    assert result.age_span == 3 and result.mixed
    assert result.flags == ["Gewicht 18 % – über dem Ziel", "3 Jahre auseinander", "gemischt", "Gewicht fehlt"]
    # Gewicht 3 Prozentpunkte über dem Ziel -> 3.0 * (3/2,5)², Alter 1 Jahrgang darüber -> 2.0, gemischt 20
    assert result.total == pytest.approx(3.0 * 1.2**2 + 2.0 * 1 + 20.0)
    single = cost([c(1, "m", 2015, "30")], s)
    assert single.total == 8.0 and single.flags == ["Einzelgruppe"]
    big = cost([c(i, "m", 2015, "30") for i in range(6)], s)
    assert big.total == 2.0 and big.flags == ["Größe 6 – über dem Ziel"]
    grades = cost([c(1, "m", 2015, "30", 0), c(2, "m", 2015, "30", 5), c(3, "m", 2015, "30", -1)], s)
    assert grades.grade_span == 5 and grades.total == pytest.approx(1.0 + 0.5 * 2)
    assert cost([c(1, "m", 2015, None), c(2, "m", 2015, None)], s).weight_pct is None


def test_everyone_exactly_once_and_deterministic() -> None:
    cands = random_candidates(37, seed=1)
    groups = propose(cands, Settings())
    ids = [i for g in groups for i in g]
    assert sorted(ids) == sorted(x.id for x in cands)
    assert all(groups)
    assert propose(cands, Settings()) == groups
    assert propose(list(reversed(cands)), Settings()) == groups


def test_similar_kids_grouped_within_targets() -> None:
    kgs = {2015: ["30", "33.5", "31", "34.5"], 2016: ["32", "35", "30.5", "34"]}
    cands = [c(10 * year % 1000 + i, "m", year, kg) for year, values in kgs.items() for i, kg in enumerate(values)]
    groups = propose(cands, Settings())
    lookup = by_id(cands)
    assert sorted(len(g) for g in groups) == [4, 4]
    for g in groups:
        result = cost([lookup[i] for i in g], Settings())
        assert result.weight_pct is not None and result.weight_pct <= 15
        assert result.age_span <= 1


def test_pairs_of_different_years_merge() -> None:
    light = [c(1, "m", 2015, "30"), c(2, "m", 2015, "30.5"), c(3, "m", 2016, "30.2"), c(4, "m", 2016, "30.8")]
    heavy = [c(5, "m", 2015, "45"), c(6, "m", 2015, "46"), c(7, "m", 2016, "46.5"), c(8, "m", 2016, "47")]
    groups = propose([*light, *heavy], Settings())
    assert sorted(sorted(g) for g in groups) == [[1, 2, 3, 4], [5, 6, 7, 8]]


def realistic_field(n: int, seed: int) -> list[Candidate]:
    """Feld wie bei einem Vereinsturnier: Gewicht passend zum Alter, Kyu zufällig, wenige offen/ohne Gewicht."""
    rng = random.Random(seed)  # noqa: S311 – feste Testdaten
    result = []
    for i in range(1, n + 1):
        year = rng.randint(2012, 2019)
        base = 7 + 3.2 * (2026 - year)
        kg = None if rng.random() < 0.03 else f"{rng.gauss(base, base * 0.12):.1f}"
        gender = rng.choices(["m", "w", "d", ""], [0.55, 0.4, 0.025, 0.025])[0]
        grade = rng.randint(0, 8)
        result.append(c(i, gender, year, kg, grade))
    return result


def test_realistic_field_few_pairs_never_mixed() -> None:
    # über mehrere feste Felder gemessen: ein einzelnes Feld kann zufällig knapp darüber liegen
    groups_total = pairs_total = 0
    for seed in range(1, 9):
        cands = realistic_field(80, seed)
        lookup = by_id(cands)
        groups = propose(cands, Settings())
        assert sorted(i for g in groups for i in g) == list(range(1, 81))
        assert not any(cost([lookup[i] for i in g], Settings()).mixed for g in groups)
        groups_total += len(groups)
        pairs_total += sum(1 for g in groups if len(g) == 2)
    assert pairs_total <= 0.2 * groups_total


def test_weight_flag_rounds_up() -> None:
    result = cost([c(1, "m", 2015, "30"), c(2, "m", 2015, "34.6")], Settings())
    assert result.weight_pct == 15.3
    assert "Gewicht 16 % – über dem Ziel" in result.flags


def test_outlier_gets_single_group() -> None:
    cands = [c(1, "m", 2015, "35"), c(2, "m", 2016, "31"), c(3, "m", 2015, "33"), c(4, "m", 2016, "32")]
    cands.append(c(5, "m", 2014, "41.5"))
    groups = propose(cands, Settings())
    assert [5] in groups
    assert sorted(group_of(groups, 1)) == [1, 2, 3, 4]
    assert "Einzelgruppe" in cost([cands[4]], Settings()).flags


def test_genders_separate_unless_clearly_better() -> None:
    boys = [c(i, "m", 2015, f"{30 + i * 0.5}") for i in range(1, 5)]
    girls = [c(i, "w", 2015, f"{30 + i * 0.5}") for i in range(5, 9)]
    lookup = by_id(boys + girls)
    groups = propose(boys + girls, Settings())
    assert len(groups) == 2
    for g in groups:
        assert len({lookup[i].gender for i in g}) == 1
    girl = c(9, "w", 2015, "31.5")
    groups = propose([*boys, girl], Settings())
    assert [9] in groups
    assert sorted(group_of(groups, 1)) == [1, 2, 3, 4]


def test_open_gender_not_mixed() -> None:
    boys = [c(i, "m", 2015, f"{30 + i * 0.5}") for i in range(1, 5)]
    girls = [c(i, "w", 2015, f"{44 + i * 0.5}") for i in range(5, 9)]
    open_ = c(9, "d", 2015, "31.2")
    blank = c(10, "", 2015, "45.2")
    cands = [*boys, *girls, open_, blank]
    lookup = by_id(cands)
    groups = propose(cands, Settings())
    with_open = group_of(groups, 9)
    assert {lookup[i].gender for i in with_open} == {"m", "d"}
    assert not cost([lookup[i] for i in with_open], Settings()).mixed
    assert "gemischt" not in cost([lookup[i] for i in with_open], Settings()).flags
    assert {lookup[i].gender for i in group_of(groups, 10)} == {"w", ""}


def test_missing_weight_still_grouped() -> None:
    older = [c(i, "m", 2015, f"{30 + i}") for i in range(1, 5)]
    younger = [c(i, "m", 2018, f"{20 + i * 0.4}") for i in range(5, 9)]
    unweighed = c(9, "m", 2015, None)
    cands = [*older, *younger, unweighed]
    lookup = by_id(cands)
    groups = propose(cands, Settings())
    group = group_of(groups, 9)
    assert len(group) > 1
    assert {lookup[i].birth_year for i in group} == {2015}
    assert "Gewicht fehlt" in cost([lookup[i] for i in group], Settings()).flags
    # auch ganz ohne Gewichte entsteht ein Vorschlag nach Alter
    nobody_weighed = [c(i, "m", 2010 + i // 4, None) for i in range(12)]
    groups = propose(nobody_weighed, Settings())
    assert sorted(len(g) for g in groups) == [4, 4, 4]


def test_no_hard_limits() -> None:
    cands = random_candidates(30, seed=7)
    groups = propose(cands, Settings(weight_spread_pct=1, age_years=0))
    assert sorted(i for g in groups for i in g) == sorted(x.id for x in cands)
    assert all(groups)


def test_performance() -> None:
    cands = random_candidates(200, seed=3)
    start = time.perf_counter()
    groups = propose(cands, Settings())
    assert time.perf_counter() - start < 2
    assert sorted(i for g in groups for i in g) == list(range(1, 201))


def test_performance_dense_field() -> None:
    # viele gleich gute Gruppen (200 Jungen, 2 Jahrgänge, Gewichte innerhalb 5 %): viele nahe Gruppen
    rng = random.Random(5)  # noqa: S311 – feste Testdaten
    cands = [
        c(i, "m", rng.choice((2015, 2016)), f"{30 * (1 + rng.uniform(0, 0.05)):.1f}", rng.randint(0, 8))
        for i in range(1, 201)
    ]
    start = time.perf_counter()
    groups = propose(cands, Settings())
    assert time.perf_counter() - start < 2
    assert sorted(i for g in groups for i in g) == list(range(1, 201))


def test_empty() -> None:
    assert propose([], Settings()) == []


def test_official_assignment(db, django_assert_max_num_queries) -> None:
    t = Tournament.objects.create(occurrence_id=1, title="Turnier", day=date(2026, 12, 12))
    classes.load_template(t)
    u15 = t.age_classes.get(name="U15")
    cands = [
        c(1, "m", 2013, "41.2"),
        c(2, "m", 2012, "40.0"),
        c(3, "m", 2013, "43.0"),
        c(4, "m", 2013, None),
        c(5, "d", 2013, "40.0"),
        c(6, "w", 2013, "41.0"),
        c(7, "m", 2000, "80.0"),
    ]
    with django_assert_max_num_queries(3):
        result = official(cands, t)
    w42 = u15.weight_classes.get(gender="m", upper_kg=Decimal("42"))
    w46 = u15.weight_classes.get(gender="m", upper_kg=Decimal("46"))
    assert result[(u15.pk, "m", w42.pk)] == [2, 1]
    assert result[(u15.pk, "m", w46.pk)] == [3]
    assert result[(u15.pk, "m", None)] == [4]
    assert result[(u15.pk, "d", None)] == [5]
    w44 = u15.weight_classes.get(gender="w", upper_kg=Decimal("44"))
    assert result[(u15.pk, "w", w44.pk)] == [6]
    adults = t.age_classes.get(name="Erwachsene")
    assert any(key[0] == adults.pk and ids == [7] for key, ids in result.items())
    assert sorted(i for ids in result.values() for i in ids) == [1, 2, 3, 4, 5, 6, 7]
