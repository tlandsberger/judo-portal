from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from allauth.mfa.models import Authenticator
from allauth.mfa.webauthn.internal import flows as webauthn_flows
from allauth.mfa.webauthn.views import AddWebAuthnView, EditWebAuthnView
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from portal.core import audit

from . import services
from .forms import EmailChangeForm, InvitationForm, ProfileForm, UserForm
from .models import EmailChange, Invitation, Role, User
from .permissions import MANAGE_USERS, role_required


@never_cache
def accept_invitation(request: HttpRequest, token: str) -> HttpResponse:
    """Einladungslink. Angenommen wird per Klick (POST); auch dann gibt es nur eine Einrichtungs-Sitzung
    (``services.accept``), damit Mail-Scanner, die Links öffnen und Buttons klicken, keinen Zugang bekommen."""
    invitation = Invitation.objects.filter(token=token).first()
    state = services.invitation_state(invitation)
    if state != "open":
        response = _no_body_for_head(
            request, render(request, "accounts/invitation_invalid.html", {"state": state}, status=410)
        )
    elif request.method == "POST" and invitation is not None:
        if services.accept(invitation, request) is None:
            response = render(request, "accounts/invitation_invalid.html", {"state": "done"})
        else:
            response = redirect("setup_login")
    else:
        response = _no_body_for_head(
            request, render(request, "accounts/invitation_accept.html", {"invitation": invitation})
        )
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _no_body_for_head(request: HttpRequest, response: HttpResponse) -> HttpResponse:
    if request.method == "HEAD":
        return HttpResponse(status=response.status_code)
    return response


@require_POST
@login_required
def setup_login_by_code(request: HttpRequest) -> HttpResponse:
    """„Lieber per Code anmelden“: Einrichtungs-Sitzung beenden, voller Zugang erst mit dem Mail-Code."""
    email = request.user.email  # type: ignore[union-attr]
    logout(request)
    messages.info(request, f"Lass dir jetzt einen Anmeldecode an {email} schicken.")
    return redirect("account_request_login_code")


@login_required
def setup_login(request: HttpRequest) -> HttpResponse:
    """Nach der Einladung: Anmeldewege einrichten (Passkey, Passwort oder nur Mail-Code)."""
    context = _login_methods(request.user)  # type: ignore[arg-type]
    context["setup_pending"] = bool(request.session.get(services.SETUP_SESSION_KEY))
    return render(request, "accounts/setup_login.html", context)


@login_required
def security(request: HttpRequest) -> HttpResponse:
    """„Meine Anmeldung“: Passkeys, Passwort, angemeldete Geräte und eigene Daten (Name, Telefon für Notfälle)."""
    user: User = request.user  # type: ignore[assignment]
    before = _profile(user)
    form = ProfileForm(request.POST or None, instance=user)
    if request.method == "POST" and form.is_valid():
        form.save()
        changes = _changes(before, _profile(user))
        if changes:
            audit.log(user, audit.Area.LOGIN, "profile", "Eigene Daten geändert", user=user, changes=changes)
        messages.success(request, "Deine Daten sind gespeichert.")
        return redirect("security")
    context = _login_methods(user)
    context["profile_form"] = form
    context.update(_email_context(user, own=True))
    return render(request, "accounts/security.html", context)


def _email_context(user: User, *, own: bool) -> dict[str, object]:
    return {
        "email_user": user,
        "email_form": EmailChangeForm(member_name=services.own_member_name(user), own=own),
        "email_pending": services.pending_email_change(user),
    }


def _change_email(request: HttpRequest, user: User) -> None:
    """Gemeinsam für den eigenen Zugang und die Benutzerverwaltung: ändern (Link senden) oder verwerfen."""
    actor: User = request.user  # type: ignore[assignment]
    if request.POST.get("action") == "cancel":
        services.cancel_email_change(user, actor)
        messages.success(request, "Die Änderung der E-Mail-Adresse ist verworfen.")
        return
    form = EmailChangeForm(request.POST, member_name=services.own_member_name(user), own=user == actor)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, str(error))
        return
    try:
        change = services.request_email_change(
            user, form.cleaned_data["email"], actor, sync_member=form.cleaned_data.get("sync_member", False)
        )
    except services.EmailChangeError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request, f"Wir haben einen Link an {change.email} geschickt. Erst danach gilt die neue Adresse."
        )


@require_POST
@login_required
def email_change(request: HttpRequest) -> HttpResponse:
    _change_email(request, request.user)  # type: ignore[arg-type]
    return redirect(reverse("security") + "#e-mail")


@never_cache
def confirm_email_change(request: HttpRequest, token: str) -> HttpResponse:
    """Link aus der Mail an die neue Adresse; bestätigt wird per Klick (POST), damit ein bloßes Öffnen nichts ändert."""
    change = EmailChange.objects.filter(token=token).select_related("user").first()
    if change is None or not change.is_valid:
        return render(request, "accounts/email_change_confirm.html", {"change": None}, status=410)
    if request.method == "POST":
        try:
            user = services.confirm_email_change(change, request)
        except services.EmailChangeError as error:
            return render(request, "accounts/email_change_confirm.html", {"error": str(error)}, status=410)
        messages.success(request, f"Deine E-Mail-Adresse ist jetzt {user.email}.")
        if request.user.is_authenticated and request.user.pk == user.pk:
            return redirect("security")
        return redirect("account_login")
    return render(request, "accounts/email_change_confirm.html", {"change": change})


