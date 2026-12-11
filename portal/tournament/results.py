"""Ergebnisse von Hand eintragen und korrigieren, Ausfälle von Wettkämpfern, Platzierungen.

Punkte (Unterbewertung, wie ``systems.pool_ranking`` sie liest): Der Sieger bekommt die Punkte seiner Wertung, der
Verlierer immer 0 – Ippon, Hansoku-make, Fusen-gachi und Kiken 10, Waza-ari 1, Entscheidung (Yuko/Hantei) 0. Das
entspricht der Pool-Wertung der IJF-Regeln, die die DJB-WKO übernimmt (Abgleich aus Wissen, die DJB-Seiten waren aus
der Arbeitsumgebung nicht erreichbar; festgehalten fürs ADR). Freilose bleiben bei 0 Punkten und zählen nicht als Sieg.

Fällt ein Wettkämpfer aus („nicht erschienen“ oder „ausgeschieden“), gewinnt der Gegner jeden offenen Kampf mit
Fusen-gachi, solange der Ausgefallene im Turnier noch keinen Kampf gekämpft hat, danach mit Kiken. Rückt er im
K.-o. später in einen Kampf (Trostrunde, Kampf um Platz 3), wird auch der sofort für den Gegner entschieden; fehlen
beide, entfällt der Kampf. Offene Freundschaftskämpfe des Ausgefallenen entfallen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import schedule, services, systems
from .models import Competitor, CompetitorStatus, Group, Match, MatchBracket, MatchResult, MatchStatus

POINTS: dict[str, int] = {
    MatchResult.IPPON: 10,
    MatchResult.HANSOKU: 10,
    MatchResult.FUSEN: 10,
    MatchResult.KIKEN: 10,
    MatchResult.WAZAARI: 1,
    MatchResult.YUKO_DECISION: 0,
    MatchResult.DRAW: 0,
}
RESULT_LABELS: dict[str, str] = {
    MatchResult.IPPON: "Ippon",
    MatchResult.WAZAARI: "Waza-ari",
    MatchResult.YUKO_DECISION: "Entscheidung (Yuko/Hantei)",
    MatchResult.HANSOKU: "Hansoku-make",
    MatchResult.FUSEN: "Fusen-gachi",
    MatchResult.KIKEN: "Kiken",
    MatchResult.DRAW: "Unentschieden",
}


class CorrectionBlocked(ValueError):
    def __init__(self) -> None:
        super().__init__("Ein Folgekampf hat schon ein Ergebnis. Korrigiere zuerst diesen Kampf.")


@dataclass
class Placement:
    place: int
    competitor: Competitor
    wins: int
    points: int
    playoff: bool = False  # Gleichstand im fertigen Pool, den nichts auflöst: „Stichkampf nötig“


def _validate(m: Match, winner: Competitor | None, result: str) -> None:
    if result not in POINTS:
        raise ValueError("Bitte wähle eine Wertung.")
    if m.white_id is None or m.blue_id is None:
        raise ValueError("Für diesen Kampf stehen noch nicht beide Wettkämpfer fest.")
    if result == MatchResult.DRAW:
        if not m.friendly:
            raise ValueError("Unentschieden gibt es nur im Freundschaftskampf.")
        if winner is not None:
            raise ValueError("Ein Unentschieden hat keinen Sieger.")
    elif winner is None or winner.pk not in (m.white_id, m.blue_id):
        raise ValueError("Der Sieger muss in diesem Kampf stehen.")


def _apply(m: Match, winner: Competitor | None, result: str) -> None:
    points = POINTS[result]
    m.status = MatchStatus.DONE
    m.winner = winner
    m.result = result
    m.white_points = points if winner is not None and winner.pk == m.white_id else 0
    m.blue_points = points if winner is not None and winner.pk == m.blue_id else 0


def _describe(m: Match) -> str:
    return f"{m.group.name}, {systems.stage_label(m)}: {m.white or '–'} – {m.blue or '–'}"


def _outcome(m: Match) -> str:
    if m.status == MatchStatus.VOID:
        return "entfällt"
    if m.winner is None:
        return RESULT_LABELS.get(m.result, m.result)
    return f"{m.winner} gewinnt ({RESULT_LABELS.get(m.result, m.result)})"


def _fresh(m: Match) -> Match:
    return Match.objects.select_related("group__tournament", "white", "blue", "winner").get(pk=m.pk)


@transaction.atomic
def record(m: Match, winner: Competitor | None, result: str, by: Any) -> None:
    """Ergebnis eines bereiten Kampfs eintragen; danach rückt der K.-o. weiter. ``winner`` ist nur beim Unentschieden
    eines Freundschaftskampfs ``None``."""
    m = _fresh(m)
    if m.status != MatchStatus.READY:
        raise ValueError("Der Kampf ist nicht offen.")
    _validate(m, winner, result)
    _apply(m, winner, result)
    m.decided_at = timezone.now()
    m.save()
    services.log(
        m.group.tournament,
        by,
        "match_result",
        f"{_describe(m)}: {_outcome(m)}",
        {"match": m.pk, "winner": m.winner_id, "result": result},
    )
    if not m.friendly:
        systems.advance(m)
        _settle_absent(m.group, by)


def _has_result(m: Match) -> bool:
    """Entschieden und kein Freilos (auch ein Fusen-gachi/Kiken wegen Ausfalls ist ein Ergebnis)."""
    return m.status == MatchStatus.DONE and m.white_id is not None and m.blue_id is not None


def has_decided_bout(g: Group) -> bool:
    """Gibt es in der Gruppe mindestens einen entschiedenen Kampf (ohne Freundschaftskämpfe und Freilose)? Danach
    bleibt die Auslosung."""
    return any(_has_result(m) for m in g.matches.filter(friendly=False, status=MatchStatus.DONE))


def is_single(g: Group) -> bool:
    """Genau ein Wettkämpfer da und keine Kämpfe (außer Freundschaftskämpfen): kampflos Platz 1."""
    return (
        g.members.filter(status=CompetitorStatus.PRESENT).count() == 1 and not g.matches.filter(friendly=False).exists()
    )


def has_results(g: Group) -> bool:
    """Hat die Gruppe ein Ergebnis zum Anzeigen: ein entschiedener Kampf oder eine Einzelgruppe (kampflos Platz 1)?"""
    return has_decided_bout(g) or is_single(g)


def is_finished(g: Group) -> bool:
    """Sind die Plätze endgültig: Einzelgruppe oder alle Kämpfe (ohne Freundschaftskämpfe) abgeschlossen?"""
    if is_single(g):
        return True
    matches = list(g.matches.filter(friendly=False))
    return bool(matches) and all(m.status in systems.CLOSED for m in matches) and has_decided_bout(g)


def _dependents(m: Match) -> list[Match]:
    """Folgekämpfe, die nach einer Korrektur neu besetzt werden; ``CorrectionBlocked``, wenn einer ein Ergebnis hat."""
    group = m.group
    if m.bracket in (MatchBracket.POOL_A, MatchBracket.POOL_B):
        semis = list(group.matches.filter(bracket=MatchBracket.SEMI))
        if any(s.status == MatchStatus.DONE for s in semis):
            raise CorrectionBlocked
        return []
    if m.bracket not in systems.KO_BRACKETS:
        return []
    found: dict[int, Match] = {}
    stack = [m]
    while stack:
        current = stack.pop()
        for t in Match.objects.filter(Q(white_from=current) | Q(blue_from=current)):
            if t.pk in found:
                continue
            if t.bracket == MatchBracket.BRONZE:
                # beide Kämpfe um Platz 3 werden zusammen besetzt
                bronze = list(group.matches.filter(bracket=MatchBracket.BRONZE))
                if any(_has_result(b) for b in bronze):
                    raise CorrectionBlocked
                found.update({b.pk: b for b in bronze})
                continue
            if _has_result(t):
                raise CorrectionBlocked
            found[t.pk] = t
            stack.append(t)
    return list(found.values())


def _reset(t: Match) -> None:
    t.status = MatchStatus.PLANNED
    t.winner = None
    t.result = MatchResult.NONE
    t.white_points = t.blue_points = 0
    t.note = ""
    t.decided_at = None
    t.order = None
    if t.white_from_id:
        t.white = None
    if t.blue_from_id:
        t.blue = None
    t.save()


@transaction.atomic
def correct(m: Match, winner: Competitor | None, result: str, by: Any) -> None:
    """Ergebnis eines entschiedenen Kampfs ändern; nur solange kein Folgekampf ein Ergebnis hat. Folgekämpfe werden
    danach neu besetzt."""
    m = _fresh(m)
    if not _has_result(m):
        raise ValueError("Nur entschiedene Kämpfe lassen sich korrigieren.")
    _validate(m, winner, result)
    if m.winner_id == (winner.pk if winner else None) and m.result == result:
        return
    # im K.-o. zählt für die Folgekämpfe nur der Sieger: ändert sich nur die Wertung, bleibt alles, wie es ist
    same_winner_ko = m.bracket in systems.KO_BRACKETS and m.winner_id == (winner.pk if winner else None)
    resets = [] if m.friendly or same_winner_ko else _dependents(m)
    before = _outcome(m)
    old = {"winner": m.winner_id, "result": m.result}
    _apply(m, winner, result)
    if m.decided_at is None:  # der Zeitpunkt des Kampfs bleibt, er wurde nicht neu gekämpft
        m.decided_at = timezone.now()
    m.save()
    services.log(
        m.group.tournament,
        by,
        "match_corrected",
        f"{_describe(m)}: korrigiert von „{before}“ auf „{_outcome(m)}“",
        {"match": m.pk, "winner": [old["winner"], m.winner_id], "result": [old["result"], result]},
    )
    if m.friendly or same_winner_ko:
        return
    for t in resets:
        _reset(t)
    if m.bracket == MatchBracket.POOL:
        _revive_pool(m.group)
    systems.advance(m)
    _settle_absent(m.group, by)


def _revive_pool(group: Group) -> None:
    """Gestrichene Kämpfe zu zweit wieder öffnen (``advance`` streicht sie erneut, wenn es entschieden bleibt)."""
    for t in group.matches.filter(bracket=MatchBracket.POOL, friendly=False, status=MatchStatus.VOID).select_related(
        "white", "blue"
    ):
        if t.white and t.blue and t.white.status == t.blue.status == CompetitorStatus.PRESENT:
            t.status = MatchStatus.READY
            t.save(update_fields=["status"])


# Ausfälle


def _out(c: Competitor | None) -> bool:
    return c is not None and c.status != CompetitorStatus.PRESENT


def _has_fought(c: Competitor) -> bool:
    """Hat der Wettkämpfer im Turnier schon einen Kampf gekämpft (auch Freundschaftskampf)? Fusen-gachi und ein
    Kiken-Sieg zählen nicht."""
    return (
        Match.objects.filter(group__tournament_id=c.tournament_id, status=MatchStatus.DONE)
        .filter(Q(white=c) | Q(blue=c))
        .exclude(white=None)
        .exclude(blue=None)
        .exclude(result=MatchResult.FUSEN)
        .exclude(result=MatchResult.KIKEN, winner=c)  # Gegner ausgefallen: nicht gekämpft
        .exists()
    )


def _decide_for_opponent(m: Match, by: Any) -> None:
    if _out(m.white) and _out(m.blue):
        m.status, m.winner, m.result = MatchStatus.VOID, None, MatchResult.NONE
        m.white_points = m.blue_points = 0
    else:
        absent, winner = (m.white, m.blue) if _out(m.white) else (m.blue, m.white)
        fought = absent is not None and _has_fought(absent)
        _apply(m, winner, MatchResult.KIKEN if fought else MatchResult.FUSEN)
    m.decided_at = timezone.now()
    m.save()
    services.log(
        m.group.tournament,
        by,
        "match_withdrawal",
        f"{_describe(m)}: {_outcome(m)}, Wettkämpfer fällt aus",
        {"match": m.pk, "winner": m.winner_id, "result": m.result},
    )
    systems.advance(m)


def _settle_absent(group: Group, by: Any) -> None:
    """Bereite Kämpfe mit ausgefallenem Wettkämpfer für den Gegner entscheiden, bis keiner mehr übrig ist; danach
    neu bereite Kämpfe hinten an die Matte hängen."""
    while True:
        ready = group.matches.filter(status=MatchStatus.READY, friendly=False).select_related(
            "group__tournament", "white", "blue"
        )
        m = next((x for x in ready.order_by("pk") if _out(x.white) or _out(x.blue)), None)
        if m is None:
            break
        _decide_for_opponent(m, by)
    schedule.append_ready(group)


@transaction.atomic
def withdraw(c: Competitor, by: Any) -> None:
    """Wettkämpfer fällt aus: offene Kämpfe gehen an die Gegner, offene Freundschaftskämpfe entfallen."""
    open_matches = Match.objects.filter(
        Q(white=c) | Q(blue=c), status__in=(MatchStatus.PLANNED, MatchStatus.READY)
    ).select_related("group")
    groups: dict[int, Group] = {}
    for m in open_matches:
        if m.friendly:
            m.status = MatchStatus.VOID
            m.save(update_fields=["status"])
            services.log(
                m.group.tournament,
                by,
                "match_withdrawal",
                f"Freundschaftskampf {m.white} – {m.blue} entfällt, Wettkämpfer fällt aus",
                {"match": m.pk},
            )
        else:
            groups[m.group_id] = m.group
    for group in groups.values():
        _settle_absent(group, by)


# Platzierungen


def placements(g: Group) -> list[Placement]:
    """Plätze der Gruppe, soweit entschieden. Pool (auch zu zweit): Siege, dann Punkte, dann direkter Vergleich
    (``systems.pool_ranking``); bleibt im fertigen Pool ein Gleichstand, gleicher Platz und ``playoff``. Vorgepooltes
    K.-o. und Doppel-K.-o. aus dem Baum (``systems.ko_places``). Freundschaftskämpfe zählen nie."""
    matches = list(g.matches.filter(friendly=False).select_related("white", "blue", "winner"))
    if not matches:
        single = list(g.members.filter(status=CompetitorStatus.PRESENT)) if is_single(g) else []
        return [Placement(1, c, 0, 0) for c in single]
    if any(m.bracket == MatchBracket.POOL for m in matches):
        members = {c for m in matches for c in (m.white, m.blue) if c is not None}
        finished = all(m.status in systems.CLOSED for m in matches)
        return [
            Placement(s.place, s.competitor, s.wins, s.points, s.tie and finished)
            for s in systems.pool_ranking(members, matches, g.manual_ranking or ())
        ]
    stats: dict[int, list[int]] = {}
    for m in matches:
        if _has_result(m) and m.winner_id is not None:
            entry = stats.setdefault(m.winner_id, [0, 0])
            entry[0] += 1
            entry[1] += m.white_points if m.winner_id == m.white_id else m.blue_points
    placed = []
    for place, c in systems.ko_places(g):
        wins, points = stats.get(c.pk, [0, 0])
        placed.append(Placement(place, c, wins, points))
    return sorted(placed, key=lambda p: (p.place, p.competitor.last_name, p.competitor.first_name, p.competitor.pk))


def playoff_needed(g: Group, placed: list[Placement] | None = None) -> bool:
    """Braucht die Gruppe einen Stichkampf (Pool mit Gleichstand oder Halbfinale mit Hinweis)?"""
    placed = placements(g) if placed is None else placed
    return any(p.playoff for p in placed) or g.matches.filter(note=systems.PLAYOFF_NEEDED).exists()


# Reihung von Hand (nach einem Stichkampf)

MANUAL_HINT = "Stichkampf austragen, danach Reihung festlegen"


class RankingLocked(ValueError):
    def __init__(self) -> None:
        super().__init__("Das Halbfinale hat schon ein Ergebnis; die Reihung bleibt, wie sie ist.")


def tied_blocks(g: Group) -> list[tuple[int, list[Competitor]]]:
    """Gleichstände fertiger Pools, die ohne Reihung von Hand bestehen bleiben: je Pool und Platz ``(Platz, Block)``."""
    blocks: list[tuple[int, list[Competitor]]] = []
    for bracket in (MatchBracket.POOL, MatchBracket.POOL_A, MatchBracket.POOL_B):
        pool = list(g.matches.filter(bracket=bracket, friendly=False).select_related("white", "blue"))
        if not pool or not all(m.status in systems.CLOSED for m in pool):
            continue
        members = {c for m in pool for c in (m.white, m.blue) if c is not None}
        by_place: dict[int, list[Competitor]] = {}
        for s in systems.pool_ranking(members, pool):
            if s.tie:
                by_place.setdefault(s.place, []).append(s.competitor)
        blocks += [(p, by_place[p]) for p in sorted(by_place)]
    return blocks


def _check_ranking_open(g: Group) -> None:
    if g.matches.filter(bracket=MatchBracket.SEMI, status=MatchStatus.DONE).exists():
        raise RankingLocked


@transaction.atomic
def set_manual_ranking(g: Group, ids: list[int], by: Any) -> None:
    """Reihung eines gleichstehenden Blocks festlegen (``ids`` in Platzfolge). Ersetzt die bisherige Reihung dieser
    Wettkämpfer; im vorgepoolten K.-o. wird danach das Halbfinale besetzt."""
    blocks = [{c.pk for c in block} for _, block in tied_blocks(g)]
    if len(set(ids)) != len(ids) or set(ids) not in blocks:
        raise ValueError("Bitte gib jedem gleichstehenden Wettkämpfer einen eigenen Platz.")
    _check_ranking_open(g)
    g.refresh_from_db(fields=["manual_ranking"])
    old = list(g.manual_ranking or [])
    g.manual_ranking = [pk for pk in old if pk not in ids] + ids
    g.save(update_fields=["manual_ranking"])
    by_pk = {c.pk: str(c) for c in Competitor.objects.filter(pk__in=ids)}
    services.log(
        g.tournament,
        by,
        "group_manual_ranking",
        f"{g.name}: Reihung festgelegt ({', '.join(by_pk[pk] for pk in ids)})",
        {"group": g.pk, "manual_ranking": [old, g.manual_ranking]},
    )
    _after_ranking(g, by)


@transaction.atomic
def clear_manual_ranking(g: Group, by: Any) -> None:
    """Reihung von Hand aufheben; nur solange das Halbfinale kein Ergebnis hat."""
    g.refresh_from_db(fields=["manual_ranking"])
    if not g.manual_ranking:
        return
    _check_ranking_open(g)
    old = list(g.manual_ranking)
    g.manual_ranking = []
    g.save(update_fields=["manual_ranking"])
    services.log(
        g.tournament,
        by,
        "group_manual_ranking",
        f"{g.name}: Reihung von Hand aufgehoben",
        {"group": g.pk, "manual_ranking": [old, []]},
    )
    _after_ranking(g, by)


def _after_ranking(g: Group, by: Any) -> None:
    if g.matches.filter(bracket=MatchBracket.SEMI).exists():
        systems.refill_semis(g)
        _settle_absent(g, by)
