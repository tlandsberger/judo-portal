from __future__ import annotations

import itertools
import random
from collections import Counter

import pytest

from portal.events.tests.conftest import make_occurrence
from portal.tournament import services, systems
from portal.tournament.models import Competitor, Group, Match, MatchBracket, MatchStatus, Tournament
from portal.tournament.services import Settings


@pytest.fixture
def tournament(head) -> Tournament:
    return services.create_for_occurrence(make_occurrence().pk, head)


def make_group(t: Tournament, n: int, system: str = "", clubs: list[str] | None = None) -> tuple[Group, list]:
    group = Group.objects.create(tournament=t, name="Gruppe 1", system=system)
    people = [
        Competitor.objects.create(
            tournament=t,
            first_name=f"K{i:02d}",
            last_name="M.",
            club=clubs[i] if clubs else "",
            group=group,
        )
        for i in range(n)
    ]
    return group, people


def decide(m: Match, winner: Competitor, result: str = "ippon") -> None:
    m.refresh_from_db()
    m.winner, m.result, m.status = winner, result, MatchStatus.DONE
    if winner.pk == m.white_id:
        m.white_points = 10
    else:
        m.blue_points = 10
    m.save()
    systems.advance(m)


def run(group: Group, pick) -> None:
    """Alle bereiten Kämpfe entscheiden, bis keiner mehr bereit ist; ``pick(m)`` liefert den Sieger."""
    while (m := group.matches.filter(status=MatchStatus.READY).order_by("pk").first()) is not None:
        decide(m, pick(m))


def test_system_thresholds() -> None:
    s = Settings()
    assert [systems.system_for(n, s) for n in (2, 5, 6, 8, 9)] == ["pool", "pool", "prepool", "prepool", "double_ko"]
    assert systems.system_for(4, Settings(pool_max=3)) == "prepool"


def test_pool_round_robin(tournament) -> None:
    group, people = make_group(tournament, 4)
    matches = systems.build(group, people)
    assert len(matches) == 6
    pairs = Counter(frozenset((m.white_id, m.blue_id)) for m in matches)
    assert len(pairs) == 6 and set(pairs.values()) == {1}
    assert all(m.status == MatchStatus.READY and m.bracket == MatchBracket.POOL for m in matches)
    # Bei 4 Kämpfern lässt es sich nicht ganz vermeiden: höchstens zwei Kämpfe direkt hintereinander, nie drei
    seq = [{m.white_id, m.blue_id} for m in systems.sorted_matches(matches)]
    back_to_back = [a & b for a, b in itertools.pairwise(seq) if a & b]
    assert len(back_to_back) <= 2
    assert not any(a & b & c for a, b, c in zip(seq, seq[1:], seq[2:], strict=False))


@pytest.mark.parametrize("n", [5, 6, 7, 8])
def test_pool_no_back_to_back_from_five(n: int) -> None:
    seq = systems.pool_sequence(n)
    assert len({frozenset((a, b)) for _, a, b in seq}) == n * (n - 1) // 2 == len(seq)
    assert not any({a, b} & {c, d} for (_, a, b), (_, c, d) in itertools.pairwise(seq))


def test_pair_third_bout_only_on_tie(tournament) -> None:
    group, (a, b) = make_group(tournament, 2)
    matches = systems.build(group, [a, b])
    assert len(matches) == 3 and {matches[0].white_id, matches[1].white_id} == {a.pk, b.pk}  # Farbwechsel
    decide(matches[0], a)
    decide(matches[1], a)
    matches[2].refresh_from_db()
    assert matches[2].status == MatchStatus.VOID
    # bei 1:1 bleibt der dritte Kampf
    group2, (c, d) = make_group(tournament, 2)
    bouts = systems.build(group2, [c, d])
    decide(bouts[0], c)
    decide(bouts[1], d)
    bouts[2].refresh_from_db()
    assert bouts[2].status == MatchStatus.READY


def test_prepool_crossover_semis(tournament) -> None:
    group, people = make_group(tournament, 8)
    systems.build(group, people)
    pool_a = set(group.matches.filter(bracket="pool_a").values_list("white_id", flat=True)) | set(
        group.matches.filter(bracket="pool_a").values_list("blue_id", flat=True)
    )
    assert pool_a == {p.pk for p in people[0::2]}
    assert group.matches.filter(bracket="pool_a").count() == 6 == group.matches.filter(bracket="pool_b").count()
    # niedrigerer Index gewinnt immer: A1 = people[0], A2 = people[2], B1 = people[1], B2 = people[3]
    rank = {p.pk: i for i, p in enumerate(people)}
    run(group, lambda m: m.white if rank[m.white_id] < rank[m.blue_id] else m.blue)
    semis = list(group.matches.filter(bracket="semi").order_by("slot"))
    assert [(s.white_id, s.blue_id) for s in semis] == [(people[0].pk, people[3].pk), (people[1].pk, people[2].pk)]
    final = group.matches.get(bracket="final")
    assert {final.white_id, final.blue_id} == {people[0].pk, people[1].pk}
    # Pool-Gegner treffen sich frühestens im Finale: in keinem Halbfinale zwei aus demselben Pool
    for semi in semis:
        assert (rank[semi.white_id] % 2) != (rank[semi.blue_id] % 2)
    places = systems.ko_places(group)
    assert [p for p, _ in places] == [1, 2, 3, 3]