def _profile(user: User) -> dict[str, str]:
    return {"Vorname": user.first_name, "Nachname": user.last_name, "Telefon": user.phone}


def _changes(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    return {label: [before[label], after[label]] for label in before if before[label] != after[label]}


def _login_methods(user: User) -> dict[str, object]:
    passkeys = Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN)
    return {"passkeys": passkeys, "has_password": user.has_usable_password()}


@role_required(*MANAGE_USERS)
def user_list(request: HttpRequest) -> HttpResponse:
    users = [(target_user, services.is_set_up(target_user)) for target_user in User.objects.all()]
    invitations = Invitation.objects.filter(accepted_at__isnull=True)
    return render(
        request,
        "accounts/user_list.html",
        {"users": users, "invitations": invitations, "roles": Role},
    )


@role_required(*MANAGE_USERS)
def invite(request: HttpRequest) -> HttpResponse:
    allow_admin = request.user.has_role(Role.ADMIN)  # type: ignore[union-attr]
    form = InvitationForm(request.POST or None, allow_admin=allow_admin)
    if request.method == "POST" and form.is_valid():
        link_only = request.POST.get("action") == "link"
        invitation = services.invite(
            form.cleaned_data["email"],
            first_name=form.cleaned_data["first_name"],
            last_name=form.cleaned_data["last_name"],
            roles=form.cleaned_data["roles"],
            invited_by=request.user,  # type: ignore[arg-type]
            send=not link_only,
        )
        if link_only:
            return _show_link(request, invitation)
        messages.success(request, f"Einladung an {invitation.email} verschickt.")
        return redirect("user_list")
    return render(request, "accounts/invite.html", {"form": form})


@require_POST
@role_required(*MANAGE_USERS)
def resend_invitation(request: HttpRequest, pk: int) -> HttpResponse:
    invitation = get_object_or_404(Invitation, pk=pk, accepted_at__isnull=True)
    services.resend(invitation, by=request.user)  # type: ignore[arg-type]
    messages.success(request, f"Einladung an {invitation.email} erneut verschickt.")
    return redirect("user_list")


@require_POST
@role_required(*MANAGE_USERS)
def invitation_link(request: HttpRequest, pk: int) -> HttpResponse:
    """Neuen Einladungslink erzeugen und anzeigen (zum Kopieren), ohne Mail."""
    invitation = get_object_or_404(Invitation, pk=pk, accepted_at__isnull=True)
    services.new_link(invitation, by=request.user)  # type: ignore[arg-type]
    return _show_link(request, invitation)


def _show_link(request: HttpRequest, invitation: Invitation) -> HttpResponse:
    response = render(
        request,
        "accounts/invitation_link.html",
        {"invitation": invitation, "url": services.invitation_url(invitation)},
    )
    response["Cache-Control"] = "no-store"
    return response


@require_POST
@role_required(*MANAGE_USERS)
def reinvite_user(request: HttpRequest, pk: int) -> HttpResponse:
    """Neue Einladung für einen Benutzer, der seinen Zugang noch nicht eingerichtet hat (per Mail oder nur Link)."""
    target_user = get_object_or_404(User, pk=pk, is_active=True)
    if services.has_login_method(target_user):
        messages.info(request, f"{target_user.display_name} hat den Zugang bereits eingerichtet.")
        return redirect("edit_user", pk=target_user.pk)
    link_only = request.POST.get("action") == "link"
    invitation = services.reinvite(target_user, invited_by=request.user, send=not link_only)  # type: ignore[arg-type]
    if link_only:
        return _show_link(request, invitation)
    messages.success(request, f"Einladung an {target_user.email} erneut verschickt.")
    return redirect("edit_user", pk=target_user.pk)


@require_POST
@role_required(*MANAGE_USERS)
def delete_invitation(request: HttpRequest, pk: int) -> HttpResponse:
    invitation = get_object_or_404(Invitation, pk=pk, accepted_at__isnull=True)
    invitation.delete()
    audit.log(request.user, audit.Area.USERS, "invite_delete", f"Einladung an {invitation.email} zurückgezogen")
    messages.success(request, f"Einladung an {invitation.email} zurückgezogen.")
    return redirect("user_list")


