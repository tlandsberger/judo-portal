from __future__ import annotations

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from portal.accounts.permissions import role_required

from . import services, source
from .forms import SettingsForm
from .models import Tournament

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
