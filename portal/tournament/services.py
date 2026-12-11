"""Fachlogik des Turniermanagements: Turnier am Termin anlegen, Einstellungen, Protokoll."""

from __future__ import annotations

import random
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields
from datetime import date
from typing import Any

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from . import classes, draw, grouping, source, systems
from .models import (
    AgeClass,
    Competitor,
    CompetitorStatus,
    Group,
    GroupSystem,
    Match,
    MatchBracket,
    MatchStatus,
    Tournament,
    TournamentKind,
    TournamentLog,
    WeightClass,
)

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


# Gruppen bilden


class GroupLocked(ValueError):
    """Die Gruppe hat schon ausgeloste Kämpfe und bleibt, wie sie ist."""

    def __init__(self) -> None:
        super().__init__("Gruppe hat schon Kämpfe – erst Auslosung zurücknehmen")


GENDER_NAMES = {"m": "Jungen", "w": "Mädchen"}
GRADE_LABELS = {f"kyu{n}": f"{n}. Kyu" for n in range(1, 10)} | {f"dan{n}": f"{n}. Dan" for n in range(1, 10)}


def candidates(members: Iterable[Competitor]) -> list[grouping.Candidate]:
    """Wettkämpfer als Eingabe für die Kostenfunktion und den Vorschlag (gewogen vor gemeldet)."""
    return [
        grouping.Candidate(
            id=c.pk,
            gender=c.gender,
            birth_year=c.birth_year,
            kg=c.weight,
            grade_rank=grouping.grade_rank(c.grade),
            club=c.club,
        )
        for c in members
    ]


def group_cost(group: Group) -> grouping.GroupCost:
    return grouping.cost(candidates(group.members.all()), settings_of(group.tournament))


def _weight_label(weight_class: WeightClass | None) -> str:
    if weight_class is None:
        return "ohne Gewicht"
    if weight_class.upper_kg is None:
        return f"+{_previous_limit(weight_class)} kg"
    return f"\u2212{weight_class.upper_kg.normalize():f} kg"


def _previous_limit(weight_class: WeightClass) -> str:
    """Die „+“-Klasse heißt nach der größten Obergrenze desselben Geschlechts (z. B. „+66 kg“)."""
    limits = [
        w.upper_kg
        for w in weight_class.age_class.weight_classes.all()
        if w.gender == weight_class.gender and w.upper_kg is not None
    ]
    return f"{max(limits).normalize():f}" if limits else ""


def _official_name(age_class: AgeClass, gender: str, weight_class: WeightClass | None) -> str:
    return f"{GENDER_NAMES.get(gender, 'Offen')} {age_class.name} {_weight_label(weight_class)}"


def _renumber(tournament: Tournament) -> None:
    for number, group in enumerate(tournament.groups.order_by("number", "pk"), start=1):
        name = f"Gruppe {number}" if group.age_class_id is None else group.name
        if (group.number, group.name, group.order) != (number, name, number):
            group.number, group.name, group.order = number, name, number
            group.save(update_fields=["number", "name", "order"])


def _common_gender(members: Iterable[Competitor]) -> str:
    genders = {c.gender for c in members if c.gender in ("m", "w")}
    return genders.pop() if len(genders) == 1 else ""


