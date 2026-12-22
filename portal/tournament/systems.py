"""Kampfsysteme: Pool, vorgepooltes K.-o. und Doppel-K.-o. mit Trostrunde.

Abgleich mit der DJB-Wettkampfordnung: Die Seiten des DJB waren aus der Arbeitsumgebung nicht erreichbar; umgesetzt ist
der Ablauf aus Wissen, wie im Plan beschrieben. Festgehalten für das ADR (Task 10):

- Pool: jeder gegen jeden; Paarungen nach Berger-Tabelle, die Reihenfolge so umgestellt, dass zwischen zwei Kämpfen
  eines Wettkämpfers möglichst viele andere liegen. Bei 3 und 4 Kämpfern lassen sich direkt aufeinanderfolgende
  Kämpfe nicht ganz vermeiden (bei 4: höchstens zweimal, wie in der üblichen Liste 1–2, 3–4, 1–3, 2–4 …); ab 5 bis 8
  kämpft niemand zweimal hintereinander. Zwei Kämpfer: ``pair_bouts`` Kämpfe mit Farbwechsel, sobald einer uneinholbar
  vorn liegt, entfallen die übrigen (bei 3: der dritte nur bei 1:1).
- Vorgepooltes K.-o.: Pools A/B (gerade/ungerade Plätze der Auslosung), Halbfinale A1–B2 und B1–A2, Finale; zwei
  dritte Plätze, kein Kampf um Platz 3. Reihung im Pool: Siege, dann Punkte aus gewonnenen Kämpfen (Unterbewertung),
  bei zwei Gleichen der direkte Vergleich; bleiben drei oder mehr gleich, wird das Halbfinale nicht gefüllt und trägt
  den Hinweis „Stichkampf nötig“.
- Doppel-K.-o.: Hauptrunde auf die nächste Zweierpotenz, Freilose so verteilt, dass nie zwei Freilose aufeinander
  treffen (Setzliste über Bit-Umkehr). Alle Verlierer der Hauptrunde außer den Halbfinal-Verlierern kommen in die
  Trostrunde, je Hauptrunde abwechselnd über Kreuz (Wunsch des Maintainers: in der Trostrunde niemand gegen einen
  früheren Gegner): ``rep_b`` = Verlierer Runde 1 der oberen, Runde 2 der unteren, Runde 3 der oberen Hälfte …,
  ``rep_a`` umgekehrt. Je Trostrunde kämpfen zuerst die Verlierer der ersten Runde gegeneinander, die Sieger dann
  gegen die Verlierer der nächsten Hauptrunde (Sieger aus dem Bereich des Hauptrunden-Kampfs ``j`` gegen den
  Verlierer von ``j xor 1``), dann wieder untereinander, bis einer übrig ist. Bis 16 Kämpfer gibt es so nie eine
  Wiederholung in der Trostrunde; ab 32 werden gleiche Farben zweier offener Kämpfe derselben Trostrunden-Runde
  getauscht, geht das nicht, trägt der Kampf den Hinweis „Wiederholung“. Kampf um Platz 3: Standard Sieger ``rep_a``
  gegen Halbfinal-Verlierer oben, Sieger ``rep_b`` gegen den unten; wiederholt das eine Begegnung, die andere
  Paarung nicht, wird getauscht, sonst Hinweis „Wiederholung“. Plätze 1, 2, 3, 3, 5, 5, 7, 7 (7 = Verlierer der
  letzten Trostrunden-Kämpfe).
- Freilose sind Kämpfe mit einem Kämpfer, sofort entschieden („fusen“, 0 Punkte); der fehlende Verlierer kommt nicht in
  die Trostrunde, ein Trostrunden-Kampf ohne beide Kämpfer entfällt (``void``).
- Punkte: ``results.record`` schreibt dem Sieger die Punkte seiner Wertung (Ippon, Hansoku-make, Fusen-gachi, Kiken 10,
  Waza-ari 1, Entscheidung 0) und dem Verlierer 0; ``pool_ranking`` zählt nur die Punkte aus gewonnenen Kämpfen.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import Q

from .models import Competitor, Group, Match, MatchBracket, MatchResult, MatchStatus

if TYPE_CHECKING:
    from .services import Settings

POOL = "pool"
PREPOOL = "prepool"
DOUBLE_KO = "double_ko"

REMATCH = "Wiederholung"
PLAYOFF_NEEDED = "Stichkampf nötig"

KO_BRACKETS = (
    MatchBracket.MAIN,
    MatchBracket.REP_A,
    MatchBracket.REP_B,
    MatchBracket.SEMI,
    MatchBracket.FINAL,
    MatchBracket.BRONZE,
)
REP_BRACKETS = (MatchBracket.REP_A, MatchBracket.REP_B)
BRACKET_ORDER = {
    MatchBracket.POOL: 0,
    MatchBracket.POOL_A: 0,
    MatchBracket.POOL_B: 0,
    MatchBracket.MAIN: 1,
    MatchBracket.REP_A: 2,
    MatchBracket.REP_B: 2,
    MatchBracket.SEMI: 3,
    MatchBracket.BRONZE: 4,
    MatchBracket.FINAL: 5,
    MatchBracket.FRIENDLY: 6,
}
CLOSED = (MatchStatus.DONE, MatchStatus.VOID)


def system_for(n: int, s: Settings) -> str:
    """Kampfsystem für ``n`` Kämpfer nach den Einstellungen (zwei Kämpfer: Pool mit ``pair_bouts`` Kämpfen)."""
    if n <= 2 or n <= s.pool_max:
        return POOL
    if n <= s.prepool_max:
        return PREPOOL
    return DOUBLE_KO


def effective_system(group: Group, n: int, s: Settings) -> str:
    """Gewähltes System der Gruppe, wo es für ``n`` Kämpfer nicht geht, der Pool."""
    system = group.system or system_for(n, s)
    if n <= 2 or (system == PREPOOL and n < 4) or system not in (POOL, PREPOOL, DOUBLE_KO):
        return POOL
    return system


# Pool


def berger_rounds(n: int) -> list[list[tuple[int, int]]]:
    """Runden der Berger-Tabelle für ``n`` Kämpfer (Indizes 0 … n-1, bei ungeradem ``n`` hat je einer frei)."""
    m = n + (n % 2)
    players = list(range(m))
    rounds: list[list[tuple[int, int]]] = []
    for r in range(m - 1):
        pairs = []
        for i in range(m // 2):
            a, b = players[i], players[m - 1 - i]
            if a < n and b < n:
                pairs.append((a, b) if (r % 2 == 0 or i) else (b, a))
        rounds.append(pairs)
        players = [players[0], players[-1], *players[1:-1]]
    return rounds


def pool_sequence(n: int) -> list[tuple[int, int, int]]:
    """Kämpfe ``(runde, weiß, blau)`` in Kampfreihenfolge: Berger-Paarungen, gierig so geordnet, dass der nächste
    Kampf die längste Pause seiner beiden Kämpfer hat (Gleichstand: Berger-Reihenfolge)."""
    pending = [(r + 1, a, b) for r, pairs in enumerate(berger_rounds(n)) for a, b in pairs]
    last: dict[int, int] = {}
    sequence: list[tuple[int, int, int]] = []
    never = -(10**6)
    while pending:
        pos = len(sequence)

        def score(item: tuple[int, int, int], pos: int = pos) -> tuple[int, int]:
            gap_a, gap_b = pos - last.get(item[1], never), pos - last.get(item[2], never)
            return min(gap_a, gap_b), gap_a + gap_b

        best = max(enumerate(pending), key=lambda e: (score(e[1]), -e[0]))[1]
        pending.remove(best)
        last[best[1]] = last[best[2]] = pos
        sequence.append(best)
    return sequence


def _pool(group: Group, bracket: str, members: Sequence[Competitor]) -> list[Match]:
    return [
        Match.objects.create(
            group=group,
            bracket=bracket,
            round=rnd,
            slot=slot,
            white=members[a],
            blue=members[b],
            status=MatchStatus.READY,
        )
        for slot, (rnd, a, b) in enumerate(pool_sequence(len(members)))
    ]


def _pair(group: Group, members: Sequence[Competitor], bouts: int) -> list[Match]:
    white, blue = members
    return [
        Match.objects.create(
            group=group,
            bracket=MatchBracket.POOL,
            round=i + 1,
            slot=i,
            white=white if i % 2 == 0 else blue,
            blue=blue if i % 2 == 0 else white,
            status=MatchStatus.READY,
        )
        for i in range(max(1, bouts))
    ]


@dataclass
class Standing:
    competitor: Competitor
    wins: int
    points: int
    place: int
    tie: bool  # Gleichstand, den weder Punkte noch direkter Vergleich auflösen (Stichkampf nötig)


def pool_ranking(members: Iterable[Competitor], matches: Iterable[Match], manual: Sequence[int] = ()) -> list[Standing]:
    """Reihung im Pool: Siege, dann Punkte aus gewonnenen Kämpfen, bei zwei Gleichen der direkte Vergleich.
    Bleiben drei oder mehr gleich, bekommen sie denselben Platz und ``tie`` – außer ``manual`` (Reihung von Hand nach
    einem Stichkampf, ``Group.manual_ranking``) enthält alle des Blocks; dann gilt dessen Folge innerhalb des Blocks.
    Freundschaftskämpfe zählen nie."""
    members = list(members)
    position = {pk: i for i, pk in enumerate(manual)}
    done = [m for m in matches if m.status == MatchStatus.DONE and not m.friendly]
    stats = {c.pk: [0, 0] for c in members}
    for m in done:
        if m.winner_id in stats:
            stats[m.winner_id][0] += 1
            stats[m.winner_id][1] += m.white_points if m.winner_id == m.white_id else m.blue_points
    by_pk = {c.pk: c for c in members}
    keyed: dict[tuple[int, int], list[int]] = {}
    for pk, (wins, points) in stats.items():
        keyed.setdefault((wins, points), []).append(pk)
    standings: list[Standing] = []
    for key in sorted(keyed, reverse=True):
        pks = sorted(keyed[key])
        place = len(standings) + 1
        if len(pks) == 2:
            a, b = pks
            direct = [m.winner_id for m in done if {m.white_id, m.blue_id} == {a, b} and m.winner_id]
            wins_a, wins_b = direct.count(a), direct.count(b)
            if wins_a != wins_b:
                first, second = (a, b) if wins_a > wins_b else (b, a)
                standings.append(Standing(by_pk[first], *key, place, False))
                standings.append(Standing(by_pk[second], *key, place + 1, False))
                continue
        if len(pks) > 1 and all(pk in position for pk in pks):
            pks.sort(key=lambda pk: position[pk])
            standings.extend(Standing(by_pk[pk], *key, place + i, False) for i, pk in enumerate(pks))
            continue
        tie = len(pks) > 1
        standings.extend(Standing(by_pk[pk], *key, place, tie) for pk in pks)
    return standings


# K.-o.


def _bitrev(value: int, bits: int) -> int:
    return int(format(value, f"0{bits}b")[::-1], 2) if bits else 0


def _ko(group: Group, order: Sequence[Competitor]) -> list[Match]:
    n = len(order)
    levels = max(2, math.ceil(math.log2(n)))
    size = 2**levels
    positions: list[Competitor | None] = [None] * size
    for index, competitor in enumerate(order):
        positions[_bitrev(index, levels)] = competitor
    created: list[Match] = []

    def make(bracket: str, rnd: int, slot: int, **kwargs: object) -> Match:
        m = Match.objects.create(group=group, bracket=bracket, round=rnd, slot=slot, **kwargs)
        created.append(m)
        return m

    def main_bracket(r: int) -> str:
        return MatchBracket.MAIN if r <= levels - 2 else MatchBracket.SEMI

    rounds: dict[int, list[Match]] = {}
    rounds[1] = [
        make(
            main_bracket(1),
            1,
            k,
            white=positions[2 * k],
            blue=positions[2 * k + 1],
            status=MatchStatus.READY if positions[2 * k] and positions[2 * k + 1] else MatchStatus.PLANNED,
        )
        for k in range(size // 2)
    ]
    for r in range(2, levels):
        prev = rounds[r - 1]
        bracket = main_bracket(r)
        rounds[r] = [
            make(
                bracket, r if bracket == MatchBracket.MAIN else 1, k, white_from=prev[2 * k], blue_from=prev[2 * k + 1]
            )
            for k in range(len(prev) // 2)
        ]
    semis = rounds[levels - 1]
    make(MatchBracket.FINAL, 1, 0, white_from=semis[0], blue_from=semis[1])

    # Trostrunden über Kreuz: rep_b = Verlierer Runde 1 oben, Runde 2 unten, Runde 3 oben …; rep_a umgekehrt
    winners: dict[int, Match] = {}
    for half, bracket in ((0, MatchBracket.REP_B), (1, MatchBracket.REP_A)):
        if levels < 3:
            break
        losers = {}
        for r in range(1, levels - 1):
            side = half if r % 2 else 1 - half
            losers[r] = rounds[r][side * len(rounds[r]) // 2 : (side + 1) * len(rounds[r]) // 2]
        survivors: list[tuple[Match, bool]] = [(m, False) for m in losers[1]]  # (Kampf, Sieger?)
        rep_round = 1
        survivors = _pair_up(make, bracket, rep_round, survivors)
        for r in range(2, levels - 1):
            # über Kreuz: Sieger aus dem Bereich von Kampf j gegen den Verlierer von Kampf j xor 1
            crossed: list[tuple[Match, bool]] = []
            for j, entry in enumerate(survivors):
                crossed += [entry, (losers[r][j ^ 1], False)]
            survivors = _pair_up(make, bracket, rep_round + 1, crossed)
            survivors = _pair_up(make, bracket, rep_round + 2, survivors)
            rep_round += 2
        winners[half] = survivors[0][0]
    if winners:
        semi_upper, semi_lower = semis
        make(
            MatchBracket.BRONZE,
            1,
            0,
            white_from=winners[1],
            blue_from=semi_upper,
            blue_from_winner=False,
        )
        make(
            MatchBracket.BRONZE,
            1,
            1,
            white_from=winners[0],
            blue_from=semi_lower,
            blue_from_winner=False,
        )

    for m in rounds[1]:
        if m.status == MatchStatus.PLANNED:
            _settle_bye(m)
    for m in rounds[1]:
        if m.status in CLOSED:
            advance(m)
    return list(Match.objects.filter(pk__in=[m.pk for m in created]))


def _pair_up(
    make: Callable[..., Match], bracket: str, rnd: int, entries: list[tuple[Match, bool]]
) -> list[tuple[Match, bool]]:
    """Je zwei Einträge ``(Kampf, Sieger?)`` zu einem Kampf der Runde ``rnd`` zusammenführen."""
    return [
        (
            make(
                bracket,
                rnd,
                k,
                white_from=entries[2 * k][0],
                white_from_winner=entries[2 * k][1],
                blue_from=entries[2 * k + 1][0],
                blue_from_winner=entries[2 * k + 1][1],
            ),
            True,
        )
        for k in range(len(entries) // 2)
    ]


def _prepool(group: Group, order: Sequence[Competitor]) -> list[Match]:
    pool_a, pool_b = list(order[0::2]), list(order[1::2])
    created = _pool(group, MatchBracket.POOL_A, pool_a) + _pool(group, MatchBracket.POOL_B, pool_b)
    semi_1 = Match.objects.create(group=group, bracket=MatchBracket.SEMI, round=1, slot=0)
    semi_2 = Match.objects.create(group=group, bracket=MatchBracket.SEMI, round=1, slot=1)
    final = Match.objects.create(
        group=group, bracket=MatchBracket.FINAL, round=1, slot=0, white_from=semi_1, blue_from=semi_2
    )
    return [*created, semi_1, semi_2, final]


def build(g: Group, order: list[Competitor]) -> list[Match]:
    """Kämpfe der Gruppe in der ausgelosten Reihenfolge anlegen; Freilose sind danach schon entschieden."""
    from .services import settings_of

    s = settings_of(g.tournament)
    n = len(order)
    if n < 2:
        return []
    system = effective_system(g, n, s)
    if n == 2:
        return _pair(g, order, s.pair_bouts)
    if system == PREPOOL:
        return _prepool(g, order)
    if system == DOUBLE_KO:
        return _ko(g, order)
    return _pool(g, MatchBracket.POOL, order)


# Weiterrücken


def _settle_bye(m: Match) -> None:
    """Kampf mit festen Seiten abschließen: ein Kämpfer -> Freilos, keiner -> entfällt."""
    present = m.white or m.blue
    if present is not None:
        m.status, m.winner, m.result = MatchStatus.DONE, present, MatchResult.FUSEN
    else:
        m.status, m.winner, m.result = MatchStatus.VOID, None, MatchResult.NONE
    m.note = ""
    m.save(update_fields=["status", "winner", "result", "note"])


def _from_side(source: Match | None, winner: bool) -> tuple[bool, Competitor | None]:
    """(steht fest?, Kämpfer) für eine Seite, die aus ``source`` gefüllt wird."""
    if source is None:
        return True, None
    if source.status not in CLOSED:
        return False, None
    return True, (source.winner if winner else source.loser)


def _refresh(t: Match) -> bool:
    """Seiten von ``t`` aus den Vorkämpfen füllen; gibt zurück, ob ``t`` dabei abgeschlossen wurde."""
    if t.status in CLOSED:
        return False
    white_known, white = _from_side(t.white_from, t.white_from_winner) if t.white_from_id else (True, t.white)
    blue_known, blue = _from_side(t.blue_from, t.blue_from_winner) if t.blue_from_id else (True, t.blue)
    t.white, t.blue = white, blue
    if white_known and blue_known and (white is None or blue is None):
        _settle_bye(t)
        t.save(update_fields=["white", "blue"])
        return True
    t.status = MatchStatus.READY if white_known and blue_known else MatchStatus.PLANNED
    t.save(update_fields=["white", "blue", "status"])
    return False


def advance(m: Match) -> None:
    """Nach einem Ergebnis: Folgekämpfe füllen, Freilose sofort entscheiden, im Pool zu zweit überzählige Kämpfe
    streichen, im vorgepoolten K.-o. das Halbfinale besetzen, sobald ein Pool fertig ist."""
    group = m.group
    if m.bracket == MatchBracket.POOL:
        _void_decided_pair(group)
        return
    if m.bracket in (MatchBracket.POOL_A, MatchBracket.POOL_B):
        _fill_semis(group, m.bracket)
        return
    if m.bracket not in KO_BRACKETS:
        return
    followers = Match.objects.filter(Q(white_from=m) | Q(blue_from=m)).select_related(
        "white_from", "blue_from", "white", "blue"
    )
    for t in followers:
        if t.bracket == MatchBracket.BRONZE:
            _fill_bronze(group)
        elif _refresh(t):
            advance(t)
        elif t.status == MatchStatus.READY and t.bracket in REP_BRACKETS:
            _avoid_rematches(group, t.bracket, t.round)


def _fill_bronze(group: Group) -> None:
    """Kämpfe um Platz 3 erst besetzen, wenn beide Trostrunden-Sieger und beide Halbfinal-Verlierer feststehen.

    Standard: Sieger ``rep_a`` gegen Halbfinal-Verlierer oben, Sieger ``rep_b`` gegen den unten. Wiederholt das eine
    Begegnung, die andere Paarung aber nicht, werden die Halbfinal-Verlierer getauscht; wiederholen beide Paarungen
    eine Begegnung, bleibt der Standard mit Hinweis „Wiederholung“.
    """
    bouts = list(
        group.matches.filter(bracket=MatchBracket.BRONZE).select_related("white_from", "blue_from").order_by("slot")
    )
    if len(bouts) != 2 or any(b.status in CLOSED for b in bouts):
        return
    sides = [
        (_from_side(b.white_from, b.white_from_winner), _from_side(b.blue_from, b.blue_from_winner)) for b in bouts
    ]
    if not all(known for pair in sides for known, _ in pair):
        return
    (_, rep_0), (_, semi_0) = sides[0]
    (_, rep_1), (_, semi_1) = sides[1]

    def rematches(pairs: list[tuple[Competitor | None, Competitor | None]]) -> list[bool]:
        return [_met_before(group, a.pk if a else None, b.pk if b else None, ()) for a, b in pairs]

    default = rematches([(rep_0, semi_0), (rep_1, semi_1)])
    if any(default) and not any(rematches([(rep_0, semi_1), (rep_1, semi_0)])):
        _swap(bouts[0], bouts[1], "blue")
        bouts[0].save(update_fields=["blue_from", "blue_from_winner"])
        bouts[1].save(update_fields=["blue_from", "blue_from_winner"])
        default = [False, False]
    for bout, rematch in zip(bouts, default, strict=True):
        if not _refresh(bout):
            note = REMATCH if rematch and bout.status == MatchStatus.READY else ""
            if bout.note != note:
                bout.note = note
                bout.save(update_fields=["note"])


def _void_decided_pair(group: Group) -> None:
    """Zwei Kämpfer, mehrere Kämpfe: liegt einer uneinholbar vorn, entfallen die übrigen."""
    bouts = list(group.matches.filter(bracket=MatchBracket.POOL, friendly=False))
    competitors = {c for m in bouts for c in (m.white_id, m.blue_id)}
    if len(bouts) < 2 or len(competitors) != 2:
        return
    wins = [sum(1 for m in bouts if m.status == MatchStatus.DONE and m.winner_id == c) for c in competitors]
    remaining = [m for m in bouts if m.status not in CLOSED]
    if max(wins) > min(wins) + len(remaining):
        for m in remaining:
            m.status = MatchStatus.VOID
            m.save(update_fields=["status"])


def _pool_finished(group: Group, bracket: str) -> bool:
    pool = list(group.matches.filter(bracket=bracket, friendly=False).only("status"))
    return bool(pool) and all(m.status in CLOSED for m in pool)


def _fill_semis(group: Group, bracket: str) -> None:
    """Ist ein Pool fertig, seine Plätze 1 und 2 ins Halbfinale setzen (A1–B2, B1–A2); ungelöster Gleichstand lässt
    die Seite leer. Der Hinweis „Stichkampf nötig“ ergibt sich danach aus beiden Seiten jedes Halbfinales."""
    if not _pool_finished(group, bracket):
        return
    pool = list(group.matches.filter(bracket=bracket, friendly=False))
    members = {c for m in pool for c in (m.white, m.blue) if c is not None}
    standings = pool_ranking(members, pool, group.manual_ranking or ())
    first = [s for s in standings if s.place == 1]
    second = [s for s in standings if s.place == 2]
    first_clear = len(first) == 1
    second_clear = first_clear and len(second) == 1
    semi_1, semi_2 = group.matches.filter(bracket=MatchBracket.SEMI).order_by("slot")
    first_slot, second_slot = (semi_1, semi_2) if bracket == MatchBracket.POOL_A else (semi_2, semi_1)
    for semi, side, entry, clear in (
        (first_slot, "white", first, first_clear),
        (second_slot, "blue", second, second_clear),
    ):
        if semi.status in CLOSED:
            continue
        setattr(semi, side, entry[0].competitor if clear else None)
    # Seiten-Herkunft: Halbfinale 1 = A1 (weiß) – B2 (blau), Halbfinale 2 = B1 (weiß) – A2 (blau)
    finished = {pool: _pool_finished(group, pool) for pool in (MatchBracket.POOL_A, MatchBracket.POOL_B)}
    origin = {
        semi_1.pk: (MatchBracket.POOL_A, MatchBracket.POOL_B),
        semi_2.pk: (MatchBracket.POOL_B, MatchBracket.POOL_A),
    }
    for semi in (semi_1, semi_2):
        if semi.status in CLOSED:
            continue
        white_pool, blue_pool = origin[semi.pk]
        stuck = (finished[white_pool] and semi.white_id is None) or (finished[blue_pool] and semi.blue_id is None)
        semi.note = PLAYOFF_NEEDED if stuck else ""
        semi.status = MatchStatus.READY if semi.white_id and semi.blue_id else MatchStatus.PLANNED
        if semi.status == MatchStatus.PLANNED:
            semi.order = None  # steht nicht mehr fest: aus der Reihenfolge der Matte nehmen
        semi.save(update_fields=["white", "blue", "note", "status", "order"])


def refill_semis(group: Group) -> None:
    """Halbfinale des vorgepoolten K.-o. aus beiden fertigen Pools neu besetzen (nach einer Reihung von Hand)."""
    for bracket in (MatchBracket.POOL_A, MatchBracket.POOL_B):
        if group.matches.filter(bracket=bracket).exists():
            _fill_semis(group, bracket)


def _met_before(group: Group, a: int | None, b: int | None, exclude: Iterable[int]) -> bool:
    if a is None or b is None:
        return False
    return (
        group.matches.filter(status=MatchStatus.DONE, friendly=False)
        .filter(Q(white_id=a, blue_id=b) | Q(white_id=b, blue_id=a))
        .exclude(pk__in=list(exclude))
        .exists()
    )


def _avoid_rematches(group: Group, bracket: str, rnd: int) -> None:
    """Offene Kämpfe einer Trostrunden-Runde ohne Wiederholung: gleiche Farben zweier Kämpfe tauschen, sonst
    Hinweis „Wiederholung“."""
    ready = list(group.matches.filter(bracket=bracket, round=rnd, status=MatchStatus.READY).order_by("slot"))
    ids = [m.pk for m in ready]

    def rematch(m: Match) -> bool:
        return _met_before(group, m.white_id, m.blue_id, ids)

    for m in ready:
        if not rematch(m):
            continue
        for other in ready:
            if other.pk == m.pk:
                continue
            for side in ("white", "blue"):
                _swap(m, other, side)
                if not rematch(m) and not rematch(other):
                    m.save()
                    other.save()
                    break
                _swap(m, other, side)
            else:
                continue
            break
    for m in ready:
        note = REMATCH if rematch(m) else ""
        if m.note != note:
            m.note = note
            m.save(update_fields=["note"])


def _swap(a: Match, b: Match, side: str) -> None:
    for attr in (side, f"{side}_from", f"{side}_from_winner"):
        va, vb = getattr(a, attr), getattr(b, attr)
        setattr(a, attr, vb)
        setattr(b, attr, va)


# Platzierungen aus dem Baum


def ko_places(group: Group) -> list[tuple[int, Competitor]]:
    """Plätze aus dem K.-o.-Baum (vorgepoolt und Doppel-K.-o.), soweit entschieden: Finale 1/2, Kampf um Platz 3
    3/5 (ohne Kampf um Platz 3: Halbfinal-Verlierer 3), letzte Trostrunden-Kämpfe 7."""
    matches = list(group.matches.filter(friendly=False).select_related("white", "blue", "winner"))
    places: list[tuple[int, Competitor]] = []

    def done(m: Match) -> bool:
        return m.status == MatchStatus.DONE

    for m in matches:
        if m.bracket == MatchBracket.FINAL and done(m) and m.winner is not None:
            places.append((1, m.winner))
            if m.loser is not None:
                places.append((2, m.loser))
    bronze = [m for m in matches if m.bracket == MatchBracket.BRONZE]
    if bronze:
        for m in bronze:
            if done(m) and m.winner is not None:
                places.append((3, m.winner))
                if m.loser is not None:
                    places.append((5, m.loser))
        for bracket in REP_BRACKETS:
            rep = [m for m in matches if m.bracket == bracket]
            if rep:
                last = max(rep, key=lambda m: m.round)
                if last.loser is not None:
                    places.append((7, last.loser))
    else:
        for m in matches:
            if m.bracket == MatchBracket.SEMI and m.loser is not None:
                places.append((3, m.loser))
    return sorted(places, key=lambda p: p[0])


def stage_label(m: Match) -> str:
    """Kurzbezeichnung für Listen: „Runde 2“, „Pool A“, „Trostrunde B 1“, „Halbfinale“ …"""
    if m.bracket == MatchBracket.POOL:
        return f"Runde {m.round}"
    if m.bracket in (MatchBracket.MAIN,):
        return f"Runde {m.round}"
    if m.bracket in REP_BRACKETS:
        return f"{MatchBracket(m.bracket).label} {m.round}"
    return str(MatchBracket(m.bracket).label)


def sorted_matches(matches: Iterable[Match]) -> list[Match]:
    """Kämpfe in Lesereihenfolge: Pools, Hauptrunde, Trostrunden, Halbfinale, Platz 3, Finale."""

    def key(m: Match) -> tuple[int, int, int, str, int]:
        rank = BRACKET_ORDER.get(MatchBracket(m.bracket), 9)
        if rank == 0:  # Pools in Kampfreihenfolge, Pool A und B abwechselnd
            return rank, m.slot, 0, m.bracket, m.pk
        return rank, m.round, m.slot, m.bracket, m.pk

    return sorted(matches, key=key)
