from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from portal.accounts.models import User
from portal.accounts.permissions import role_required
from portal.core import audit, ordering, usage
from portal.members import services as members
from portal.members.models import Member
from portal.tournament import services as tournament_services

from . import attachments, calendar, closures, export, guests, quicklinks, services
from .forms import (
    AdjustForm,
    AgendaFilterForm,
    AttachmentForm,
    CancelRangeForm,
    ClosureImportForm,
    ClosurePeriodForm,
    ConfirmForm,
    EventCreateForm,
    EventForm,
    EventTypeForm,
    ExportForm,
    GuestForm,
    GuestRegisterForm,
    HandOverForm,
    NoteForm,
    OccurrenceForm,
    OccurrenceTargetGroupFormSet,
    ParticipantRoleForm,
    RegisterForm,
    ScheduleForm,
    TargetGroupFormSet,
    TargetGroupTemplateForm,
    TeamForm,
)
from .models import (
    CalendarFeed,
    Closure,
    ClosurePeriod,
    Event,
    EventAttachment,
    EventType,
    Guest,
    Occurrence,
    ParticipantRole,
    Participation,
    Schedule,
    ScheduleTeam,
    TargetGroupTemplate,
)
from .services import MANAGE_EVENTS, Match, RegistrationError

AGENDA_PAGE = 30  # Termine je Seite in „Termine“
OFF_TARGET_NOTE = (
    "Die Zielgruppe ist nur eine Empfehlung. Die Übungsleiter erfahren, dass die Anmeldung außerhalb liegt."
)


def _user(request: HttpRequest) -> User:
    return request.user  # type: ignore[return-value]


def _errors(request: HttpRequest, form: Any) -> None:
    for errors in form.errors.values():
        for error in errors:
            messages.error(request, str(error))


# Termine für Mitglieder und Eltern


@login_required
def agenda(request: HttpRequest) -> HttpResponse:
    """Alle kommenden Termine, jeder einmal, mit den eigenen Mitgliedern; mit Filtern und seitenweise."""
    links = members.effective_links(request.user)
    form = AgendaFilterForm(request.GET, links=links)
    result = services.agenda(request.user, form.to_filter())
    page = Paginator(result.entries, AGENDA_PAGE).get_page(request.GET.get("seite"))
    query = request.GET.copy()
    query.pop("seite", None)
    context = {
        "agenda": result,
        "page": page,
        "form": form,
        "query": query.urlencode(),
        "calendar_hint": calendar.show_hint(request.user),
    }
    return render(request, "events/agenda.html", context)


@login_required
@require_POST
def event_follow(request: HttpRequest, pk: int, member_pk: int) -> HttpResponse:
    """Stern an einer Veranstaltung für ein eigenes Mitglied setzen oder entfernen (ADR 0033); ``pk`` ist ein Termin
    der Veranstaltung, weil Mitglieder nur Termine sehen."""
    event = get_object_or_404(Occurrence.objects.select_related("event"), pk=pk).event
    member = _own_member(request, member_pk)
    follow = request.POST.get("folgen") == "1"
    services.set_follow(member, event, follow)
    if follow:
        messages.success(
            request,
            f"{member.first_name} folgt jetzt {event.title}. Die Termine stehen unter „Für mich“ und im Kalender-Abo.",
        )
    else:
        messages.info(request, f"{member.first_name} folgt {event.title} nicht mehr.")
    target = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect("agenda")


# Kalender-Abo (ADR 0032)


@login_required
def calendar_subscribe(request: HttpRequest) -> HttpResponse:
    """Je eigenem Mitglied ein Link zum Abonnieren in der Kalender-App."""
    return render(request, "events/calendar.html", {"rows": calendar.feeds(request.user)})


@login_required
@require_POST
def calendar_renew(request: HttpRequest, pk: int) -> HttpResponse:
    feed = get_object_or_404(CalendarFeed, pk=pk, user=request.user)
    if "confirmed" not in request.POST:  # ohne JavaScript: erst den Dialog zeigen
        context = {"rows": calendar.feeds(request.user), "confirm_pk": feed.pk}
        return render(request, "events/calendar.html", context)
    calendar.regenerate(feed, request.user)
    messages.success(
        request,
        f"Neuer Link für {feed.member.first_name}. Der alte liefert keine Termine mehr; "
        "abonniere den neuen in deiner Kalender-App und lösche das alte Abo dort.",
    )
    return redirect("calendar_subscribe")


@login_required
@require_POST
def calendar_hint_dismiss(request: HttpRequest) -> HttpResponse:
    calendar.dismiss_hint(request.user)
    messages.info(request, "Das Kalender-Abo findest du jederzeit unter „Termine“ im Menü „Weitere Aktionen“.")
    return redirect("agenda")


def calendar_feed(request: HttpRequest, token: str) -> HttpResponse:
    """Die ICS-Datei für die Kalender-App, ohne Login; der Schlüssel im Link ist der Zugang."""
    if request.method not in ("GET", "HEAD"):
        return HttpResponse(status=405, headers={"Allow": "GET, HEAD"})
    feed = calendar.resolve(token)
    if feed is None:
        raise Http404
    calendar.mark_fetched(feed)
    response = HttpResponse(
        calendar.render(feed, calendar.title_for(feed)), content_type="text/calendar; charset=utf-8"
    )
    response["Content-Disposition"] = 'inline; filename="termine.ics"'
    response["Cache-Control"] = "private, max-age=900"
    response["X-Robots-Tag"] = "noindex"
    return response


@login_required
def training_swap(request: HttpRequest) -> HttpResponse:
    """Trainingstausch: alle Trainings eines Tages mit ihren Übungsleitern; Vertreten, Übertragen und Entfernen
    wie am Termin (ADR 0018), danach zurück zu diesem Tag."""
    user = _user(request)
    if not services.can_plan_staff(user):
        raise PermissionDenied
    try:
        day = date.fromisoformat(request.GET.get("tag", ""))
    except ValueError:
        day = timezone.localdate()
    member = services.own_member(user)
    trainings = []
    for occurrence in services.trainings_on(day):
        team = services.team(occurrence)
        own_team = next((p for p in team if member and p.member_id == member.pk), None)
        trainings.append({"occurrence": occurrence, "team_rows": _team_rows(user, occurrence, team, member, own_team)})
    context = {
        "day": day,
        "today": timezone.localdate(),
        "previous": day - timedelta(days=1),
        "following": day + timedelta(days=1),
        "trainings": trainings,
        "back": f"{reverse('training_swap')}?tag={day.isoformat()}",
    }
    return render(request, "events/training_swap.html", context)


def _own_member(request: HttpRequest, member_pk: int) -> Member:
    member = get_object_or_404(Member, pk=member_pk)
    if not members.can_self_edit(request.user, member):
        raise PermissionDenied
    return member


def _team_form(event: Event, data: Any = None, prefix: str | None = None) -> TeamForm:
    return TeamForm(data, prefix=prefix, candidates=services.team_candidates(event), roles=services.team_roles(event))


