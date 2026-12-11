from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from portal.accounts import services as accounts
from portal.accounts.permissions import MANAGE_USERS, role_required
from portal.core import audit, ordering, usage
from portal.tournament import services as tournaments

from . import child_access, csv_import, services
from .forms import AccessForm, ChildAccessForm, ImportForm, InterestForm, MemberForm, SelfServiceForm
from .models import Interest, Member, MemberLink
from .services import MANAGE_MEMBERS

IMPORT_SESSION_KEY = "members_import_csv"


# Mitgliederliste und Detailseite (Abteilungsleitung)


@role_required(*MANAGE_MEMBERS)
def member_list(request: HttpRequest) -> HttpResponse:
    members = Member.objects.all()
    query = request.GET.get("q", "").strip()
    show_former = request.GET.get("ehemalige") == "1"
    if query:
        members = members.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(member_number__icontains=query)
        )
    member_rows = [member for member in members if show_former or member.is_active]
    return render(
        request,
        "members/member_list.html",
        {
            "members": member_rows,
            "query": query,
            "show_former": show_former,
        },
    )


@role_required(*MANAGE_MEMBERS)
def member_detail(request: HttpRequest, pk: int) -> HttpResponse:
    member = get_object_or_404(Member, pk=pk)
    kinds = services.link_kinds_for(member)
    context = {
        "member": member,
        "links": member.links.select_related("user"),
        "pending": member.pending_links.filter(invitation__accepted_at__isnull=True).select_related("invitation"),
        "access_form": AccessForm(kinds=kinds, member=member) if kinds else None,
        "changes": audit.entries(member_id=member.pk)[:10],
        "can_manage_users": request.user.has_role(*MANAGE_USERS),  # type: ignore[union-attr]
        "tournament_places": tournaments.placements_for_member(member.pk),
    }
    return render(request, "members/member_detail.html", context)


@role_required(*MANAGE_MEMBERS)
def member_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    member = get_object_or_404(Member, pk=pk) if pk else None
    form = MemberForm(request.POST or None, instance=member)
    before = services.member_snapshot(member)
    if request.method == "POST" and form.is_valid():
        member = form.save()
        services.record_change(member, before, request.user)  # type: ignore[arg-type]
        messages.success(request, f"{member.display_name} gespeichert.")
        return redirect("member_detail", pk=member.pk)
    return render(request, "members/member_edit.html", {"form": form, "member": member})


@require_POST
@role_required(*MANAGE_MEMBERS)
def member_access(request: HttpRequest, pk: int) -> HttpResponse:
    """Zugang für das Mitglied selbst oder einen Elternteil: Einladung oder direkte Verknüpfung."""
    member = get_object_or_404(Member, pk=pk)
    form = AccessForm(request.POST, kinds=services.link_kinds_for(member), member=member)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, str(error))
        return redirect("member_detail", pk=member.pk)
    link_only = request.POST.get("action") == "link"
    try:
        _, invitation = services.give_access(
            member,
            form.cleaned_data["email"],
            form.cleaned_data["kind"],
            invited_by=request.user,  # type: ignore[arg-type]
            send=not link_only,
        )
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("member_detail", pk=member.pk)
    if invitation is None:
        messages.success(request, f"Mit dem Benutzer {form.cleaned_data['email']} verknüpft und benachrichtigt.")
    elif link_only:
        response = render(
            request,
            "accounts/invitation_link.html",
            {"invitation": invitation, "url": accounts.invitation_url(invitation)},
        )
        response["Cache-Control"] = "no-store"
        return response
    else:
        messages.success(request, f"Einladung an {invitation.email} verschickt.")
    return redirect("member_detail", pk=member.pk)


@require_POST
@role_required(*MANAGE_MEMBERS)
def member_unlink(request: HttpRequest, pk: int, link_pk: int) -> HttpResponse:
    member_link = get_object_or_404(MemberLink, pk=link_pk, member_id=pk)
    services.unlink(member_link, by=request.user)  # type: ignore[arg-type]
    messages.success(request, f"Verknüpfung mit {member_link.user.display_name} gelöst.")
    if not services.has_access_left(member_link.user) and request.user.has_role(*MANAGE_USERS):  # type: ignore[union-attr]
        # Ohne Mitglied und Rolle sieht der Benutzer nichts mehr: gleich fragen, ob er gelöscht werden soll.
        back = reverse("member_detail", args=[pk])
        return redirect(f"{reverse('user_delete', args=[member_link.user.pk])}?weiter={back}")
    return redirect("member_detail", pk=pk)


# Interessen (Liste für Mitglieder und Zielgruppen)


@role_required(*MANAGE_MEMBERS)
def interest_list(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    interest = get_object_or_404(Interest, pk=pk) if pk else None
    rows = list(services.interests_with_usage())
    for row in rows:
        parts = services.usage_parts(row)
        row.in_use = bool(parts)  # type: ignore[attr-defined]
        row.blocked_text = usage.blocked_text(parts, "es") if parts else ""  # type: ignore[attr-defined]
        row.usage_text = ", ".join(parts)  # type: ignore[attr-defined]
    form = InterestForm(request.POST or None, instance=interest)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"Interesse „{saved.name}“ gespeichert.")
        return redirect("interest_list")
    return render(
        request,
        "members/interest_list.html",
        {"interests": rows, "form": form, "interest": interest, "confirm_delete": usage.confirm_pk(request)},
    )


@require_POST
@role_required(*MANAGE_MEMBERS)
def interest_reorder(request: HttpRequest) -> HttpResponse:
    return ordering.handle(request, Interest, "position", "interest_list")