def test_prepool_three_way_tie_needs_playoff(tournament) -> None:
    group, people = make_group(tournament, 6)  # Pools à 3
    systems.build(group, people)
    a = [people[0], people[2], people[4]]
    beats = {(a[0].pk, a[1].pk), (a[1].pk, a[2].pk), (a[2].pk, a[0].pk)}  # Kreis: jeder einmal Sieger
    run(group, lambda m: m.white if (m.white_id, m.blue_id) in beats or m.bracket == "pool_b" else m.blue)
    semi_1 = group.matches.get(bracket="semi", slot=0)
    assert semi_1.white_id is None and semi_1.note == systems.PLAYOFF_NEEDED


def test_prepool_playoff_note_survives_other_pool(tournament) -> None:
    """Pool A mit Dreier-Gleichstand zuerst fertig, danach Pool B sauber: beide Halbfinale behalten den Hinweis."""
    group, people = make_group(tournament, 6)
    systems.build(group, people)
    a = [people[0], people[2], people[4]]
    beats = {(a[0].pk, a[1].pk), (a[1].pk, a[2].pk), (a[2].pk, a[0].pk)}
    for m in group.matches.filter(bracket="pool_a").order_by("pk"):
        decide(m, m.white if (m.white_id, m.blue_id) in beats else m.blue)
    rank = {p.pk: i for i, p in enumerate(people)}
    for m in group.matches.filter(bracket="pool_b").order_by("pk"):
        decide(m, m.white if rank[m.white_id] < rank[m.blue_id] else m.blue)
    semi_1, semi_2 = group.matches.filter(bracket="semi").order_by("slot")
    assert semi_1.note == semi_2.note == systems.PLAYOFF_NEEDED
    assert semi_1.white_id is None and semi_1.blue_id == people[3].pk  # A1 offen, B2 steht
    assert semi_2.white_id == people[1].pk and semi_2.blue_id is None  # B1 steht, A2 offen
    assert semi_1.status == semi_2.status == MatchStatus.PLANNED


def test_double_ko_structure_12(tournament) -> None:
    group, people = make_group(tournament, 12)
    matches = systems.build(group, people)
    first = [m for m in matches if m.bracket == MatchBracket.MAIN and m.round == 1]
    byes = [m for m in first if m.is_bye]
    assert len(first) == 8 and len(byes) == 4
    assert all(m.status == MatchStatus.DONE and m.result == "fusen" and m.winner_id for m in byes)
    assert len([m for m in byes if m.slot < 4]) == 2  # Freilose gleichmäßig auf die Hälften
    run(group, lambda m: m.white)
    assert not group.matches.filter(status__in=["planned", "ready"]).exists()
    places = systems.ko_places(group)
    assert [p for p, _ in places] == [1, 2, 3, 3, 5, 5, 7, 7]
    assert len({c.pk for _, c in places}) == 8


def test_bye_loser_not_in_repechage(tournament) -> None:
    group, people = make_group(tournament, 9)
    systems.build(group, people)
    run(group, lambda m: m.white)
    rep = group.matches.filter(bracket__in=["rep_a", "rep_b"])
    seen = {c for m in rep for c in (m.white_id, m.blue_id) if c}
    # nur wer in der Hauptrunde wirklich verloren hat, steht in der Trostrunde; Freilose bringen niemanden hinein
    losers = {m.loser.pk for m in group.matches.filter(bracket="main") if m.loser is not None}
    assert seen and seen <= losers
    assert group.matches.filter(bracket="main", round=1, result="fusen").count() == 7
    assert systems.ko_places(group)[0][0] == 1


def _rematches(group: Group) -> list[Match]:
    main = {
        frozenset((m.white_id, m.blue_id))
        for m in group.matches.filter(bracket="main", status="done").exclude(white=None).exclude(blue=None)
    }
    return [
        m
        for m in group.matches.filter(bracket__in=["rep_a", "rep_b"]).exclude(white=None).exclude(blue=None)
        if frozenset((m.white_id, m.blue_id)) in main
    ]


def _bronze_rematches(group: Group) -> list[Match]:
    earlier = {
        frozenset((m.white_id, m.blue_id))
        for m in group.matches.exclude(bracket="bronze").filter(status="done").exclude(white=None).exclude(blue=None)
    }
    return [
        m
        for m in group.matches.filter(bracket="bronze").exclude(white=None).exclude(blue=None)
        if frozenset((m.white_id, m.blue_id)) in earlier
    ]