@transaction.atomic
def apply_proposal(tournament: Tournament, by: Any) -> int:
    """Gruppen neu vorschlagen und übernehmen; gibt die Zahl neuer Gruppen zurück.

    Festgehaltene Gruppen und Gruppen mit ausgelosten Kämpfen bleiben mit ihrer Besetzung unverändert, alle anderen
    werden ersetzt. Berücksichtigt werden nur Wettkämpfer, die da sind (nicht „nicht erschienen“/„ausgeschieden“).
    """
    for group in tournament.groups.all():
        if not (group.fixed or group.has_matches):
            group.delete()  # Mitglieder fallen auf „ohne Gruppe“ zurück
    tournament.competitors.filter(group__isnull=True).update(weight_changed_after_grouping=False)
    pool = list(tournament.competitors.filter(status=CompetitorStatus.PRESENT, group__isnull=True))
    by_id = {c.pk: c for c in pool}

    cached = Tournament.objects.prefetch_related("age_classes__weight_classes").get(pk=tournament.pk)
    official_ids: list[int] = []
    for c in pool:
        if c.birth_year is None:
            continue
        age_class = classes.age_class_for(cached, tournament.day.year - c.birth_year)
        if age_class is not None and age_class.mode == TournamentKind.OFFICIAL:
            official_ids.append(c.pk)

    created = 0
    start = tournament.groups.aggregate(m=Max("number"))["m"] or 0
    age_classes = {a.pk: a for a in cached.age_classes.all()}
    weight_classes = {w.pk: w for a in cached.age_classes.all() for w in a.weight_classes.all()}
    official_groups = grouping.official(candidates(by_id[i] for i in official_ids), cached)
    for (age_pk, gender, weight_pk), ids in sorted(
        official_groups.items(),
        key=lambda item: (
            age_classes[item[0][0]].order if item[0][0] else 0,
            item[0][1],
            weight_classes[item[0][2]].order if item[0][2] else 999,
        ),
    ):
        age_class = age_classes[age_pk] if age_pk else None
        weight_class = weight_classes[weight_pk] if weight_pk else None
        if age_class is None:
            continue  # ``official`` bekommt nur Wettkämpfer mit offizieller Altersklasse
        group = Group.objects.create(
            tournament=tournament,
            number=start + created + 1,
            name=_official_name(age_class, gender, weight_class),
            age_class=age_class,
            gender=gender if gender in ("m", "w") else "",
            weight_class=weight_class,
        )
        Competitor.objects.filter(pk__in=ids).update(group=group)
        created += 1

    rest = [by_id[i] for i in by_id if i not in set(official_ids)]
    for ids in grouping.propose(candidates(rest), settings_of(tournament)):
        members = [by_id[i] for i in ids]
        group = Group.objects.create(
            tournament=tournament,
            number=start + created + 1,
            name="Gruppe",
            gender=_common_gender(members),
        )
        Competitor.objects.filter(pk__in=ids).update(group=group)
        created += 1

    _renumber(tournament)
    log(tournament, by, "groups_proposed", f"Gruppenvorschlag übernommen: {created} neue Gruppen", {"groups": created})
    return created


def move(competitor: Competitor, group: Group | None, by: Any) -> None:
    """Wettkämpfer in eine Gruppe (oder aus allen) verschieben; von Hand ist alles erlaubt, nur nicht in/aus Gruppen
    mit Kämpfen."""
    old = competitor.group
    if (old.pk if old else None) == (group.pk if group else None):
        return
    if (old is not None and old.has_matches) or (group is not None and group.has_matches):
        raise GroupLocked
    competitor.group = group
    competitor.weight_changed_after_grouping = False
    competitor.save(update_fields=["group", "weight_changed_after_grouping"])
    log(
        competitor.tournament,
        by,
        "competitor_moved",
        f"{competitor} \u2192 {group.name if group else 'Ohne Gruppe'}",
        {"competitor": competitor.pk, "group": [old.pk if old else None, group.pk if group else None]},
    )


@transaction.atomic
def split(group: Group, ids: Iterable[int], by: Any) -> Group:
    """Die genannten Mitglieder in eine neue Gruppe (gleiche Klasse) abtrennen."""
    if group.has_matches:
        raise GroupLocked
    chosen = list(group.members.filter(pk__in=list(ids)))
    if not chosen or len(chosen) == group.members.count():
        raise ValueError("Wähle mindestens einen, aber nicht alle Wettkämpfer der Gruppe aus.")
    tournament = group.tournament
    number = (tournament.groups.aggregate(m=Max("number"))["m"] or 0) + 1
    new = Group.objects.create(
        tournament=tournament,
        number=number,
        order=number,
        name=f"{group.name} (2)" if group.age_class_id else f"Gruppe {number}",
        age_class=group.age_class,
        gender=_common_gender(chosen) if group.age_class_id is None else group.gender,
        weight_class=group.weight_class,
    )
    Competitor.objects.filter(pk__in=[c.pk for c in chosen]).update(group=new, weight_changed_after_grouping=False)
    if group.age_class_id is None:
        group.gender = _common_gender(group.members.all())
        group.save(update_fields=["gender"])
    log(
        tournament,
        by,
        "group_split",
        f"{group.name} geteilt: {len(chosen)} Wettkämpfer in {new.name}",
        {"group": group.pk, "new": new.pk, "competitors": [c.pk for c in chosen]},
    )
    return new