@require_POST
@role_required(*MANAGE_MEMBERS)
def interest_delete(request: HttpRequest, pk: int) -> HttpResponse:
    interest = get_object_or_404(Interest, pk=pk)
    if ask := usage.ask_first(request, "interest_list", interest.pk):
        return ask
    if parts := services.interest_usage(interest):
        messages.error(request, usage.blocked_message(interest.name, parts, "es"))
        if usage.came_from_list(request):
            return redirect("interest_list")
        return redirect("interest_edit", pk=pk)
    interest.delete()
    messages.success(request, f"Interesse „{interest.name}“ gelöscht.")
    return redirect("interest_list")


# CSV-Import


@role_required(*MANAGE_MEMBERS)
def member_import(request: HttpRequest) -> HttpResponse:
    """Schritt 1: Datei hochladen, Vorschau zeigen. Schritt 2 (``action=apply``): übernehmen."""
    form = ImportForm()
    if request.method == "POST" and request.POST.get("action") == "apply":
        text = request.session.pop(IMPORT_SESSION_KEY, None)
        if not text:
            messages.error(request, "Die Vorschau ist abgelaufen. Lade die Datei bitte noch einmal hoch.")
            return redirect("member_import")
        # Ohne Auswahlfelder (alte Vorschau im Browser) gelten wie bisher alle Zeilen.
        lines = None
        if "selection" in request.POST:
            lines = {int(line) for line in request.POST.getlist("row") if line.isdigit()}
        result = csv_import.apply(text, by=request.user, lines=lines)
        new, changed = result.applied_count("new"), result.applied_count("changed")
        if not new and not changed:
            messages.info(request, "Keine Zeile ausgewählt, es wurde nichts übernommen.")
            return redirect("member_import")
        skipped = sum(1 for row in result.rows if row.selectable and not row.applied)
        counts = result.counts
        notes = []
        if skipped:
            notes.append(f"{skipped} nicht ausgewählt")
        if counts["error"]:
            notes.append(f"{counts['error']} Zeilen mit Fehlern übersprungen")
        messages.success(
            request,
            f"Import abgeschlossen: {new} neu, {changed} aktualisiert" + (f", {', '.join(notes)}." if notes else "."),
        )
        return redirect("member_list")
    if request.method == "POST":
        form = ImportForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                text = csv_import.decode(form.cleaned_data["file"].read())
                preview = csv_import.preview(text)
            except csv_import.CsvError as error:
                form.add_error("file", str(error))
            else:
                request.session[IMPORT_SESSION_KEY] = text
                return render(request, "members/import_preview.html", {"preview": preview})
    return render(request, "members/import.html", {"form": form})


@role_required(*MANAGE_MEMBERS)
def import_template(request: HttpRequest) -> HttpResponse:
    response = HttpResponse(csv_import.template_csv(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="mitglieder-vorlage.csv"'
    return response


# Meine Daten (Mitglieder und Eltern)


@login_required
def my_data(request: HttpRequest) -> HttpResponse:
    """Ein verknüpftes Mitglied: direkt dessen Seite. Mehrere: Übersicht mit einer Karte je Mitglied."""
    links = services.effective_links(request.user)
    if len(links) == 1:
        return redirect("my_member", pk=links[0].member.pk)
    return render(request, "members/my_data.html", {"links": links})


@login_required
def my_member(request: HttpRequest, pk: int) -> HttpResponse:
    member = _own_member(request, pk)
    several = len(services.effective_links(request.user)) > 1
    context = {
        "member": member,
        "several": several,
        "own_access": child_access.state(request.user, member),
        "tournament_places": tournaments.placements_for_member(member.pk),
    }
    return render(request, "members/my_member.html", context)


@login_required
def child_access_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Eltern richten den eigenen Zugang ihres Kindes ein (jedes Alter unter 18) (ADR 0024)."""
    member = _own_member(request, pk)
    own_access = child_access.state(request.user, member)
    if own_access is None:
        raise PermissionDenied
    form = ChildAccessForm(request.POST or None, member=member, initial={"email": member.email})
    if request.method == "POST" and own_access["own_user"] is None and form.is_valid():
        try:
            invitation = child_access.invite_child(
                request.user,  # type: ignore[arg-type]
                member,
                form.cleaned_data["email"],
                sync_member=form.cleaned_data["sync_member"],
            )
        except child_access.ChildAccessError as error:
            form.add_error("email", str(error))
        else:
            messages.success(request, f"Die Einladung an {invitation.email} ist unterwegs.")
            return redirect("my_member", pk=member.pk)
    return render(request, "members/child_access.html", {"member": member, "form": form, **own_access})


@login_required
@require_POST
def child_access_dismiss(request: HttpRequest, pk: int) -> HttpResponse:
    """„Nicht jetzt“ im Banner auf der Startseite."""
    member = _own_member(request, pk)
    if child_access.state(request.user, member) is None:
        raise PermissionDenied
    child_access.dismiss(request.user, member)  # type: ignore[arg-type]
    messages.info(
        request, f"Den eigenen Zugang für {member.first_name} kannst du jederzeit unter Meine Daten einrichten."
    )
    return redirect("home")


@login_required
def my_member_edit(request: HttpRequest, pk: int) -> HttpResponse:
    member = _own_member(request, pk)
    form = SelfServiceForm(request.POST or None, instance=member)
    before = services.member_snapshot(member)
    if request.method == "POST" and form.is_valid():
        form.save()
        services.record_change(member, before, request.user, "selbst")  # type: ignore[arg-type]
        messages.success(request, "Deine Änderungen sind gespeichert.")
        return redirect("my_member", pk=member.pk)
    return render(request, "members/my_member_edit.html", {"member": member, "form": form})


def _own_member(request: HttpRequest, pk: int) -> Member:
    member = get_object_or_404(Member, pk=pk)
    if not services.can_self_edit(request.user, member):
        raise PermissionDenied
    return member