@role_required(*MANAGE_USERS)
def edit_user(request: HttpRequest, pk: int) -> HttpResponse:
    target_user = get_object_or_404(User, pk=pk)
    actor: User = request.user  # type: ignore[assignment]
    allow_admin = actor.has_role(Role.ADMIN)
    # Administratoren darf nur ein Administrator ändern.
    if target_user.has_role(Role.ADMIN) and not allow_admin:
        messages.error(request, "Administratoren kann nur ein Administrator ändern.")
        return redirect("user_list")
    before = {"Vorname": target_user.first_name, "Nachname": target_user.last_name}
    before_name = target_user.display_name
    form = UserForm(request.POST or None, instance=target_user, allow_admin=allow_admin)
    if request.method == "POST" and form.is_valid():
        roles = list(form.cleaned_data["roles"])
        if not allow_admin and Role.ADMIN in target_user.roles:
            roles.append(Role.ADMIN)
        if target_user == actor and Role.ADMIN in target_user.roles and Role.ADMIN not in roles:
            messages.error(request, "Du kannst dir die Administrator-Rolle nicht selbst entziehen.")
            return redirect("edit_user", pk=target_user.pk)
        form.save()
        changes = _changes(before, {"Vorname": target_user.first_name, "Nachname": target_user.last_name})
        if changes:
            audit.log(
                actor, audit.Area.USERS, "name", f"Name von {before_name} geändert", user=target_user, changes=changes
            )
        role_before = target_user.role_labels
        target_user.set_roles(roles)
        if role_before != target_user.role_labels:
            audit.log(
                actor,
                audit.Area.USERS,
                "roles",
                f"Rollen von {target_user.display_name} geändert",
                user=target_user,
                changes={"Rollen": [", ".join(role_before), ", ".join(target_user.role_labels)]},
            )
        messages.success(request, f"{target_user.display_name} gespeichert.")
        if (
            role_before
            and not target_user.roles
            and target_user != actor
            and not services.linked_members(target_user, viewer=actor)
        ):
            # Ohne Rolle und Mitglied sieht der Benutzer nichts mehr: gleich fragen, ob er gelöscht werden soll.
            return redirect(f"{reverse('user_delete', args=[target_user.pk])}?weiter={reverse('user_list')}")
        return redirect("user_list")
    context = {
        "target_user": target_user,
        "form": form,
        "set_up": services.has_login_method(target_user),
        "linked_members": services.linked_members(target_user, viewer=actor),
    }
    context.update(_email_context(target_user, own=target_user == actor))
    return render(request, "accounts/edit_user.html", context)


@require_POST
@role_required(*MANAGE_USERS)
def user_email_change(request: HttpRequest, pk: int) -> HttpResponse:
    """E-Mail-Adresse eines Benutzers ändern, z. B. wenn die alte nicht mehr erreichbar ist; gilt nach Bestätigung."""
    target_user = get_object_or_404(User, pk=pk)
    if target_user.has_role(Role.ADMIN) and not request.user.has_role(Role.ADMIN):  # type: ignore[union-attr]
        messages.error(request, "Administratoren kann nur ein Administrator ändern.")
    else:
        _change_email(request, target_user)
    return redirect(reverse("edit_user", args=[pk]) + "#e-mail")


@require_POST
@role_required(*MANAGE_USERS)
def toggle_active(request: HttpRequest, pk: int) -> HttpResponse:
    target_user = get_object_or_404(User, pk=pk)
    actor: User = request.user  # type: ignore[assignment]
    if target_user == actor:
        messages.error(request, "Du kannst dich nicht selbst deaktivieren.")
    elif target_user.has_role(Role.ADMIN) and not actor.has_role(Role.ADMIN):
        messages.error(request, "Administratoren kann nur ein Administrator ändern.")
    else:
        target_user.is_active = not target_user.is_active
        target_user.deactivated_at = None if target_user.is_active else timezone.now()
        target_user.deletion_notice_sent_at = None
        # Deaktivierte Benutzer gelten sofort als abgemeldet: Django lässt inaktive Nutzer nicht mehr durch.
        target_user.save(update_fields=["is_active", "deactivated_at", "deletion_notice_sent_at"])
        state = "aktiviert" if target_user.is_active else "deaktiviert"
        audit.log(actor, audit.Area.USERS, "active", f"{target_user.display_name} {state}", user=target_user)
        messages.success(request, f"{target_user.display_name} {state}.")
    return redirect("edit_user", pk=target_user.pk)


class PasskeyAddView(AddWebAuthnView):
    """Passkey anlegen, danach direkt zum Namen: vorbefüllt nach Passwortmanager bzw. Gerät, optional überschreiben."""

    def form_valid(self, form: Any) -> HttpResponse:
        authenticator, _ = webauthn_flows.add_authenticator(
            self.request, name=form.cleaned_data["name"], credential=form.cleaned_data["credential"]
        )
        query = urlencode({"neu": "1", "next": _passkey_next(self.request)})
        return redirect(reverse("mfa_edit_webauthn", args=[authenticator.pk]) + "?" + query)


class PasskeyEditView(EditWebAuthnView):
    """Passkey benennen (direkt nach dem Anlegen) bzw. umbenennen."""

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        return {
            **super().get_context_data(**kwargs),
            "is_new": "neu" in self.request.GET,
            "next_url": _passkey_next(self.request),
        }

    def get_success_url(self) -> str:
        return _passkey_next(self.request) if "next" in self.request.POST else reverse("mfa_list_webauthn")


def _passkey_next(request: HttpRequest) -> str:
    """Wohin es nach dem Benennen geht: zurück zur aufrufenden Seite (z. B. Einrichtung), sonst „Meine Anmeldung“."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return reverse("security")
