from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.forms import modelformset_factory
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from portal.accounts.permissions import role_required
from portal.core import audit

from . import classes, competitors, devices, export, grouping, results, schedule, services, source, systems
from .forms import AgeClassForm, CompetitorForm, ResultForm, SettingsForm, WeighForm
from .models import (
    AgeClass,
    Competitor,
    CompetitorStatus,
    Device,
    DeviceTask,
    Group,
    GroupSystem,
    Match,
    MatchStatus,
    Tournament,
)

_manage_events = role_required(*source.MANAGE_EVENTS)


def _see_results(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Ergebnisse sehen die Turnierleitung und die Übungsleiter dieses Termins; alle anderen bekommen 403."""

    @wraps(view)
    def wrapper(request: HttpRequest, pk: int, *args: Any, **kwargs: Any) -> HttpResponse:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        tournament = get_object_or_404(Tournament, pk=pk)
        if not (
            request.user.has_role(*source.MANAGE_EVENTS)
            or source.is_team_member(tournament.occurrence_id, request.user)
        ):
            raise PermissionDenied
        return view(request, pk, *args, **kwargs)

    return wrapper


def manage(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Nur die Turnierleitung; ein gekoppeltes Gerät ohne Anmeldung bekommt 403 statt der Anmeldeseite."""
    guarded = _manage_events(view)

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if not request.user.is_authenticated and devices.COOKIE in request.COOKIES:
            raise PermissionDenied
        return guarded(request, *args, **kwargs)

    return wrapper


def tournament_access(*tasks: str) -> Callable[[Callable[..., HttpResponse]], Callable[..., HttpResponse]]:
    """Turnierleitung (``MANAGE_EVENTS``) oder ein gekoppeltes, gültiges Gerät mit einer der Aufgaben für **dieses**
    Turnier. Ohne Login und ohne Gerät geht es zur Anmeldung, sonst gibt es 403."""

    def decorator(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
        @wraps(view)
        def wrapper(request: HttpRequest, pk: int, *args: Any, **kwargs: Any) -> HttpResponse:
            tournament = get_object_or_404(Tournament, pk=pk)
            request.tournament_device = None  # type: ignore[attr-defined]
            user = request.user
            if user.is_authenticated and user.has_role(*source.MANAGE_EVENTS):
                return view(request, pk, *args, **kwargs)
            device = devices.current(request, tournament)
            if device is not None and device.task in tasks:
                request.tournament_device = device  # type: ignore[attr-defined]
                return view(request, pk, *args, **kwargs)
            if user.is_authenticated or devices.COOKIE in request.COOKIES:
                raise PermissionDenied
            return redirect_to_login(request.get_full_path())

        return wrapper

    return decorator


def _actor(request: HttpRequest) -> Any:
    """Wer handelt: das gekoppelte Gerät oder der angemeldete Benutzer."""
    return getattr(request, "tournament_device", None) or request.user


@manage
@require_POST
def tournament_create(request: HttpRequest, occurrence_id: int) -> HttpResponse:
    try:
        tournament = services.create_for_occurrence(occurrence_id, request.user)
    except source.OccurrenceNotFound as exc:
        raise Http404 from exc
    return redirect("tournament_overview", pk=tournament.pk)


@manage
def tournament_overview(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    return render(
        request,
        "tournament/overview.html",
        {"tournament": tournament, "log": tournament.log.all()[:20]},
    )


@manage
def tournament_settings(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    current = services.settings_of(tournament)
    form = SettingsForm(request.POST or None, settings=current)
    if request.method == "POST" and form.is_valid():
        new = form.to_settings()
        if new != current:
            services.save_settings(tournament, new)
            services.log(tournament, request.user, "settings", "Einstellungen geändert")
        messages.success(request, "Einstellungen gespeichert.")
        return redirect("tournament_overview", pk=tournament.pk)
    return render(request, "tournament/settings.html", {"tournament": tournament, "form": form})


@manage
def tournament_classes(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    locked = classes.is_locked(tournament)
    if request.method == "POST" and request.POST.get("action") == "template":
        if locked:
            messages.error(request, "Es gibt schon ausgeloste Kämpfe; die Klassen bleiben, wie sie sind.")
        else:
            classes.load_template(tournament)
            services.log(tournament, request.user, "classes_template", "DJB-Klassen geladen")
            messages.success(request, "Die DJB-Klassen sind geladen.")
        return redirect("tournament_classes", pk=tournament.pk)
    formset_class = modelformset_factory(AgeClass, form=AgeClassForm, extra=1, can_delete=True)
    queryset = tournament.age_classes.all()
    formset = formset_class(request.POST or None, queryset=queryset)
    if request.method == "POST" and formset.is_valid():
        if locked:
            messages.error(request, "Es gibt schon ausgeloste Kämpfe; die Klassen bleiben, wie sie sind.")
            return redirect("tournament_classes", pk=tournament.pk)
        changed = formset.has_changed()
        for form in formset.forms:
            if form.instance.pk is None and not form.has_changed():
                continue
            form.instance.tournament = tournament
        formset.save()
        if changed:
            services.log(tournament, request.user, "classes", "Klassen geändert")
        messages.success(request, "Klassen gespeichert.")
        return redirect("tournament_classes", pk=tournament.pk)
    return render(request, "tournament/classes.html", {"tournament": tournament, "formset": formset, "locked": locked})


@manage
def tournament_competitors(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    return render(
        request,
        "tournament/competitors.html",
        {
            "tournament": tournament,
            "competitors": tournament.competitors.all(),
            "statuses": CompetitorStatus.choices,
        },
    )


@manage
@require_POST
def tournament_competitors_sync(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    result = competitors.sync(tournament, request.user)
    if result.added:
        messages.success(request, f"{result.added} Wettkämpfer übernommen.")
    else:
        messages.info(request, "Es gibt keine neuen Anmeldungen zu übernehmen.")
    return redirect("tournament_competitors", pk=tournament.pk)


@manage
def tournament_competitor_add(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    form = CompetitorForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        competitors.add_late(tournament, form.cleaned_data, request.user)
        messages.success(request, "Nachmeldung gespeichert.")
        return redirect("tournament_competitors", pk=tournament.pk)
    return render(
        request,
        "tournament/competitor_form.html",
        {"tournament": tournament, "form": form, "competitor": None},
    )


@manage
def tournament_competitor_edit(request: HttpRequest, pk: int, competitor_id: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    competitor = get_object_or_404(Competitor, pk=competitor_id, tournament=tournament)
    form = CompetitorForm(request.POST or None, instance=competitor)
    if request.method == "POST" and form.is_valid():
        # ModelForm hat die Instanz schon verändert; ``update`` vergleicht gegen den Stand in der Datenbank
        fresh = Competitor.objects.get(pk=competitor.pk)
        competitors.update(fresh, form.cleaned_data, request.user)
        messages.success(request, "Änderungen gespeichert.")
        return redirect("tournament_competitors", pk=tournament.pk)
    return render(
        request,
        "tournament/competitor_form.html",
        {"tournament": tournament, "form": form, "competitor": competitor},
    )


@manage
@require_POST
def tournament_competitor_status(request: HttpRequest, pk: int, competitor_id: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    competitor = get_object_or_404(Competitor, pk=competitor_id, tournament=tournament)
    status = request.POST.get("status", "")
    if status not in CompetitorStatus.values:
        return HttpResponseBadRequest("Unbekannter Status")
    leaving = status != CompetitorStatus.PRESENT and competitor.status != status
    if leaving and competitors.in_draw(competitor) and request.POST.get("confirm") != "1":
        return render(
            request,
            "tournament/competitor_status_confirm.html",
            {
                "tournament": tournament,
                "competitor": competitor,
                "status": status,
                "label": CompetitorStatus(status).label,
            },
        )
    try:
        competitors.set_status(competitor, status, request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("tournament_competitors", pk=tournament.pk)


# Geräte koppeln


@manage
def tournament_devices(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create":
            # Stufe 1: nur die Waage ist anlegbar
            if request.POST.get("task") == DeviceTask.SCALE:
                devices.create(tournament, DeviceTask.SCALE, by=request.user)
                messages.success(request, "Gerät angelegt. Scanne den QR-Code oder gib den Einmalcode am Gerät ein.")
            else:
                messages.error(request, "Diese Aufgabe gibt es noch nicht.")
        elif action == "revoke":
            device = get_object_or_404(Device, pk=request.POST.get("device") or 0, tournament=tournament)
            devices.revoke(device, request.user)
            messages.success(request, f"{device.label} ist entzogen.")
        return redirect("tournament_devices", pk=tournament.pk)
    now = timezone.now()
    pending, paired = [], []
    for device in tournament.devices.filter(revoked_at__isnull=True):
        if device.paired_at is not None:
            paired.append(device)
        elif device.code_expires_at > now:
            pending.append(
                {"device": device, "code": devices.display_code(device.code), "url": devices.pair_url(device)}
            )
    return render(
        request,
        "tournament/devices.html",
        {
            "tournament": tournament,
            "pending": pending,
            "paired": paired,
            "now": now,
            "pair_page": f"{settings.BASE_URL}{reverse('tournament_pair')}",
        },
    )


@manage
def tournament_device_qr(request: HttpRequest, pk: int, device_id: int, kind: str) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    device = get_object_or_404(Device, pk=device_id, tournament=tournament)
    if kind not in ("svg", "png") or device.paired_at is not None or device.revoked_at is not None:
        raise Http404
    content_type = "image/svg+xml" if kind == "svg" else "image/png"
    return HttpResponse(devices.qr(device, kind), content_type=content_type)


def _paired(request: HttpRequest, device: Device | None) -> HttpResponse:
    if device is None:
        return render(
            request,
            "tournament/pair.html",
            {"error": "Code ungültig oder abgelaufen. Lass in der Turnierleitung einen neuen Code anzeigen."},
        )
    response = redirect(devices.start_url(device))
    devices.set_cookie(request, response, device)
    return response


def tournament_pair(request: HttpRequest) -> HttpResponse:
    """Öffentlich: Einmalcode eingeben."""
    if request.method == "POST":
        return _paired(request, devices.pair_by_code(request.POST.get("code", "")))
    return render(request, "tournament/pair.html", {})


def tournament_pair_token(request: HttpRequest, token: str) -> HttpResponse:
    """Öffentlich: Ziel des QR-Codes. GET fragt nur nach (Link-Vorschauen dürfen nichts verbrauchen), POST koppelt."""
    if request.method == "POST":
        return _paired(request, devices.pair_by_token(token))
    device = devices.peek_token(token)
    if device is None:
        return _paired(request, None)
    return render(request, "tournament/pair_confirm.html", {"device": device})


# Wiegen


def _weigh_page(request: HttpRequest, tournament: Tournament, errors: dict[int, Any] | None = None) -> HttpResponse:
    errors = errors or {}
    drawn = services.drawn_competitor_ids(tournament)
    rows = [
        {
            "competitor": c,
            "error": errors.get(c.pk),
            "value": request.POST.get("kg", "") if c.pk in errors else "",
            "drawn": c.pk in drawn,
        }
        for c in tournament.competitors.exclude(status=CompetitorStatus.WITHDRAWN)
    ]
    return render(
        request,
        "tournament/weigh.html",
        {"tournament": tournament, "rows": rows, "device": getattr(request, "tournament_device", None)},
    )


@tournament_access(DeviceTask.SCALE)
def tournament_weigh(request: HttpRequest, pk: int) -> HttpResponse:
    return _weigh_page(request, get_object_or_404(Tournament, pk=pk))


@tournament_access(DeviceTask.SCALE)
@require_POST
def tournament_weigh_competitor(request: HttpRequest, pk: int, competitor_id: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    competitor = get_object_or_404(Competitor, pk=competitor_id, tournament=tournament)
    drawn = competitors.in_draw(competitor)
    if "absent" in request.POST:
        # nach der Auslosung entscheidet „nicht erschienen“ alle offenen Kämpfe: nur über die Wettkämpferliste
        if drawn:
            messages.error(request, f"{competitor}: Nach der Auslosung nur durch die Turnierleitung.")
        else:
            competitors.set_status(competitor, CompetitorStatus.ABSENT, _actor(request))
            messages.success(request, f"{competitor}: nicht erschienen.")
        return redirect("tournament_weigh", pk=tournament.pk)
    form = WeighForm(request.POST)
    if not form.is_valid():
        return _weigh_page(request, tournament, {competitor.pk: form.errors["kg"][0]})
    competitors.weigh(competitor, form.cleaned_data["kg"], _actor(request))
    kg = f"{form.cleaned_data['kg'].normalize():f}".replace(".", ",")
    messages.success(request, f"{competitor}: {kg} kg eingetragen.")
    if drawn and competitor.status == CompetitorStatus.ABSENT:
        messages.warning(
            request,
            f"{competitor} bleibt „nicht erschienen“, die Kämpfe sind schon ausgelost. Ändern kann das die "
            "Turnierleitung.",
        )
    return redirect("tournament_weigh", pk=tournament.pk)


# Gruppen


def _span(values: list[int], joiner: str = "\u2013") -> str:
    return (
        "" if not values else str(min(values)) if min(values) == max(values) else f"{min(values)}{joiner}{max(values)}"
    )


def _kg(value: Any) -> str:
    return f"{value:.1f}".replace(".", ",")


def _card(group: Group | None, tournament: Tournament, targets: list[Group]) -> dict[str, Any]:
    """Daten einer Gruppenkarte; ``group=None`` ist das Feld „Ohne Gruppe“."""
    if group is None:
        members = list(tournament.competitors.filter(group__isnull=True, status=CompetitorStatus.PRESENT))
        return {"group": None, "members": members, "targets": targets, "tournament": tournament}
    members = list(group.members.all())
    cost = services.group_cost(group)
    kgs = [c.weight for c in members if c.weight is not None]
    ranks = sorted({grouping.grade_rank(c.grade) for c in members if grouping.grade_rank(c.grade) >= 0})
    labels = [services.GRADE_LABELS[grouping.GRADES[r]] for r in (ranks[:1] + ranks[-1:])]
    weight_span = ""
    if kgs:
        weight_span = f"{_kg(min(kgs))}\u2013{_kg(max(kgs))} kg" if min(kgs) != max(kgs) else f"{_kg(min(kgs))} kg"
        if cost.weight_pct is not None:
            weight_span += f" ({int(cost.weight_pct)} %)"
    return {
        "group": group,
        "members": members,
        "targets": [g for g in targets if g.pk != group.pk],
        "tournament": tournament,
        "cost": cost,
        "years": _span([c.birth_year for c in members if c.birth_year is not None]),
        "weight_span": weight_span,
        "grades": "\u2013".join(dict.fromkeys(labels)),
        "gender_label": services.GENDER_NAMES.get(group.gender, "offen"),
        "single": len(members) == 1,
        "locked": group.has_matches,
        "matches": services.group_matches(group),
        "has_results": results.has_decided_bout(group),
        "ranking": _ranking_blocks(group),
        "systems": GroupSystem.choices,
        "draw_modes": [("", "Turnier-Standard"), *services.DRAW_MODES],
    }


def _ranking_blocks(group: Group) -> dict[str, Any] | None:
    """Daten für „Reihung festlegen“: gleichstehende Blöcke fertiger Pools mit dem Platz aus der Reihung von Hand."""
    if not group.has_matches:
        return None
    blocks = results.tied_blocks(group)
    if not blocks:
        return None
    manual = list(group.manual_ranking or [])
    rows = []
    for start, block in blocks:
        known = all(c.pk in manual for c in block)
        ordered = sorted(block, key=lambda c: manual.index(c.pk)) if known else block
        rows.append(
            {
                "places": list(range(start, start + len(block))),
                "competitors": [{"competitor": c, "place": start + ordered.index(c)} for c in block],
                "set": known,
            }
        )
    return {"blocks": rows, "manual": bool(manual), "hint": results.MANUAL_HINT}


def _cards(tournament: Tournament, group_ids: list[int | None] | None = None) -> list[dict[str, Any]]:
    targets = list(tournament.groups.all())
    if group_ids is None:
        wanted: list[Group | None] = [*targets, None]
    else:
        by_pk = {g.pk: g for g in targets}
        wanted = [by_pk[i] if i is not None else None for i in dict.fromkeys(group_ids) if i is None or i in by_pk]
    return [_card(g, tournament, targets) for g in wanted]


def _wants_cards(request: HttpRequest) -> bool:
    return request.headers.get("X-Requested-With") == "fetch"


@manage
def tournament_groups(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    if request.method == "POST":
        created = services.apply_proposal(tournament, request.user)
        messages.success(request, f"Vorschlag übernommen: {created} neue Gruppen.")
        return redirect("tournament_groups", pk=tournament.pk)
    cards = _cards(tournament)
    return render(
        request,
        "tournament/groups.html",
        {"tournament": tournament, "cards": cards[:-1], "unassigned": cards[-1]},
    )


@manage
@require_POST
def tournament_move(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    competitor = get_object_or_404(Competitor, pk=request.POST.get("competitor") or 0, tournament=tournament)
    raw = request.POST.get("group", "")
    if not raw:
        return HttpResponseBadRequest("Gruppe fehlt")
    target = None if raw == "none" else get_object_or_404(Group, pk=raw, tournament=tournament)
    old = competitor.group_id
    status = 200
    try:
        services.move(competitor, target, request.user)
    except services.GroupLocked as exc:
        messages.error(request, str(exc))
        status = 409
    if _wants_cards(request):
        if status != 200:
            return HttpResponse(status=status)  # die Meldung zeigt die Seite nach dem Neuladen
        return render(
            request,
            "tournament/_group_cards.html",
            {"cards": _cards(tournament, [old, target.pk if target else None])},
        )
    return redirect("tournament_groups", pk=tournament.pk)


@manage
@require_POST
def tournament_group_action(request: HttpRequest, pk: int, group_id: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    group = get_object_or_404(Group, pk=group_id, tournament=tournament)
    action = request.POST.get("action")
    try:
        if action in ("fix", "unfix"):
            services.set_fixed(group, action == "fix", request.user)
        elif action == "split":
            ids = [int(i) for i in request.POST.getlist("competitor") if i.isdigit()]
            new = services.split(group, ids, request.user)
            messages.success(request, f"{new.name} angelegt.")
        elif action == "merge":
            other = get_object_or_404(Group, pk=request.POST.get("other") or 0, tournament=tournament)
            merged_name = other.name
            services.merge(group, other, request.user)
            group.refresh_from_db()  # ``_renumber`` kann den Namen ändern
            messages.success(request, f"{merged_name} in {group.name} zusammengelegt.")
        elif action == "draw":
            with transaction.atomic():  # schlägt die Auslosung fehl, bleiben auch System und Modus unverändert
                services.set_draw_options(
                    group, request.POST.get("system", ""), request.POST.get("draw_mode", ""), request.user
                )
                services.draw_group(group, request.user)
            messages.success(request, f"{group.name} ausgelost.")
        elif action == "undo_draw":
            services.undo_draw(group, request.user)
            messages.success(request, f"Auslosung von {group.name} zurückgenommen.")
        else:
            return HttpResponseBadRequest("Unbekannte Aktion")
    except (services.GroupLocked, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect("tournament_groups", pk=tournament.pk)


# Freundschaftskämpfe


@manage
def tournament_friendlies(request: HttpRequest, pk: int, group_id: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    group = get_object_or_404(Group, pk=group_id, tournament=tournament)
    members = list(group.members.filter(status=CompetitorStatus.PRESENT))
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "add":
                white = get_object_or_404(Competitor, pk=request.POST.get("white") or 0, tournament=tournament)
                blue = get_object_or_404(Competitor, pk=request.POST.get("blue") or 0, tournament=tournament)
                if white.group_id != group.pk:
                    return HttpResponseBadRequest("Wettkämpfer gehört nicht zur Gruppe")
                services.add_friendly(group, white, blue, request.user)
                messages.success(request, f"Freundschaftskampf {white} \u2013 {blue} angelegt.")
            elif action == "remove":
                match = get_object_or_404(Match, pk=request.POST.get("match") or 0, group=group, friendly=True)
                services.remove_friendly(match, request.user)
                messages.success(request, "Freundschaftskampf entfernt.")
            else:
                return HttpResponseBadRequest("Unbekannte Aktion")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("tournament_friendlies", pk=tournament.pk, group_id=group.pk)
    current = services.settings_of(tournament)
    counts = services.bout_counts(tournament)
    everyone = list(tournament.competitors.filter(status=CompetitorStatus.PRESENT))
    rows = [
        {
            "competitor": c,
            "suggestions": [
                {"competitor": o, "bouts": counts.get(o.pk, 0)} for o in services.suggest_friendlies(c, current)
            ],
            "others": [o for o in everyone if o.pk != c.pk],
        }
        for c in members
    ]
    friendlies = group.matches.filter(friendly=True).select_related("white", "blue").order_by("slot", "pk")
    return render(
        request,
        "tournament/friendly_form.html",
        {"tournament": tournament, "group": group, "rows": rows, "friendlies": friendlies},
    )


# Kampfplan


@manage
def tournament_schedule(request: HttpRequest, pk: int) -> HttpResponse:
    tournament = get_object_or_404(Tournament, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "assign":
                schedule.assign_mats(tournament)
                schedule.order(tournament)
                services.log(tournament, request.user, "mats_assigned", "Gruppen auf Matten verteilt")
                messages.success(request, "Die Gruppen sind auf die Matten verteilt.")
            elif action == "order":
                schedule.order(tournament)
                services.log(tournament, request.user, "schedule_ordered", "Kampfplan neu geordnet")
                messages.success(request, "Der Kampfplan ist neu geordnet.")
            elif action == "set_mat":
                group = get_object_or_404(Group, pk=request.POST.get("group") or 0, tournament=tournament)
                mat = request.POST.get("mat", "")
                schedule.set_mat(group, int(mat) if mat.isdigit() else 0, request.user)
                schedule.order(tournament)
                messages.success(request, f"{group.name} ist Matte {group.mat} zugeordnet.")
            else:
                return HttpResponseBadRequest("Unbekannte Aktion")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("tournament_schedule", pk=tournament.pk)
    mats = []
    for number in range(1, max(tournament.mats, 1) + 1):
        queue = schedule.queue(tournament, number)
        seconds = sum(schedule.match_seconds(m.group) for m in queue)
        mats.append({"number": number, "queue": queue, "minutes": round(seconds / 60)})
    groups = [
        g
        for g in tournament.groups.prefetch_related("matches")
        if any(m.status in schedule.OPEN for m in g.matches.all())
    ]
    unassigned = [g for g in groups if g.mat is None]
    return render(
        request,
        "tournament/schedule.html",
        {
            "tournament": tournament,
            "mats": mats,
            "groups": groups,
            "mat_numbers": range(1, max(tournament.mats, 1) + 1),
            "unassigned": unassigned,
        },
    )


# Ergebnisse

RESULT_BACK = {"schedule": "tournament_schedule", "results": "tournament_results"}


@manage
def tournament_result(request: HttpRequest, pk: int, match_id: int) -> HttpResponse:
    """Ergebnis eines Kampfs eintragen oder korrigieren (Turnierleitung; Geräte an der Matte folgen in Stufe 2)."""
    tournament = get_object_or_404(Tournament, pk=pk)
    match = get_object_or_404(
        Match.objects.select_related("group", "white", "blue", "winner"), pk=match_id, group__tournament=tournament
    )
    back = request.POST.get("back") or request.GET.get("back") or "schedule"
    back = back if back in RESULT_BACK else "schedule"
    decided = match.status == MatchStatus.DONE and not match.is_bye
    if match.status != MatchStatus.READY and not decided:
        messages.error(request, "Für diesen Kampf lässt sich gerade kein Ergebnis eintragen.")
        return redirect(RESULT_BACK[back], pk=tournament.pk)
    initial = {}
    if decided:
        side = "white" if match.winner_id == match.white_id else "blue" if match.winner_id else ""
        initial = {"winner": side, "result": match.result}
    form = ResultForm(request.POST or None, match=match, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            if decided:
                results.correct(match, form.winner_competitor(), form.cleaned_data["result"], request.user)
                messages.success(request, "Ergebnis korrigiert.")
            else:
                results.record(match, form.winner_competitor(), form.cleaned_data["result"], request.user)
                messages.success(request, "Ergebnis gespeichert.")
            return redirect(RESULT_BACK[back], pk=tournament.pk)
        except ValueError as exc:
            form.add_error(None, str(exc))
    return render(
        request,
        "tournament/result_form.html",
        {
            "tournament": tournament,
            "match": match,
            "label": systems.stage_label(match),
            "form": form,
            "decided": decided,
            "back": back,
            "back_url": reverse(RESULT_BACK[back], args=[tournament.pk]),
        },
    )


@_see_results
def tournament_results(request: HttpRequest, pk: int) -> HttpResponse:
    """Platzierungen je Gruppe; die Turnierleitung sieht dazu die Kämpfe mit Eintragen/Korrigieren."""
    tournament = get_object_or_404(Tournament, pk=pk)
    can_manage = request.user.has_role(*source.MANAGE_EVENTS)  # type: ignore[union-attr]
    groups = []
    for group in tournament.groups.all():
        matches = services.group_matches(group)
        if not any(not m.friendly for m in matches) and not results.is_single(group):
            continue
        decided = results.has_results(group)
        placed = results.placements(group) if decided else []
        finished = results.is_finished(group)
        for m in matches:
            m.outcome = results.RESULT_LABELS.get(m.result, "")  # type: ignore[attr-defined]
        groups.append(
            {
                "group": group,
                "placements": placed,
                "decided": decided,
                "playoff": results.playoff_needed(group, placed),
                "finished": finished,
                "matches": matches if can_manage else [],
                "ranking": _ranking_blocks(group) if can_manage else None,
            }
        )
    return render(
        request,
        "tournament/results.html",
        {"tournament": tournament, "groups": groups, "can_manage": can_manage, "playoff": systems.PLAYOFF_NEEDED},
    )


@_see_results
def tournament_results_export(request: HttpRequest, pk: int) -> HttpResponse:
    """Ergebnisse als Excel-Datei; enthält personenbezogene Daten und wird protokolliert."""
    tournament = get_object_or_404(Tournament, pk=pk)
    services.log(tournament, request.user, "export", "Ergebnisse exportiert")
    audit.log(
        request.user,
        audit.Area.EVENTS,
        "export",
        f"Turnierergebnisse {tournament.title} am {tournament.day:%d.%m.%Y} exportiert",
    )
    response = HttpResponse(export.workbook(tournament), content_type=export.CONTENT_TYPE)
    name = f"turnier-{tournament.day:%Y-%m-%d}-{slugify(tournament.title) or 'turnier'}.xlsx"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["Cache-Control"] = "no-store"
    return response


@manage
@require_POST
def tournament_ranking(request: HttpRequest, pk: int, group_id: int) -> HttpResponse:
    """Reihung von Hand für einen Gleichstand festlegen oder aufheben."""
    tournament = get_object_or_404(Tournament, pk=pk)
    group = get_object_or_404(Group, pk=group_id, tournament=tournament)
    target = "tournament_groups" if request.POST.get("back") == "groups" else "tournament_results"
    try:
        if request.POST.get("action") == "clear":
            results.clear_manual_ranking(group, request.user)
            messages.success(request, f"Reihung von {group.name} aufgehoben.")
        else:
            ids = [int(i) for i in request.POST.getlist("competitor") if i.isdigit()]
            places = {i: request.POST.get(f"place_{i}", "") for i in ids}
            if not all(v.isdigit() for v in places.values()) or len(set(places.values())) != len(ids):
                raise ValueError("Bitte gib jedem gleichstehenden Wettkämpfer einen eigenen Platz.")
            results.set_manual_ranking(group, sorted(ids, key=lambda i: int(places[i])), request.user)
            messages.success(request, f"Reihung von {group.name} festgelegt.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect(target, pk=tournament.pk)
