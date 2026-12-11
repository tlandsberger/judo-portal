from __future__ import annotations

from django.contrib import messages
from django.forms import modelformset_factory
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from portal.accounts.permissions import role_required

from . import classes, competitors, services, source
from .forms import AgeClassForm, CompetitorForm, SettingsForm
from .models import AgeClass, Competitor, CompetitorStatus, Tournament

manage = role_required(*source.MANAGE_EVENTS)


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