@transaction.atomic
def merge(a: Group, b: Group, by: Any) -> Group:
    """Gruppe ``b`` in ``a`` aufgehen lassen."""
    if a.pk == b.pk:
        raise ValueError("Eine Gruppe lässt sich nicht mit sich selbst zusammenlegen.")
    if a.has_matches or b.has_matches:
        raise GroupLocked
    moved = list(b.members.values_list("pk", flat=True))
    Competitor.objects.filter(pk__in=moved).update(group=a, weight_changed_after_grouping=False)
    if a.gender != b.gender:
        a.gender = _common_gender(a.members.all()) if a.age_class_id is None else a.gender
    a.save(update_fields=["gender"])
    name = b.name
    b.delete()
    _renumber(a.tournament)
    log(a.tournament, by, "group_merged", f"{name} in {a.name} zusammengelegt", {"group": a.pk, "competitors": moved})
    return a


def set_fixed(group: Group, fixed: bool, by: Any) -> None:
    if group.fixed == fixed:
        return
    group.fixed = fixed
    group.save(update_fields=["fixed"])
    log(group.tournament, by, "group_fixed", f"{group.name}: {'festgehalten' if fixed else 'nicht mehr festgehalten'}")


# Auslosung


class DrawLocked(ValueError):
    """Die Gruppe hat schon Ergebnisse; die Auslosung bleibt."""

    def __init__(self) -> None:
        super().__init__("Gruppe hat schon Ergebnisse – die Auslosung lässt sich nicht mehr ändern")


def _results() -> Any:
    """``results`` und ``schedule`` importieren ``services``; deshalb erst bei Gebrauch laden."""
    from . import results

    return results


DRAW_MODE_LABELS = dict(DRAW_MODES)
SYSTEM_LABELS = {value: label for value, label in GroupSystem.choices if value}


def drawn_competitor_ids(tournament: Tournament) -> set[int]:
    """IDs aller Wettkämpfer, die schon ausgelost sind (Gruppe mit Kämpfen oder in einem Kampf)."""
    matches = Match.objects.filter(group__tournament=tournament)
    ids = set(tournament.competitors.filter(group__in=matches.values("group_id")).values_list("pk", flat=True))
    for white, blue in matches.values_list("white_id", "blue_id"):
        ids.update(i for i in (white, blue) if i)
    return ids


def group_matches(group: Group) -> list[Match]:
    """Kämpfe der Gruppe in Lesereihenfolge (für die Gruppenkarte), je mit ``label`` („Runde 1“, „Finale“ …);
    leere, entfallene Trostrunden-Kämpfe bleiben weg."""
    matches = systems.sorted_matches(
        group.matches.select_related("white", "blue", "winner").exclude(
            status=MatchStatus.VOID, white__isnull=True, blue__isnull=True
        )
    )
    for m in matches:
        m.label = systems.stage_label(m)  # type: ignore[attr-defined]
    return matches


def set_draw_options(group: Group, system: str, draw_mode: str, by: Any) -> None:
    """Kampfsystem (leer = automatisch) und Auslosung (leer = Turnier-Standard) der Gruppe festlegen; wirkt beim
    nächsten Auslosen."""
    if system not in dict(GroupSystem.choices) or draw_mode not in ("", *DRAW_MODE_LABELS):
        raise ValueError("Unbekanntes Kampfsystem oder unbekannte Auslosung.")
    if (group.system, group.draw_mode) == (system, draw_mode):
        return
    if _results().has_decided_bout(group):
        raise DrawLocked
    old = [group.system, group.draw_mode]
    group.system, group.draw_mode = system, draw_mode
    group.save(update_fields=["system", "draw_mode"])
    log(
        group.tournament,
        by,
        "group_options",
        f"{group.name}: {SYSTEM_LABELS.get(system, 'automatisch')}, "
        f"{DRAW_MODE_LABELS.get(draw_mode, 'Turnier-Standard')}",
        {"group": group.pk, "system": [old[0], system], "draw_mode": [old[1], draw_mode]},
    )


