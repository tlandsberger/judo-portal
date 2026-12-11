"""Kampfplan: Gruppen auf Matten verteilen und die Kämpfe je Matte in eine Reihenfolge bringen.

Nur Kämpfe, die noch nicht entschieden sind (``geplant``/``bereit``), werden angefasst; entschiedene Kämpfe behalten
ihre Matte und Reihenfolge. Ein noch nicht feststehender K.-o.-Kampf (``geplant``) bekommt erst eine Reihenfolge,
wenn beide Kämpfer feststehen (``bereit``).
"""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.db.models import F, Max

from . import services
from .models import Group, Match, MatchResult, MatchStatus, Tournament

DEFAULT_FIGHT_SECONDS = 180
CHANGEOVER_SECONDS = 60
OPEN = (MatchStatus.PLANNED, MatchStatus.READY)


def match_seconds(group: Group) -> int:
    """Geschätzte Dauer eines Kampfs der Gruppe: Kampfzeit der Altersklasse plus eine Minute Wechsel."""
    fight = group.age_class.fight_seconds if group.age_class_id and group.age_class else DEFAULT_FIGHT_SECONDS
    return fight + CHANGEOVER_SECONDS


def _open_matches(group: Group) -> list[Match]:
    return [m for m in group.matches.all() if m.status in OPEN]


def group_seconds(group: Group) -> int:
    """Geschätzte Dauer aller noch offenen Kämpfe der Gruppe."""
    return len(_open_matches(group)) * match_seconds(group)


def _sync_mat(group: Group) -> None:
    group.matches.filter(status__in=OPEN).exclude(mat=group.mat).update(mat=group.mat)


@transaction.atomic
def assign_mats(t: Tournament) -> None:
    """Gruppen ohne Matte gleichmäßig nach geschätzter Dauer verteilen; bestehende Zuordnungen bleiben."""
    mats = max(t.mats, 1)
    groups = list(t.groups.select_related("age_class").prefetch_related("matches").order_by("order", "number", "pk"))
    load = dict.fromkeys(range(1, mats + 1), 0)
    todo: list[Group] = []
    for g in groups:
        seconds = group_seconds(g)
        if g.mat is not None and 1 <= g.mat <= mats:
            load[g.mat] += seconds
        elif seconds:
            todo.append(g)
    for g in sorted(todo, key=lambda x: -group_seconds(x)):  # größte zuerst: gleichmäßigere Summen
        mat = min(load, key=lambda m: (load[m], m))
        load[mat] += group_seconds(g)
        g.mat = mat
        g.save(update_fields=["mat"])
    for g in groups:
        if g.mat is not None:
            _sync_mat(g)


@transaction.atomic
def set_mat(group: Group, mat: int, by: Any) -> None:
    """Gruppe von Hand einer Matte zuordnen (auch wenn die Matte dadurch voller wird)."""
    t = group.tournament
    if not 1 <= mat <= max(t.mats, 1):
        raise ValueError("Diese Matte gibt es nicht.")
    if group.mat == mat:
        return
    old = group.mat
    group.mat = mat
    group.save(update_fields=["mat"])
    _sync_mat(group)
    services.log(t, by, "group_mat", f"{group.name}: Matte {mat}", {"group": group.pk, "mat": [old, mat]})


def _sort_key(m: Match) -> tuple[int, int, int, int, int]:
    return (m.group.order, m.group.number, m.round, m.slot, m.pk)


def _rest(m: Match, history: list[set[int]]) -> float:
    """Kämpfe seit dem letzten Einsatz des am kürzesten pausierenden Kämpfers (unendlich, wenn keiner dran war)."""
    best = float("inf")
    for cid in (m.white_id, m.blue_id):
        for back, other in enumerate(reversed(history)):
            if cid in other:
                best = min(best, back)
                break
    return best


def _pick(pool: list[Match], history: list[set[int]], min_rest: int, last_group: int | None) -> Match:
    rested = [m for m in pool if _rest(m, history) >= min_rest]
    if rested:
        # Die Gruppe mit den meisten offenen Kämpfen zuerst (sonst bleibt eine Gruppe am Schluss ohne Pausen übrig);
        # bei Gleichstand die zuletzt gewählte Gruppe, damit Gruppen zusammenbleiben.
        left: dict[int, int] = {}
        for m in pool:
            left[m.group_id] = left.get(m.group_id, 0) + 1
        return min(rested, key=lambda m: (-left[m.group_id], m.group_id != last_group, pool.index(m)))
    return max(pool, key=lambda m: (_rest(m, history), -pool.index(m)))