def _random_run(tournament: Tournament, n: int, seed: int) -> Group:
    group, people = make_group(tournament, n)
    systems.build(group, people)
    rng = random.Random(seed)  # noqa: S311
    run(group, lambda m: m.white if rng.random() < 0.5 else m.blue)
    return group


def test_double_ko_no_rematch_in_repechage_16(tournament) -> None:
    """Wunsch des Maintainers: in der Trostrunde nie gegen einen früheren Gegner – bei 16 ohne Ausnahme."""
    for seed in range(1, 51):
        group = _random_run(tournament, 16, seed)
        assert not _rematches(group), seed
        assert not group.matches.filter(bracket__in=["rep_a", "rep_b"], note=systems.REMATCH).exists()
        assert all(m.note == systems.REMATCH for m in _bronze_rematches(group)), seed  # nie stillschweigend
        assert [p for p, _ in systems.ko_places(group)] == [1, 2, 3, 3, 5, 5, 7, 7]
        group.delete()


def test_double_ko_rematches_marked_32(tournament) -> None:
    for seed in range(1, 21):
        group = _random_run(tournament, 32, seed)
        for m in _rematches(group) + _bronze_rematches(group):
            assert m.note == systems.REMATCH, (seed, m)
        marked = group.matches.filter(note=systems.REMATCH)
        assert all(m in _rematches(group) + _bronze_rematches(group) for m in marked)
        group.delete()


def test_bronze_pairing_chosen_without_rematch(tournament) -> None:
    """Wiederholt die Standard-Paarung um Platz 3 eine Begegnung, die andere aber nicht, wird getauscht."""
    swapped = 0
    for seed in range(1, 51):
        group = _random_run(tournament, 16, seed)
        semis = list(group.matches.filter(bracket="semi").order_by("slot"))
        bronze = list(group.matches.filter(bracket="bronze").order_by("slot"))
        rep_a = group.matches.get(bracket="rep_a", round=3)
        rep_b = group.matches.get(bracket="rep_b", round=3)
        assert [b.white_from_id for b in bronze] == [rep_a.pk, rep_b.pk]
        default = [(rep_a.winner_id, semis[0].loser.pk), (rep_b.winner_id, semis[1].loser.pk)]
        other = [(rep_a.winner_id, semis[1].loser.pk), (rep_b.winner_id, semis[0].loser.pk)]
        earlier = {
            frozenset((m.white_id, m.blue_id)) for m in group.matches.exclude(bracket="bronze").filter(status="done")
        }

        def hits(pairs: list[tuple[int, int]], earlier: set = earlier) -> bool:
            return any(frozenset(p) in earlier for p in pairs)

        actual = [(b.white_id, b.blue_id) for b in bronze]
        if bronze[0].blue_from_id == semis[1].pk:
            swapped += 1
            assert hits(default) and not hits(other) and actual == other
            assert not any(b.note for b in bronze)
        else:
            assert actual == default
            assert hits(default) == any(b.note == systems.REMATCH for b in bronze)
            if hits(default):
                assert hits(other)  # Tausch hätte nicht geholfen
        group.delete()
    assert swapped  # der Fall kommt in 50 Läufen vor


def test_repechage_cross_wiring_16(tournament) -> None:
    """Trostrunden über Kreuz: Runde 1 oben -> rep_b, Runde 2 unten -> rep_b (und umgekehrt für rep_a)."""
    group, people = make_group(tournament, 16)
    systems.build(group, people)
    main2 = list(group.matches.filter(bracket="main", round=2).order_by("slot"))
    rep_b2 = list(group.matches.filter(bracket="rep_b", round=2).order_by("slot"))
    rep_a2 = list(group.matches.filter(bracket="rep_a", round=2).order_by("slot"))
    # über Kreuz: rep_b nimmt die Verlierer der 2. Runde aus der unteren Hälfte, rep_a die aus der oberen
    assert [m.blue_from_id for m in rep_b2] == [main2[3].pk, main2[2].pk]
    assert [m.blue_from_id for m in rep_a2] == [main2[1].pk, main2[0].pk]
    main1 = list(group.matches.filter(bracket="main", round=1).order_by("slot"))
    rep_b1 = group.matches.filter(bracket="rep_b", round=1).order_by("slot")
    assert {m.white_from_id for m in rep_b1} | {m.blue_from_id for m in rep_b1} == {m.pk for m in main1[:4]}
    bronze = list(group.matches.filter(bracket="bronze").order_by("slot"))
    semis = list(group.matches.filter(bracket="semi").order_by("slot"))
    rep_final_a = group.matches.get(bracket="rep_a", round=3)
    rep_final_b = group.matches.get(bracket="rep_b", round=3)
    assert (bronze[0].white_from_id, bronze[0].blue_from_id) == (rep_final_a.pk, semis[0].pk)
    assert (bronze[1].white_from_id, bronze[1].blue_from_id) == (rep_final_b.pk, semis[1].pk)
    assert not bronze[0].blue_from_winner and bronze[0].white_from_winner