@transaction.atomic
def draw_group(g: Group, by: Any, seed: int | None = None) -> list[Match]:
    """Gruppe auslosen (oder neu auslosen) und die Kämpfe anlegen; nur solange es keine Ergebnisse gibt.

    Bisherige Kämpfe (ohne Ergebnis) werden gelöscht, Freundschaftskämpfe bleiben. Der Seed steht an der Gruppe und im
    Protokoll, damit sich die Auslosung nachvollziehen lässt.
    """
    if _results().has_decided_bout(g):
        raise DrawLocked
    members = sorted(g.members.filter(status=CompetitorStatus.PRESENT), key=lambda c: c.pk)
    if len(members) < 2:
        raise ValueError("Zum Auslosen braucht die Gruppe mindestens zwei Wettkämpfer.")
    if seed is None:
        seed = random.SystemRandom().randrange(1, 2**31)
    settings = settings_of(g.tournament)
    mode = g.draw_mode or settings.draw_mode
    order = draw.order(members, mode, seed)
    g.matches.filter(friendly=False).delete()
    g.draw_seed = seed
    g.save(update_fields=["draw_seed"])
    from . import schedule

    matches = systems.build(g, order)
    schedule.sync_mat(g)  # Kämpfe einer Gruppe mit Matte stehen sofort im Kampfplan
    schedule.append_ready(g)
    system = systems.effective_system(g, len(members), settings)
    log(
        g.tournament,
        by,
        "group_drawn",
        f"{g.name} ausgelost: {SYSTEM_LABELS[system]}, {DRAW_MODE_LABELS.get(mode, mode)} (Seed {seed})",
        {"group": g.pk, "seed": seed, "system": system, "draw_mode": mode, "order": [c.pk for c in order]},
    )
    return matches


@transaction.atomic
def undo_draw(g: Group, by: Any) -> None:
    """Auslosung zurücknehmen: Kämpfe löschen (nur ohne Ergebnisse); danach lässt sich die Gruppe wieder ändern."""
    if _results().has_decided_bout(g):
        raise DrawLocked
    deleted, _ = g.matches.filter(friendly=False).delete()
    g.draw_seed = None
    g.save(update_fields=["draw_seed"])
    if deleted:
        log(g.tournament, by, "draw_undone", f"Auslosung von {g.name} zurückgenommen", {"group": g.pk})


# Freundschaftskämpfe


def bout_counts(tournament: Tournament) -> dict[int, int]:
    """Zahl der Kämpfe (ohne entfallene, mit geplanten) je Wettkämpfer im ganzen Turnier."""
    counts: dict[int, int] = {}
    for white, blue in (
        Match.objects.filter(group__tournament=tournament).exclude(status=MatchStatus.VOID).values_list("white", "blue")
    ):
        for cid in (white, blue):
            if cid is not None:
                counts[cid] = counts.get(cid, 0) + 1
    return counts


def suggest_friendlies(c: Competitor, s: Settings, limit: int = 3) -> list[Competitor]:
    """Gegner für einen Freundschaftskampf: Wer außerhalb der eigenen Gruppe am besten passt (kleinste Kosten für das
    Paar), bei gleichen Kosten bevorzugt, wer bisher die wenigsten Kämpfe hat. Wer schon gegen ``c`` einen offenen
    Freundschaftskampf hat, wird nicht noch einmal vorgeschlagen."""
    taken: set[int] = set()
    for white, blue in Match.objects.filter(
        group__tournament=c.tournament, friendly=True, status__in=(MatchStatus.PLANNED, MatchStatus.READY)
    ).values_list("white", "blue"):
        if c.pk in (white, blue):
            taken.update(x for x in (white, blue) if x is not None)
    counts = bout_counts(c.tournament)
    own = candidates([c])[0]
    scored = []
    for other in c.tournament.competitors.filter(status=CompetitorStatus.PRESENT).exclude(pk=c.pk):
        if other.pk in taken or (c.group_id is not None and other.group_id == c.group_id):
            continue
        pair = grouping.cost([own, candidates([other])[0]], s)
        scored.append((round(pair.total, 6), counts.get(other.pk, 0), other.pk, other))
    scored.sort(key=lambda item: item[:3])
    return [item[3] for item in scored[:limit]]


