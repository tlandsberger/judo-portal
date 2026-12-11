from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.forms import modelformset_factory
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from portal.accounts.permissions import role_required

from . import classes, competitors, devices, services, source
from .forms import AgeClassForm, CompetitorForm, SettingsForm, WeighForm
from .models import AgeClass, Competitor, CompetitorStatus, Device, DeviceTask, Tournament

_manage_events = role_required(*source.MANAGE_EVENTS)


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
    competitors.set_status(competitor, status, request.user)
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
    rows = [
        {"competitor": c, "error": errors.get(c.pk), "value": request.POST.get("kg", "") if c.pk in errors else ""}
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
    if "absent" in request.POST:
        competitors.set_status(competitor, CompetitorStatus.ABSENT, _actor(request))
        messages.success(request, f"{competitor}: nicht erschienen.")
        return redirect("tournament_weigh", pk=tournament.pk)
    form = WeighForm(request.POST)
    if not form.is_valid():
        return _weigh_page(request, tournament, {competitor.pk: form.errors["kg"][0]})
    competitors.weigh(competitor, form.cleaned_data["kg"], _actor(request))
    messages.success(
        request, f"{competitor}: {form.cleaned_data['kg'].normalize():f} kg eingetragen.".replace(".", ",")
    )
    return redirect("tournament_weigh", pk=tournament.pk)