def _team_rows(
    user: User,
    occurrence: Occurrence,
    team: list[Participation],
    member: Member | None,
    own_team: Participation | None,
) -> list[dict[str, Any]]:
    """Übungsleiter mit ihren Aktionen (ADR 0018): Übertragen und Entfernen nur für den eigenen Eintrag und für die
    Abteilungsleitung, Vertreten für andere, die die Rolle übernehmen dürfen."""
    manage = services.can_manage_events(user)
    rows = []
    for p in team:
        is_self = p == own_team
        open_ = not occurrence.is_cancelled and not services.locked_reason(p)
        can_change = open_ and (is_self or (manage and not p.is_confirmed))
        can_take_over = (
            open_
            and member is not None
            and own_team is None
            and not p.is_confirmed
            and services.can_take_role(member, p.role, occurrence.event, timezone.localdate(occurrence.starts_at))
        )
        rows.append({"p": p, "is_self": is_self, "can_change": can_change, "can_take_over": can_take_over})
    return rows


@login_required
def occurrence_detail(request: HttpRequest, pk: int) -> HttpResponse:
    occurrence = get_object_or_404(Occurrence.objects.select_related("event", "schedule"), pk=pk)
    user = _user(request)
    window = services.window(occurrence)
    own = []
    for link in members.effective_links(user):
        participation = (
            Participation.objects.filter(occurrence=occurrence, member=link.member).select_related("role").first()
        )
        match = services.match_occurrence(occurrence, link.member)
        followed = services.is_following(link.member, occurrence.event)
        own.append((link, services.AgendaItem(occurrence, match, participation, window, followed)))
    lead = services.can_lead(user, occurrence)
    show_participants = services.can_see_participants(user, occurrence)
    team = services.team(occurrence)
    member = services.own_member(user)
    own_team = next((p for p in team if member and p.member_id == member.pk), None)
    participants = services.participants(occurrence) if show_participants else None
    context = {
        "occurrence": occurrence,
        "event": occurrence.event,
        "window": window,
        "own": own,
        "team": team,
        "own_team": own_team,
        "lead": lead,
        "can_manage": services.can_manage_events(user),
        "can_join_team": services.can_join_team(user),
        "started": occurrence.starts_at <= timezone.now(),
        "participants": participants,
        "registered": services.registered_count(occurrence),
        "target_groups": services.target_groups(occurrence),
        "quick": _quick(occurrence) if lead else None,
        "recommendation": services.is_recommendation(occurrence),
        "attachments": list(occurrence.event.attachments.all()),
    }
    if lead:  # Turnierleitung und Übungsleiter des Termins (Ergebnisse)
        context["tournament"] = tournament_services.for_occurrence(occurrence.pk)
    if lead:
        context["note_form"] = NoteForm(instance=occurrence)
        context["team_form"] = _team_form(occurrence.event)
    elif member and not own_team:
        context["self_roles"] = [
            role
            for role in services.team_roles(occurrence.event)
            if services.can_take_role(member, role, occurrence.event, timezone.localdate(occurrence.starts_at))
        ]
    context["team_rows"] = _team_rows(user, occurrence, team, member, own_team)
    return render(request, "events/occurrence_detail.html", context)


@login_required
def register(request: HttpRequest, pk: int, member_pk: int) -> HttpResponse:
    """Anmelden: mit einem Klick (POST) oder über das Formular, wenn das Gewicht Pflicht ist."""
    occurrence = get_object_or_404(Occurrence.objects.select_related("event"), pk=pk)
    member = _own_member(request, member_pk)
    event = occurrence.event
    try:
        match = services.check_register(occurrence, member, by=_user(request))
    except RegistrationError as error:
        messages.error(request, str(error))
        return redirect(_next(request, occurrence))
    form = RegisterForm(
        request.POST if request.method == "POST" and "form" in request.POST else None,
        weight_required=event.weight_required,
        initial={"weight": member.weight},
    )
    quick = request.method == "POST" and "form" not in request.POST and not event.weight_required
    if quick or form.is_valid():
        data = form.cleaned_data if not quick else {}
        try:
            participation = services.register(
                occurrence, member, _user(request), weight=data.get("weight"), note=data.get("note", "")
            )
        except RegistrationError as error:
            messages.error(request, str(error))
        else:
            if participation.status == "waitlist":
                messages.info(request, f"{member.first_name} steht auf der Warteliste.")
            else:
                messages.success(request, f"{member.first_name} ist angemeldet.")
            if participation.off_target:
                messages.info(request, OFF_TARGET_NOTE)
        return redirect(_next(request, occurrence))
    context = {"occurrence": occurrence, "member": member, "form": form, "maybe": match == Match.MAYBE}
    context["off_target"] = match == Match.NO
    context["off_target_note"] = OFF_TARGET_NOTE
    return render(request, "events/register.html", context)


@require_POST
@login_required
def unregister(request: HttpRequest, pk: int, member_pk: int) -> HttpResponse:
    occurrence = get_object_or_404(Occurrence, pk=pk)
    member = _own_member(request, member_pk)
    participation = get_object_or_404(Participation, occurrence=occurrence, member=member, role__is_team=False)
    try:
        services.unregister(participation, _user(request))
    except RegistrationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{member.first_name} ist abgemeldet.")
    return redirect(_next(request, occurrence))