@transaction.atomic
def add_friendly(g: Group, white: Competitor, blue: Competitor, by: Any) -> Match:
    """Freundschaftskampf in der Gruppe ``g`` anlegen; ein Kämpfer darf aus einer anderen Gruppe kommen. Er ist sofort
    bereit, zählt nicht für die Platzierung und rückt nichts weiter."""
    tournament = g.tournament
    if white.pk == blue.pk:
        raise ValueError("Ein Wettkämpfer kann nicht gegen sich selbst kämpfen.")
    if white.tournament_id != tournament.pk or blue.tournament_id != tournament.pk:
        raise ValueError("Beide Wettkämpfer müssen zum Turnier gehören.")
    if not white.status == blue.status == CompetitorStatus.PRESENT:
        raise ValueError("Beide Wettkämpfer müssen dabei sein.")
    open_pair = Match.objects.filter(
        group__tournament=tournament, friendly=True, status__in=(MatchStatus.PLANNED, MatchStatus.READY)
    ).filter(Q(white=white, blue=blue) | Q(white=blue, blue=white))
    if open_pair.exists():
        raise ValueError("Zwischen den beiden gibt es schon einen offenen Freundschaftskampf.")
    last_slot = g.matches.filter(friendly=True).aggregate(m=Max("slot"))["m"] or 0
    match = Match.objects.create(
        group=g,
        bracket=MatchBracket.FRIENDLY,
        round=0,
        slot=last_slot + 1,
        white=white,
        blue=blue,
        friendly=True,
        mat=g.mat,
        status=MatchStatus.READY,
    )
    log(
        tournament,
        by,
        "friendly_added",
        f"Freundschaftskampf {white} \u2013 {blue} ({g.name})",
        {"group": g.pk, "match": match.pk, "white": white.pk, "blue": blue.pk},
    )
    return match


@transaction.atomic
def remove_friendly(match: Match, by: Any) -> None:
    """Freundschaftskampf entfernen, solange er kein Ergebnis hat."""
    if not match.friendly:
        raise ValueError("Das ist kein Freundschaftskampf.")
    if match.status == MatchStatus.DONE:
        raise ValueError("Der Freundschaftskampf hat schon ein Ergebnis.")
    group = match.group
    text = f"{match.white} \u2013 {match.blue}"
    pk = match.pk
    match.delete()
    log(group.tournament, by, "friendly_removed", f"Freundschaftskampf {text} entfernt ({group.name})", {"match": pk})


@dataclass(frozen=True)
class MemberPlacement:
    tournament_id: int
    title: str
    day: date
    group: str
    place: int


def placements_for_member(member_id: int) -> list[MemberPlacement]:
    """Plätze eines Mitglieds in Turnieren, neueste zuerst. Gezählt werden nur fertige Gruppen: Einzelgruppe (kampflos
    Platz 1) oder alle Kämpfe (ohne Freundschaftskämpfe) abgeschlossen."""
    results = _results()
    found: list[MemberPlacement] = []
    groups = (
        Group.objects.filter(members__member_id=member_id)
        .select_related("tournament")
        .order_by("-tournament__day", "-tournament_id", "number", "pk")
        .distinct()
    )
    today = timezone.localdate()
    for group in groups:
        # erst ab dem Turniertag: eine am Vorabend gebildete Einzelgruppe ist noch kein Platz
        if group.tournament.day > today or not results.is_finished(group):
            continue
        for p in results.placements(group):
            if p.competitor.member_id == member_id:
                t = group.tournament
                found.append(MemberPlacement(t.pk, t.title, t.day, group.name, p.place))
    return found