@transaction.atomic
def order(t: Tournament) -> None:
    """Reihenfolge der bereiten Kämpfe je Matte setzen (idempotent).

    Gierig wird der nächste bereite Kampf gewählt, dessen Kämpfer in den letzten ``min_rest`` Kämpfen aller Matten nicht
    dran waren, bevorzugt aus der Gruppe mit den meisten offenen Kämpfen (bei Gleichstand der zuletzt gewählten);
    gibt es keinen, der mit der längsten Pause. Die Matten kommen abwechselnd an die Reihe, als liefen sie gleichzeitig.
    Kämpfe auf Gruppen ohne Matte bleiben unsortiert.
    """
    min_rest = services.settings_of(t).min_rest
    open_matches = list(
        Match.objects.filter(group__tournament=t, status__in=OPEN).select_related("group").order_by("pk")
    )
    ready: dict[int, list[Match]] = {m: [] for m in range(1, max(t.mats, 1) + 1)}
    for match in open_matches:
        if match.status == MatchStatus.PLANNED or match.group.mat is None:
            match.order = None
            match.mat = match.group.mat
            match.save(update_fields=["order", "mat"])
            continue
        match.mat = match.group.mat
        ready.setdefault(match.group.mat, []).append(match)
    for queue in ready.values():
        queue.sort(key=_sort_key)

    counters = {}
    for mat in ready:
        last = (
            Match.objects.filter(group__tournament=t, mat=mat, status__in=(MatchStatus.DONE, MatchStatus.VOID))
            .exclude(order=None)
            .order_by("-order")
            .values_list("order", flat=True)
            .first()
        )
        counters[mat] = (last or 0) + 1

    history: list[set[int]] = []
    if min_rest > 0:  # zuletzt entschiedene Kämpfe (aller Matten) zählen für die Pause mit
        decided = list(
            Match.objects.filter(group__tournament=t, status=MatchStatus.DONE)
            .exclude(white=None)
            .exclude(blue=None)
            .exclude(decided_at=None, order=None)
            .exclude(result__in=(MatchResult.FUSEN, MatchResult.KIKEN))  # nicht gekämpft: keine Pause nötig
            # nach Zeitpunkt der Entscheidung; ältere Kämpfe ohne Zeitpunkt nach Reihenfolge und Matte davor
            .order_by(F("decided_at").desc(nulls_last=True), F("order").desc(nulls_last=True), "-mat", "-pk")[:min_rest]
        )
        decided.reverse()
        history = [{c for c in (m.white_id, m.blue_id) if c} for m in decided]
    last_group: dict[int, int | None] = dict.fromkeys(ready)
    while any(ready.values()):
        for mat, pool in ready.items():
            if not pool:
                continue
            chosen = _pick(pool, history, min_rest, last_group[mat])
            pool.remove(chosen)
            chosen.order = counters[mat]
            counters[mat] += 1
            last_group[mat] = chosen.group_id
            history.append({c for c in (chosen.white_id, chosen.blue_id) if c})
            chosen.save(update_fields=["mat", "order"])


def append_ready(group: Group) -> None:
    """Kämpfe der Gruppe, die durch ein Ergebnis bereit geworden sind, hinten an ihre Matte hängen (höchste Nummer der
    Matte + 1), ohne den übrigen Plan umzustellen. Nur mit Matte und nur Kämpfe ohne Reihenfolge."""
    if group.mat is None:
        return
    fresh = list(group.matches.filter(status=MatchStatus.READY, order=None).order_by("round", "slot", "pk"))
    if not fresh:
        return
    last = (
        Match.objects.filter(group__tournament_id=group.tournament_id, mat=group.mat)
        .exclude(order=None)
        .aggregate(m=Max("order"))["m"]
        or 0
    )
    for offset, m in enumerate(fresh, start=1):
        m.mat, m.order = group.mat, last + offset
        m.save(update_fields=["mat", "order"])


def queue(t: Tournament, mat: int) -> list[Match]:
    """Offene Kämpfe der Matte in Reihenfolge; noch nicht feststehende (ohne Reihenfolge) am Ende."""
    matches = list(
        Match.objects.filter(group__tournament=t, mat=mat, status__in=OPEN).select_related(
            "group__age_class", "white", "blue"
        )
    )
    matches.sort(key=lambda m: (m.order is None, m.order or 0, *_sort_key(m)))
    return matches