def _local_next(request: HttpRequest) -> str:
    """``next`` nur, wenn es eine Adresse im Portal ist (auch ``/\\host`` und ``https://…`` fallen heraus)."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    if not target.startswith("/"):
        return ""
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return ""


def _next(request: HttpRequest, occurrence: Occurrence) -> str:
    return _local_next(request) or reverse("occurrence_detail", args=[occurrence.pk])


# Termin leiten (Abteilungsleitung, Team des Termins)


def _lead_occurrence(request: HttpRequest, pk: int) -> Occurrence:
    occurrence = get_object_or_404(Occurrence.objects.select_related("event"), pk=pk)
    if not services.can_lead(request.user, occurrence):
        raise PermissionDenied
    return occurrence


@login_required
def occurrence_edit(request: HttpRequest, pk: int) -> HttpResponse:
    occurrence = _lead_occurrence(request, pk)
    form = OccurrenceForm(
        request.POST or None, instance=occurrence, can_manage=services.can_manage_events(request.user)
    )
    if request.method == "POST" and form.is_valid():
        services.update_occurrence(form.save(commit=False), form.changed_data, _user(request))
        messages.success(request, "Termin gespeichert.")
        return redirect("occurrence_detail", pk=occurrence.pk)
    return render(request, "events/occurrence_edit.html", {"occurrence": occurrence, "form": form})


@role_required(*MANAGE_EVENTS)
def occurrence_target_groups(request: HttpRequest, pk: int) -> HttpResponse:
    """Zielgruppen eines einzelnen Termins anpassen oder wieder die der Veranstaltung übernehmen (ADR 0019)."""
    occurrence = get_object_or_404(Occurrence.objects.select_related("event"), pk=pk)
    action = request.POST.get("action") if request.method == "POST" else None
    if action == "customize":
        services.customize_target_groups(occurrence, _user(request))
        return redirect("occurrence_target_groups", pk=pk)
    if action == "reset":
        services.reset_target_groups(occurrence, _user(request))
        messages.success(request, "Der Termin hat wieder die Zielgruppen der Veranstaltung.")
        return redirect("occurrence_detail", pk=pk)
    groups = None
    if occurrence.custom_target_groups:
        groups = OccurrenceTargetGroupFormSet(
            request.POST if action == "save" else None, instance=occurrence, prefix="zg"
        )
        if action == "save" and groups.is_valid():
            services.save_occurrence_target_groups(occurrence, groups, _user(request))
            messages.success(request, "Zielgruppen für diesen Termin gespeichert.")
            return redirect("occurrence_detail", pk=pk)
    context = {
        "occurrence": occurrence,
        "event": occurrence.event,
        "groups": groups,
        "event_groups": list(occurrence.event.target_groups.all()),
        "templates": services.template_data(),
        "groups_intro": "Gilt nur für diesen Termin, statt der Zielgruppen der Veranstaltung.",
    }
    return render(request, "events/occurrence_target_groups.html", context)


@require_POST
@login_required
def occurrence_note(request: HttpRequest, pk: int) -> HttpResponse:
    occurrence = _lead_occurrence(request, pk)
    form = NoteForm(request.POST, instance=occurrence)
    if form.is_valid():
        form.save()
        messages.success(request, "Hinweis gespeichert.")
    return redirect("occurrence_detail", pk=occurrence.pk)


@require_POST
@login_required
def occurrence_cancel(request: HttpRequest, pk: int) -> HttpResponse:
    occurrence = _lead_occurrence(request, pk)
    if request.POST.get("undo"):
        if not services.can_manage_events(request.user):
            raise PermissionDenied
        services.uncancel(occurrence, _user(request))
        messages.success(request, "Der Termin findet wieder statt.")
    elif occurrence.starts_at <= timezone.now():
        try:
            services.cancel_after(occurrence, _user(request))
        except RegistrationError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "Der Termin ist nachträglich abgesagt.")
    else:
        services.cancel(occurrence, _user(request))
        messages.success(request, "Termin abgesagt. Angemeldete und Übungsleiter bekommen eine Mail.")
    return redirect("occurrence_detail", pk=occurrence.pk)


@require_POST
@login_required
def occurrence_team(request: HttpRequest, pk: int) -> HttpResponse:
    """Team eines Termins: wer den Termin leitet, trägt beliebige Mitglieder ein; sonst trägt man sich selbst ein."""
    occurrence = get_object_or_404(Occurrence.objects.select_related("event"), pk=pk)
    user = _user(request)
    if services.can_lead(user, occurrence) and "member" in request.POST:
        form = _team_form(occurrence.event, request.POST)
        if not form.is_valid():
            _errors(request, form)
            return redirect("occurrence_detail", pk=pk)
        member, role = form.cleaned_data["member"], form.cleaned_data["role"]
    else:
        member = services.own_member(user)
        role = ParticipantRole.objects.filter(pk=request.POST.get("role", 0), is_team=True).first()
        if member is None or role is None:
            raise PermissionDenied
    try:
        services.set_team(occurrence, member, role, user)
    except RegistrationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{member.display_name} ist als {role.name} eingetragen.")
        _warn_team_notices(request, member)
    return redirect("occurrence_detail", pk=pk)


def _warn_team_notices(request: HttpRequest, member: Member) -> None:
    for text in services.team_notices(member):
        messages.warning(request, text)


def _team_participation(request: HttpRequest, pk: int, participation_pk: int) -> tuple[Participation, bool]:
    """Übungsleiter-Teilnahme, die der Benutzer übertragen oder entfernen darf: die eigene oder als
    Abteilungsleitung."""
    participation = get_object_or_404(
        Participation.objects.select_related("occurrence__event", "member", "role"),
        pk=participation_pk,
        occurrence_id=pk,
        role__is_team=True,
        status__in=services.ACTIVE,
    )
    member = services.own_member(request.user)
    is_self = member is not None and participation.member_id == member.pk
    if not is_self and not services.can_manage_events(request.user):
        raise PermissionDenied
    return participation, is_self


@require_POST
@login_required
def occurrence_team_remove(request: HttpRequest, pk: int, participation_pk: int) -> HttpResponse:
    """Austragen ohne Vertretung. Wäre danach kein Trainer mehr da, fragt das Portal erst nach (ADR 0018)."""
    participation, is_self = _team_participation(request, pk, participation_pk)
    if services.leaves_without_trainer(participation) and not request.POST.get("confirmed"):
        return render(
            request,
            "events/team_remove.html",
            {
                "participation": participation,
                "occurrence": participation.occurrence,
                "is_self": is_self,
                "next": _next(request, participation.occurrence),
            },
        )
    try:
        services.withdraw(participation, _user(request))
    except RegistrationError as error:
        messages.error(request, str(error))
    else:
        name = "Du bist" if is_self else f"{participation.person.display_name} ist"
        messages.success(request, f"{name} als {participation.role.name} entfernt.")
    return redirect(_next(request, participation.occurrence))


@login_required
def occurrence_hand_over(request: HttpRequest, pk: int, participation_pk: int) -> HttpResponse:
    """Übertragen: wer abgibt, wählt die Vertretung; gilt sofort, die Vertretung bekommt eine Nachricht."""
    participation, is_self = _team_participation(request, pk, participation_pk)
    occurrence = participation.occurrence
    taken = set(
        occurrence.participations.filter(role__is_team=True, status__in=services.ACTIVE).values_list(
            "member_id", flat=True
        )
    )
    candidates = [m for m in services.team_candidates(occurrence.event) if m.pk not in taken]
    form = HandOverForm(
        request.POST or None,
        candidates=candidates,
        roles=services.team_roles(occurrence.event),
        initial={"role": participation.role_id},
    )
    if request.method == "POST" and form.is_valid():
        substitute = form.cleaned_data["member"]
        try:
            services.hand_over(participation, substitute, form.cleaned_data["role"], _user(request))
        except RegistrationError as error:
            form.add_error("member", str(error))
        else:
            messages.success(request, f"Übertragen: {substitute.display_name} übernimmt und bekommt eine Nachricht.")
            _warn_team_notices(request, substitute)
            return redirect(_next(request, occurrence))
    return render(
        request,
        "events/hand_over.html",
        {
            "participation": participation,
            "occurrence": occurrence,
            "form": form,
            "is_self": is_self,
            "started": occurrence.starts_at <= timezone.now(),
            "next": _next(request, occurrence),
        },
    )


@require_POST
@login_required
def occurrence_take_over(request: HttpRequest, pk: int, participation_pk: int) -> HttpResponse:
    """Vertreten: ein anderer Übungsleiter übernimmt den Platz; der Vertretene bekommt eine Nachricht."""
    participation = get_object_or_404(
        Participation.objects.select_related("occurrence__event", "member", "role"),
        pk=participation_pk,
        occurrence_id=pk,
        role__is_team=True,
        status__in=services.ACTIVE,
    )
    member = services.own_member(request.user)
    if member is None:
        raise PermissionDenied
    try:
        services.hand_over(participation, member, None, _user(request))
    except RegistrationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Du vertrittst {participation.person.display_name} als {participation.role.name}.")
        _warn_team_notices(request, member)
    return redirect(_next(request, participation.occurrence))


@require_POST
@login_required
def hours_confirm(request: HttpRequest, pk: int) -> HttpResponse:
    member = services.own_member(request.user)
    participation = get_object_or_404(
        Participation.objects.select_related("occurrence", "role"), occurrence_id=pk, member=member, role__is_team=True
    )
    form = ConfirmForm(request.POST)
    if not form.is_valid():
        _errors(request, form)
        return redirect("occurrence_detail", pk=pk)
    corrected = participation.is_confirmed
    try:
        services.confirm(participation, form.cleaned_data["minutes"], by=_user(request))
    except RegistrationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Die Dauer ist geändert." if corrected else "Danke, deine Stunden sind bestätigt.")
    return redirect(_next(request, participation.occurrence))


@login_required
def hours_adjust(request: HttpRequest, pk: int) -> HttpResponse:
    """„Anpassen“ der eigenen Stunden: von der Startseite, aus der Abrechnung oder der Benachrichtigung (ADR 0014)."""
    member = services.own_member(request.user)
    participation = get_object_or_404(
        Participation.objects.select_related("occurrence__event", "role"),
        occurrence_id=pk,
        member=member,
        role__is_team=True,
        role__is_billable=True,
        status__in=services.ACTIVE,
    )
    occurrence = participation.occurrence
    back = _next(request, occurrence)
    blocked = services.locked_reason(participation) or (
        "Der Termin ist abgesagt."
        if occurrence.is_cancelled
        else "Anpassen kannst du erst, wenn der Termin begonnen hat."
        if occurrence.starts_at > timezone.now()
        else None
    )
    if blocked:
        messages.error(request, blocked)
        return redirect(back)
    if member is None:  # schon von get_object_or_404 ausgeschlossen, für mypy
        raise Http404
    day = timezone.localdate(occurrence.starts_at)
    taken = set(
        occurrence.participations.filter(role__is_team=True, status__in=services.ACTIVE)
        .exclude(pk=participation.pk)
        .values_list("member_id", flat=True)
    )
    candidates = [m for m in services.team_candidates(occurrence.event) if m.pk not in taken]
    if member.pk not in {m.pk for m in candidates}:
        candidates.append(member)
    roles = [
        role
        for role in services.team_roles(occurrence.event)
        if role.is_billable
        and (role.pk == participation.role_id or services.can_take_role(member, role, occurrence.event, day))
    ]
    form = AdjustForm(
        request.POST or None,
        candidates=candidates,
        roles=roles,
        planned=occurrence.minutes,
        initial={
            "member": member.pk,
            "role": participation.role_id,
            "minutes": participation.minutes or occurrence.minutes,
        },
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        was_confirmed = participation.is_confirmed
        try:
            services.adjust_hours(
                participation, minutes=data["minutes"], role=data["role"], member=data["member"], by=_user(request)
            )
        except RegistrationError as error:
            form.add_error(None, str(error))
        else:
            if data["member"].pk != member.pk:
                text = f"{data['member'].display_name} übernimmt und bestätigt die Stunden selbst."
            else:
                text = "Deine Stunden sind angepasst." if was_confirmed else "Danke, deine Stunden sind bestätigt."
            messages.success(request, text)
            return redirect(back)
    return render(
        request,
        "events/hours_adjust.html",
        {"participation": participation, "occurrence": occurrence, "form": form, "next": back},
    )


@require_POST
@login_required
def hours_unconfirm(request: HttpRequest, pk: int) -> HttpResponse:
    member = services.own_member(request.user)
    participation = get_object_or_404(
        Participation.objects.select_related("occurrence__event", "role"),
        occurrence_id=pk,
        member=member,
        role__is_team=True,
    )
    try:
        services.unconfirm(participation, by=_user(request))
    except RegistrationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Die Bestätigung ist zurückgenommen.")
    return redirect(_next(request, participation.occurrence))


@login_required
def participant_add(request: HttpRequest, pk: int) -> HttpResponse:
    """Ausnahme: ein Mitglied anmelden, das nicht zur Zielgruppe passt oder nach dem Anmeldeschluss kommt."""
    occurrence = _lead_occurrence(request, pk)
    if not services.can_see_participants(request.user, occurrence):
        raise PermissionDenied
    if request.method == "POST":
        member = get_object_or_404(Member, pk=request.POST.get("member"))
        try:
            services.register(occurrence, member, _user(request), exception=True)
        except RegistrationError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{member.display_name} ist angemeldet (Ausnahme).")
        return redirect("occurrence_detail", pk=pk)
    query = request.GET.get("q", "").strip()
    results: list[Member] = []
    if len(query) >= 2:
        found = Member.objects.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query))
        results = [member for member in found[:30] if member.is_active]
    return render(
        request, "events/participant_add.html", {"occurrence": occurrence, "query": query, "results": results}
    )


@require_POST
@login_required
def participant_remove(request: HttpRequest, pk: int, participation_pk: int) -> HttpResponse:
    occurrence = _lead_occurrence(request, pk)
    participation = get_object_or_404(Participation, pk=participation_pk, occurrence=occurrence, role__is_team=False)
    services.unregister(participation, _user(request), force=True)
    messages.success(request, f"{participation.person.display_name} ist abgemeldet.")
    return redirect("occurrence_detail", pk=pk)


# Veranstaltungen verwalten


def _plan_staff(request: HttpRequest) -> None:
    if not services.can_plan_staff(request.user):
        raise PermissionDenied


@login_required
def event_list(request: HttpRequest) -> HttpResponse:
    _plan_staff(request)
    services.ensure_generated()
    now = timezone.now()
    rows = []
    for event in Event.objects.select_related("event_type").prefetch_related("target_groups__interests", "schedules"):
        upcoming = event.occurrences.filter(ends_at__gte=now, cancelled_at__isnull=True).first()
        rows.append((event, upcoming))
    return render(
        request,
        "events/event_list.html",
        {"rows": rows, "can_manage": services.can_manage_events(request.user)},
    )


@login_required
def event_detail(request: HttpRequest, pk: int) -> HttpResponse:
    _plan_staff(request)
    event = get_object_or_404(
        Event.objects.select_related("event_type").prefetch_related("target_groups__interests"), pk=pk
    )
    services.ensure_generated()
    occurrences = event.occurrences.filter(ends_at__gte=timezone.now()).prefetch_related(
        "participations__role", "participations__member"
    )[:20]
    schedules = list(event.schedules.prefetch_related("team__member", "team__role", "closures"))
    for schedule in schedules:
        schedule.team_form = _team_form(event, prefix=f"s{schedule.pk}")  # type: ignore[attr-defined]
    can_manage = services.can_manage_events(request.user)
    context = {
        "event": event,
        "matching": services.matching_members(event) if can_manage else None,
        "maybe": Match.MAYBE,
        "schedules": schedules,
        "occurrences": occurrences,
        "can_manage": can_manage,
        "can_add_occurrence": services.can_add_occurrence(request.user, event),
        "cancel_form": CancelRangeForm(),
        "quick": _quick(event) if can_manage else None,
        "attachments": list(event.attachments.all()),
        "attachment_form": AttachmentForm(event=event) if can_manage else None,
        "guest_link": request.build_absolute_uri(reverse("guest_register", args=[guests.enable_link(event)]))
        if event.guests_welcome
        else None,
    }
    return render(request, "events/event_detail.html", context)


@role_required(*MANAGE_EVENTS)
def event_edit(request: HttpRequest, pk: int) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    form = EventForm(request.POST or None, instance=event)
    groups = TargetGroupFormSet(request.POST or None, instance=event, prefix="zg")
    if request.method == "POST" and form.is_valid() and groups.is_valid():
        with transaction.atomic():
            event = form.save()
            templates = services.save_target_groups(groups)
            if "team_counts" in form.changed_data:
                services.promote_upcoming(event)
        messages.success(request, f"„{event.title}“ gespeichert.{_templates_saved(templates)}")
        return redirect("event_detail", pk=event.pk)
    return render(
        request,
        "events/event_edit.html",
        {"form": form, "event": event, "groups": groups, "templates": services.template_data()},
    )


def _templates_saved(templates: list[TargetGroupTemplate]) -> str:
    if not templates:
        return ""
    names = ", ".join(f"„{template.name}“" for template in templates)
    return f" Neue Vorlage{'n' if len(templates) > 1 else ''}: {names}."


@role_required(*MANAGE_EVENTS)
def event_create(request: HttpRequest) -> HttpResponse:
    """Veranstaltung mit Terminen anlegen: einmalig, wiederkehrend oder später."""
    form = EventCreateForm(request.POST or None, candidates=services.team_candidates(), roles=services.team_roles())
    groups = TargetGroupFormSet(request.POST or None, instance=Event(), prefix="zg")
    if request.method == "POST" and form.is_valid() and groups.is_valid():
        data = form.cleaned_data
        team = (data["team_member"], data["team_role"]) if data.get("team_member") else None
        try:
            with transaction.atomic():
                event = form.save()
                groups.instance = event
                templates = services.save_target_groups(groups)
                occurrences = services.create_event(
                    event,
                    dates=data["dates"],
                    once={name: data[name] for name in form.ONCE_FIELDS},
                    weekly={name: data[name] for name in form.WEEKLY_FIELDS},
                    team=team,
                )
        except RegistrationError as error:
            form.add_error("team_role", str(error))
        else:
            count = len(occurrences)
            dates = f" mit {count} Termin{'en' if count != 1 else ''}" if count else ""
            messages.success(request, f"„{event.title}“ angelegt{dates}.{_templates_saved(templates)}")
            return redirect("event_detail", pk=event.pk)
    return render(
        request, "events/event_create.html", {"form": form, "groups": groups, "templates": services.template_data()}
    )


@require_POST
@role_required(*MANAGE_EVENTS)
def event_delete(request: HttpRequest, pk: int) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    if Participation.objects.filter(occurrence__event=event, confirmed_at__isnull=False).exists():
        messages.error(request, "Die Veranstaltung hat bestätigte Stunden und bleibt für die Abrechnung erhalten.")
        return redirect("event_detail", pk=pk)
    event.delete()
    messages.success(request, f"„{event.title}“ gelöscht.")
    return redirect("event_list")


@role_required(*MANAGE_EVENTS)
def schedule_edit(request: HttpRequest, pk: int, schedule_pk: int | None = None) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    schedule = get_object_or_404(Schedule, pk=schedule_pk, event=event) if schedule_pk else None
    form = ScheduleForm(request.POST or None, instance=schedule)
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        saved.event = event
        saved.save()
        form.save_m2m()
        if schedule:
            kept = services.regenerate(saved, sync_closures=False)  # abgeglichen wird unten, mit Meldung
            if kept:
                dates = ", ".join(f"{timezone.localtime(o.starts_at):%d.%m.}" for o in kept)
                messages.warning(
                    request, f"Diese Termine haben Anmeldungen oder Abweichungen und bleiben, wie sie sind: {dates}."
                )
        else:
            services.generate(saved, sync_closures=False)
        batch = closures.sync([saved], by=_user(request))
        messages.success(request, f"Zeitplan „{saved}“ gespeichert.{_closure_summary(batch)}")
        return redirect("event_detail", pk=event.pk)
    return render(request, "events/schedule_edit.html", {"form": form, "event": event, "schedule": schedule})


@require_POST
@role_required(*MANAGE_EVENTS)
def schedule_delete(request: HttpRequest, pk: int, schedule_pk: int) -> HttpResponse:
    schedule = get_object_or_404(Schedule, pk=schedule_pk, event_id=pk)
    kept = services.delete_schedule(schedule)
    messages.success(
        request,
        "Zeitplan gelöscht." + (f" {kept} Termine mit Anmeldungen bleiben als Einzeltermine." if kept else ""),
    )
    return redirect("event_detail", pk=pk)


@login_required
def occurrence_create(request: HttpRequest, pk: int) -> HttpResponse:
    """Neuer Termin: Abteilungsleitung und fest eingeteilte Übungsleiter der Veranstaltung."""
    event = get_object_or_404(Event, pk=pk)
    if not services.can_add_occurrence(request.user, event):
        raise PermissionDenied
    can_manage = services.can_manage_events(request.user)
    # „Übungsleiter zählen zur Höchstzahl“ setzen auch Übungsleiter, die den Termin anlegen.
    form = OccurrenceForm(request.POST or None, event=event, can_manage=True)
    if request.method == "POST" and form.is_valid():
        occurrence = form.save(commit=False)
        occurrence.event = event
        services.add_occurrence(occurrence, _user(request))
        messages.success(
            request,
            "Termin angelegt. Trag hier die Übungsleiter ein."
            if can_manage
            else "Termin angelegt. Bist du dabei, trag dich hier als Übungsleiter ein.",
        )
        return redirect("occurrence_detail", pk=occurrence.pk)
    return render(request, "events/occurrence_edit.html", {"form": form, "event": event, "occurrence": None})


@require_POST
@role_required(*MANAGE_EVENTS)
def event_cancel_range(request: HttpRequest, pk: int) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    form = CancelRangeForm(request.POST)
    if not form.is_valid():
        _errors(request, form)
    else:
        count = services.cancel_range(event, form.cleaned_data["first"], form.cleaned_data["last"], _user(request))
        messages.success(request, f"{count} Termin{'e' if count != 1 else ''} abgesagt.")
    return redirect("event_detail", pk=pk)


@require_POST
@login_required
def schedule_team(request: HttpRequest, pk: int, schedule_pk: int) -> HttpResponse:
    _plan_staff(request)
    schedule = get_object_or_404(Schedule.objects.select_related("event"), pk=schedule_pk, event_id=pk)
    form = _team_form(schedule.event, request.POST, prefix=f"s{schedule.pk}")
    if not form.is_valid():
        _errors(request, form)
    else:
        try:
            since = services.set_schedule_team(schedule, form.cleaned_data["member"], form.cleaned_data["role"])
        except RegistrationError as error:
            messages.error(request, str(error))
        else:
            if since:
                text = f"kommende Termine ab {since:%d.%m.%Y} übernehmen sie; davor ist die Rolle noch nicht möglich "
                text += "(z. B. Stundensatz erst ab diesem Tag)."
            else:
                text = "kommende Termine übernehmen sie."
            messages.success(request, f"Feste Übungsleiter für „{schedule}“ gespeichert; {text}")
            _warn_team_notices(request, form.cleaned_data["member"])
    return redirect("event_detail", pk=pk)


@require_POST
@login_required
def schedule_team_remove(request: HttpRequest, pk: int, schedule_pk: int, entry_pk: int) -> HttpResponse:
    _plan_staff(request)
    entry = get_object_or_404(
        ScheduleTeam.objects.select_related("member", "schedule"),
        pk=entry_pk,
        schedule_id=schedule_pk,
        schedule__event_id=pk,
    )
    services.remove_schedule_team(entry)
    messages.success(request, f"{entry.member.display_name} ist nicht mehr fest eingeteilt.")
    return redirect("event_detail", pk=pk)


# Schnellzugang per Code, Quick-Link und QR-Code (ADR 0020)


@login_required
def quick_link(request: HttpRequest, code: str = "") -> HttpResponse:
    """Code aus dem Feld auf „Termine“ (``?code=``) oder aus dem Quick-Link bzw. QR-Code öffnen."""
    link = quicklinks.resolve(code or request.GET.get("code", ""))
    if link is None:
        messages.error(request, "Code nicht gefunden.")
        return redirect("agenda")
    return redirect(quicklinks.target_url(link))


def _qr_response(code: str, kind: str, filename: str, download: bool) -> HttpResponse:
    if kind not in ("svg", "png"):
        raise Http404
    content_type = "image/svg+xml" if kind == "svg" else "image/png"
    response = HttpResponse(quicklinks.qr(code, kind), content_type=content_type)
    if download:
        response["Content-Disposition"] = f'attachment; filename="{filename}.{kind}"'
    return response


@login_required
def occurrence_qr(request: HttpRequest, pk: int, kind: str) -> HttpResponse:
    occurrence = _lead_occurrence(request, pk)
    code = quicklinks.code_for(occurrence)
    return _qr_response(code, kind, f"qr-termin-{code}", "download" in request.GET)


@role_required(*MANAGE_EVENTS)
def event_qr(request: HttpRequest, pk: int, kind: str) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    code = quicklinks.code_for(event)
    return _qr_response(code, kind, f"qr-veranstaltung-{code}", "download" in request.GET)


def _quick(target: Event | Occurrence) -> dict[str, str]:
    code = quicklinks.code_for(target)
    return {"code": code, "url": quicklinks.url(code)}


# Gäste (ADR 0013)

GUEST_LIMIT = 10  # Anmeldungen je IP-Adresse und Stunde über den öffentlichen Link


def _too_many(request: HttpRequest) -> bool:
    key = f"guest-register:{request.META.get('REMOTE_ADDR', '')}"
    count = cache.get(key, 0)
    if count >= GUEST_LIMIT:
        return True
    cache.set(key, count + 1, 3600)
    return False


def guest_register(request: HttpRequest, token: str) -> HttpResponse:
    """Öffentliche Anmeldung für Gäste über den Link der Veranstaltung, ohne Zugang. Wer im Portal angemeldet ist,
    meldet sich über „Termine“ an, mit seinen Mitgliedern statt als externer Teilnehmer."""
    event = guests.event_for_link(token)
    if event is None:
        return render(request, "events/guest_link_invalid.html", status=404)
    if request.user.is_authenticated:
        messages.info(request, f"Du bist im Portal angemeldet. Hier meldest du dich für {event.title} an.")
        return redirect(quicklinks.event_agenda_url(event.pk))
    occurrences = guests.open_occurrences(event)
    form = GuestRegisterForm(request.POST or None, event=event, occurrences=occurrences)
    if request.method == "POST" and form.is_valid():
        if _too_many(request):
            form.add_error(None, "Zu viele Anmeldungen von hier. Bitte versuch es später noch einmal.")
        else:
            data = {name: form.cleaned_data[name] for name in GuestForm.Meta.fields}
            try:
                guest = guests.register(event, data, form.cleaned_data["occurrences"])
            except RegistrationError as error:
                form.add_error(None, str(error))
            else:
                return render(request, "events/guest_register_done.html", {"event": event, "guest": guest})
    context = {
        "event": event,
        "form": form,
        "occurrences": occurrences,
        "attachments": attachments.external(event),
        "token": token,
    }
    return render(request, "events/guest_register.html", context)


def guest_page(request: HttpRequest, token: str) -> HttpResponse:
    """Persönliche Seite eines Gastes: Termine, Daten, bestätigen, ab- und anmelden."""
    guest = Guest.objects.select_related("event").filter(token=token).first()
    if guest is None:
        return render(request, "events/guest_link_invalid.html", status=404)
    event = guest.event
    form = GuestForm(instance=guest, event=event)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "confirm":
                guests.confirm(guest)
                messages.success(request, "Danke! Deine Anmeldung ist bestätigt.")
            elif action == "cancel":
                participation = get_object_or_404(guest.participations, pk=request.POST.get("participation"))
                guests.unregister(participation)
                messages.success(request, "Du bist von diesem Termin abgemeldet.")
            elif action == "add":
                occurrence = get_object_or_404(event.occurrences, pk=request.POST.get("occurrence"))
                guests.add(guest, occurrence)
                messages.success(request, "Du bist für den Termin angemeldet.")
            elif action == "save":
                form = GuestForm(request.POST, instance=Guest.objects.get(pk=guest.pk), event=event)
                if form.is_valid():
                    guests.update(guest, {name: form.cleaned_data[name] for name in GuestForm.Meta.fields})
                    messages.success(request, "Deine Daten sind gespeichert.")
                else:
                    return _guest_page(request, guest, form)
        except RegistrationError as error:
            messages.error(request, str(error))
        return redirect("guest_page", token=token)
    return _guest_page(request, guest, form)


def _guest_page(request: HttpRequest, guest: Guest, form: GuestForm) -> HttpResponse:
    participations = list(guest.participations.select_related("occurrence__event").order_by("occurrence__starts_at"))
    taken = {p.occurrence_id for p in participations if p.status != "cancelled"}
    rows = [(p, services.window(p.occurrence)) for p in participations]
    more = [o for o in guests.open_occurrences(guest.event) if o.pk not in taken] if guest.confirmed_at else []
    return render(
        request,
        "events/guest_page.html",
        {
            "guest": guest,
            "event": guest.event,
            "rows": rows,
            "more": more,
            "form": form,
            "attachments": attachments.external(guest.event),
            "token": guest.token,
        },
    )


@login_required
def guest_add(request: HttpRequest, pk: int) -> HttpResponse:
    """Das Team trägt einen Gast für einen Termin ein; der Gast bekommt eine Mail mit seinem Link."""
    occurrence = _lead_occurrence(request, pk)
    if not occurrence.event.guests_welcome:
        raise PermissionDenied
    form = GuestForm(request.POST or None, event=occurrence.event)
    if request.method == "POST" and form.is_valid():
        data = {name: form.cleaned_data[name] for name in GuestForm.Meta.fields}
        try:
            guest = guests.register(occurrence.event, data, [occurrence], by=_user(request))
        except RegistrationError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{guest.display_name} ist als Gast eingetragen und bekommt eine Mail.")
            return redirect("occurrence_detail", pk=pk)
    return render(request, "events/guest_add.html", {"occurrence": occurrence, "form": form})


@require_POST
@role_required(*MANAGE_EVENTS)
def event_guest_link(request: HttpRequest, pk: int) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    guests.renew_link(event)
    messages.success(request, "Neuer Anmeldelink erzeugt. Der alte gilt nicht mehr.")
    return redirect("event_detail", pk=pk)


# Veranstaltungsarten und Rollen


@role_required(*MANAGE_EVENTS)
def event_type_list(request: HttpRequest) -> HttpResponse:
    types: list[Any] = list(
        EventType.objects.annotate(
            count=Count("events", distinct=True), role_count=Count("roles", distinct=True)
        ).order_by("order", "name")
    )
    for event_type in types:
        parts = []
        if event_type.count:
            parts.append(usage.count_label(event_type.count, "Veranstaltung", "Veranstaltungen"))
        if event_type.role_count:
            parts.append(usage.count_label(event_type.role_count, "Rolle", "Rollen"))
        event_type.blocked_text = usage.blocked_text(parts, "sie") if parts else ""
    return render(request, "events/event_type_list.html", {"types": types, "confirm_delete": usage.confirm_pk(request)})


@require_POST
@role_required(*MANAGE_EVENTS)
def event_type_reorder(request: HttpRequest) -> HttpResponse:
    return ordering.handle(request, EventType, "order", "event_type_list")


@role_required(*MANAGE_EVENTS)
def event_type_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    event_type = get_object_or_404(EventType, pk=pk) if pk else None
    form = EventTypeForm(request.POST or None, instance=event_type)
    if request.method == "POST" and form.is_valid():
        event_type = form.save()
        messages.success(request, f"Veranstaltungsart „{event_type.name}“ gespeichert.")
        return redirect("event_type_list")
    return render(request, "events/event_type_edit.html", {"form": form, "event_type": event_type})


@require_POST
@role_required(*MANAGE_EVENTS)
def event_type_delete(request: HttpRequest, pk: int) -> HttpResponse:
    event_type = get_object_or_404(EventType, pk=pk)
    if ask := usage.ask_first(request, "event_type_list", event_type.pk):
        return ask
    parts = []
    if count := event_type.events.count():
        parts.append(usage.count_label(count, "Veranstaltung", "Veranstaltungen"))
    if count := event_type.roles.count():
        parts.append(usage.count_label(count, "Rolle", "Rollen"))
    if parts:
        messages.error(request, usage.blocked_message(event_type.name, parts, "sie"))
        return redirect("event_type_list") if usage.came_from_list(request) else redirect("event_type_edit", pk=pk)
    event_type.delete()
    messages.success(request, f"Veranstaltungsart „{event_type.name}“ gelöscht.")
    return redirect("event_type_list")


@role_required(*MANAGE_EVENTS)
def role_list(request: HttpRequest) -> HttpResponse:
    roles = list(ParticipantRole.objects.prefetch_related("event_types"))
    in_use = services.role_usage()
    for role in roles:
        parts = in_use.get(role.pk, [])
        role.blocked_text = usage.blocked_text(parts, "sie") if parts else ""  # type: ignore[attr-defined]
    restricted = {value for role in roles if role.is_team for value in role.user_roles}
    return render(
        request,
        "events/role_list.html",
        {
            "roles": roles,
            "without_member": services.users_without_member(restricted),
            "confirm_delete": usage.confirm_pk(request),
        },
    )


@require_POST
@role_required(*MANAGE_EVENTS)
def role_reorder(request: HttpRequest) -> HttpResponse:
    return ordering.handle(request, ParticipantRole, "order", "role_list")


@role_required(*MANAGE_EVENTS)
def role_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    role = get_object_or_404(ParticipantRole, pk=pk) if pk else None
    form = ParticipantRoleForm(request.POST or None, instance=role)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if form.cleaned_data["is_default"]:
                others = ParticipantRole.objects.filter(is_default=True)
                (others.exclude(pk=role.pk) if role else others).update(is_default=False)
            role = form.save()
        messages.success(request, f"Rolle „{role.name}“ gespeichert.")
        return redirect("role_list")
    return render(request, "events/role_edit.html", {"form": form, "role": role})


@require_POST
@role_required(*MANAGE_EVENTS)
def role_delete(request: HttpRequest, pk: int) -> HttpResponse:
    role = get_object_or_404(ParticipantRole, pk=pk)
    if ask := usage.ask_first(request, "role_list", role.pk):
        return ask
    if parts := services.role_usage().get(role.pk):
        messages.error(request, usage.blocked_message(role.name, parts, "sie"))
        return redirect("role_list") if usage.came_from_list(request) else redirect("role_edit", pk=pk)
    role.delete()
    messages.success(request, f"Rolle „{role.name}“ gelöscht.")
    return redirect("role_list")


# Zielgruppen-Vorlagen


@role_required(*MANAGE_EVENTS)
def target_group_list(request: HttpRequest) -> HttpResponse:
    groups = [
        (group, len(services.matching_members(group)))
        for group in TargetGroupTemplate.objects.prefetch_related("interests")
    ]
    return render(request, "events/target_group_list.html", {"groups": groups})


@role_required(*MANAGE_EVENTS)
def target_group_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    group = get_object_or_404(TargetGroupTemplate, pk=pk) if pk else None
    form = TargetGroupTemplateForm(request.POST or None, instance=group)
    if request.method == "POST" and form.is_valid():
        group = form.save()
        count = len(services.matching_members(group))
        messages.success(request, f"Vorlage „{group.name}“ gespeichert. Aktuell passen {count} Mitglieder.")
        return redirect("target_group_members", pk=group.pk)
    return render(request, "events/target_group_edit.html", {"form": form, "group": group})


@role_required(*MANAGE_EVENTS)
def target_group_members(request: HttpRequest, pk: int) -> HttpResponse:
    group = get_object_or_404(TargetGroupTemplate, pk=pk)
    return render(
        request,
        "events/target_group_members.html",
        {"group": group, "rows": services.matching_members(group), "maybe": Match.MAYBE},
    )


@require_POST
@role_required(*MANAGE_EVENTS)
def target_group_delete(request: HttpRequest, pk: int) -> HttpResponse:
    group = get_object_or_404(TargetGroupTemplate, pk=pk)
    group.delete()
    messages.success(request, f"Vorlage „{group.name}“ gelöscht. Veranstaltungen behalten ihre Zielgruppen.")
    return redirect("target_group_list")


# Anhänge (ADR 0021)


@require_POST
@role_required(*MANAGE_EVENTS)
def attachment_add(request: HttpRequest, pk: int) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    form = AttachmentForm(request.POST, request.FILES, event=event)
    if form.is_valid():
        try:
            attachment = attachments.add(
                event,
                form.cleaned_data["file"],
                title=form.cleaned_data["title"],
                public=form.cleaned_data.get("public", False),
                by=request.user,
            )
        except attachments.AttachmentError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"„{attachment.title}“ hochgeladen.")
    else:
        _errors(request, form)
    return redirect(reverse("event_detail", args=[event.pk]) + "#h-anhaenge")


def _attachment(pk: int, attachment_pk: int) -> EventAttachment:
    return get_object_or_404(EventAttachment.objects.select_related("event"), pk=attachment_pk, event_id=pk)


@require_POST
@role_required(*MANAGE_EVENTS)
def attachment_public(request: HttpRequest, pk: int, attachment_pk: int) -> HttpResponse:
    attachment = _attachment(pk, attachment_pk)
    attachments.set_public(attachment, request.POST.get("public") == "1", by=request.user)
    return redirect(reverse("event_detail", args=[pk]) + "#h-anhaenge")


@require_POST
@role_required(*MANAGE_EVENTS)
def attachment_delete(request: HttpRequest, pk: int, attachment_pk: int) -> HttpResponse:
    attachment = _attachment(pk, attachment_pk)
    attachments.delete(attachment, by=request.user)
    messages.success(request, f"„{attachment.title}“ gelöscht.")
    return redirect(reverse("event_detail", args=[pk]) + "#h-anhaenge")


@login_required
def attachment_download(request: HttpRequest, pk: int, attachment_pk: int) -> HttpResponseBase:
    return attachments.response(_attachment(pk, attachment_pk))


def guest_attachment(request: HttpRequest, token: str, attachment_pk: int) -> HttpResponseBase:
    """Freigegebene Anhänge für externe Teilnehmer, über den Anmeldelink oder die persönliche Seite des Gastes."""
    event = guests.event_for_link(token)
    if event is None:
        guest = Guest.objects.select_related("event").filter(token=token).first()
        event = guest.event if guest else None
    if event is None:
        raise Http404
    attachment = next((a for a in attachments.external(event) if a.pk == attachment_pk), None)
    if attachment is None:
        raise Http404
    return attachments.response(attachment)


# Excel-Export (ADR 0021)


def _xlsx(content: bytes, filename: str) -> HttpResponse:
    response = HttpResponse(content, content_type=export.CONTENT_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    return response


def _slug(text: str) -> str:
    return slugify(text) or "veranstaltung"


@login_required
def occurrence_export(request: HttpRequest, pk: int) -> HttpResponse:
    occurrence = get_object_or_404(Occurrence.objects.select_related("event"), pk=pk)
    if not services.can_see_participants(request.user, occurrence):
        raise PermissionDenied
    when = timezone.localtime(occurrence.starts_at)
    audit.log(
        request.user,
        audit.Area.EVENTS,
        "export",
        f"Teilnehmerliste {occurrence.event.title} am {when:%d.%m.%Y} exportiert",
    )
    return _xlsx(
        export.occurrence_workbook(occurrence), f"teilnehmer-{_slug(occurrence.event.title)}-{when:%Y-%m-%d}.xlsx"
    )


@role_required(*MANAGE_EVENTS)
def event_export(request: HttpRequest, pk: int) -> HttpResponse:
    event = get_object_or_404(Event, pk=pk)
    today = timezone.localdate()
    form = ExportForm(request.GET or None, initial={"start": today.replace(month=1, day=1), "end": today})
    if request.GET and form.is_valid():
        start, end = form.cleaned_data["start"], form.cleaned_data["end"]
        period = f"{start:%d.%m.%Y}" if start else "Anfang"
        period += f" bis {end:%d.%m.%Y}" if end else " bis Ende"
        audit.log(request.user, audit.Area.EVENTS, "export", f"Teilnahmen {event.title} ({period}) exportiert")
        return _xlsx(export.event_workbook(event, start, end), f"teilnahmen-{_slug(event.title)}.xlsx")
    return render(request, "events/event_export.html", {"event": event, "form": form})


# Ferien und Feiertage (ADR 0026)

CLOSURE_SESSION = "closure_import"


def _closure_summary(batch: closures.Batch) -> str:
    parts = []
    if batch.cancelled:
        count = len(batch.cancelled)
        parts.append(f"{count} Termin{'e fallen' if count != 1 else ' fällt'} wegen Ferien und Feiertagen aus")
    if batch.restored:
        count = len(batch.restored)
        parts.append(f"{count} Termin{'e finden' if count != 1 else ' findet'} wieder statt")
    return (" " + ", ".join(parts) + ".") if parts else ""


@role_required(*MANAGE_EVENTS)
def closure_list(request: HttpRequest) -> HttpResponse:
    since = date(timezone.localdate().year, 1, 1)
    items = [
        {
            "closure": closure,
            "periods": [p for p in closure.periods.all() if p.last >= since],
            "older": sum(1 for p in closure.periods.all() if p.last < since),
            "schedules": list(Schedule.objects.filter(closures=closure).select_related("event")),
        }
        for closure in Closure.objects.prefetch_related("periods")
    ]
    form = ClosurePeriodForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        batch = closures.add_period(data["closure"], data["name"], data["first"], data["last"], _user(request))
        messages.success(request, f"Zeitraum „{data['name']}“ gespeichert.{_closure_summary(batch)}")
        return redirect("closure_list")
    return render(
        request,
        "events/closure_list.html",
        {"items": items, "form": form, "names": [str(item["closure"]) for item in items]},
    )


@role_required(*MANAGE_EVENTS)
def closure_import(request: HttpRequest) -> HttpResponse:
    """Hochladen, Vorschau, Übernehmen. Die gelesenen Einträge liegen bis zum Übernehmen in der Sitzung."""
    if request.method == "POST" and request.POST.get("action") == "confirm":
        rows = [closures.Row.from_dict(row) for row in request.session.pop(CLOSURE_SESSION, [])]
        if not rows:
            messages.error(request, "Die Vorschau ist abgelaufen. Lade die Datei bitte noch einmal hoch.")
            return redirect("closure_import")
        changed, batch = closures.import_rows(rows, _user(request))
        messages.success(
            request, f"{changed} Zeitr{'äume' if changed != 1 else 'aum'} übernommen.{_closure_summary(batch)}"
        )
        return redirect("closure_list")
    form = ClosureImportForm(request.POST or None, request.FILES or None)
    preview = None
    if request.method == "POST" and form.is_valid():
        try:
            rows = closures.parse(form.cleaned_data["file"].read())
        except closures.ImportError_ as error:
            form.add_error("file", str(error))
        else:
            request.session[CLOSURE_SESSION] = [row.as_dict() for row in rows]
            preview = closures.preview(rows)
    return render(request, "events/closure_import.html", {"form": form, "preview": preview})


@require_POST
@role_required(*MANAGE_EVENTS)
def closure_period_delete(request: HttpRequest, pk: int) -> HttpResponse:
    period = get_object_or_404(ClosurePeriod.objects.select_related("closure"), pk=pk)
    batch = closures.delete_periods([period], _user(request))
    messages.success(request, f"Zeitraum „{period.name}“ gelöscht.{_closure_summary(batch)}")
    return redirect("closure_list")


@require_POST
@role_required(*MANAGE_EVENTS)
def closure_delete(request: HttpRequest, pk: int) -> HttpResponse:
    closure = get_object_or_404(Closure, pk=pk)
    name = closure.name
    batch = closures.delete_closure(closure, _user(request))
    messages.success(request, f"„{name}“ gelöscht.{_closure_summary(batch)}")
    return redirect("closure_list")
