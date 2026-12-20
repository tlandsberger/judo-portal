"""Nachrichten zu Erklärungen und Nachweisen (ADR 0037)."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from portal.accounts.models import Role, User
from portal.events.services import member_user
from portal.notifications import services as notifications

from .models import Cycle, Kind, Proof, ProofReview, ProofStatus, Statement

if TYPE_CHECKING:
    from portal.members.models import Member

    from .services import Requirement

REMIND_HOUR = 9
REMIND_UNTIL_HOUR = 20


def statement_confirmed(statement: Statement) -> None:
    """Bestätigung einer Abgabe direkt per Mail an den Abgebenden (Belegcharakter, ADR 0011)."""
    user = statement.given_by
    if user is None or not user.email:
        return
    context = {
        "user": user,
        "statement": statement,
        "template": statement.template,
        "version": statement.version,
        "member": statement.member,
        "given_at": statement.given_at,
        "base_url": settings.BASE_URL,
    }
    message = EmailMultiAlternatives(
        subject=settings.EMAIL_SUBJECT_PREFIX + f"Bestätigung: {statement.template.name}",
        body=render_to_string("compliance/email/statement_confirmation.txt", context),
        to=[user.email],
    )
    message.attach_alternative(render_to_string("compliance/email/statement_confirmation.html", context), "text/html")
    message.send()


def _reviewers(proof: Proof) -> list[User]:
    """Prüfer der Vorlage (Rolle, sonst Administratoren), ohne den Einreicher und den Betroffenen selbst."""
    users = list(User.objects.filter(is_active=True).order_by("pk"))
    role = proof.template.reviewer_role
    chosen = [u for u in users if u.has_role(role)] or [u for u in users if u.has_role(Role.ADMIN)]
    own = member_user(proof.member)
    return [u for u in chosen if u.pk != proof.submitted_by_id and (own is None or u.pk != own.pk)]


def proof_submitted(proof: Proof) -> None:
    """Eingereichten oder (beim Führungszeugnis) angekündigten Nachweis an die Prüfer melden."""
    stamp = int(proof.submitted_at.timestamp())
    url = reverse("compliance_review", args=[proof.pk])
    if proof.status == ProofStatus.ANNOUNCED:
        body = f"{proof.member.display_name} hat ein Führungszeugnis zur Einsicht angekündigt."
    else:
        body = f"{proof.member.display_name} hat „{proof.template.name}“ eingereicht."
    for user in _reviewers(proof):
        notifications.notify(
            user,
            key=f"proof-submitted:{proof.pk}:{user.pk}:{stamp}",
            kind="proof_submitted",
            title=f"Nachweis: {proof.template.name}",
            body=body,
            url=url,
        )


def police_certificate_rejected(member: Member, proof_pk: int | None) -> None:
    """Nicht bestätigtes Führungszeugnis: fester Text ohne Grund an den eigenen Benutzer des Mitglieds."""
    user = member_user(member)
    if user is None:
        return
    notifications.notify(
        user,
        key=f"proof-rejected:{proof_pk}",
        kind="proof_decided",
        title="Führungszeugnis nicht bestätigt",
        body="Dein Führungszeugnis wurde nicht bestätigt. Bitte sprich die Abteilungsleitung an.",
        url=reverse("compliance_mine"),
    )


def proof_decided(proof: Proof, review: ProofReview) -> None:
    """Ablehnung oder endgültige Bestätigung an den eigenen Benutzer des Mitglieds."""
    user = member_user(proof.member)
    if user is None:
        return
    if review.approved:
        title = f"Bestätigt: {proof.template.name}"
        body = f"Dein Nachweis „{proof.template.name}“ ist bestätigt."
        key = f"proof-confirmed:{proof.pk}"
    else:
        title = f"Abgelehnt: {proof.template.name}"
        body = f"Dein Nachweis „{proof.template.name}“ wurde abgelehnt: {review.reason}"
        key = f"proof-rejected:{proof.pk}:{review.pk}"
    notifications.notify(user, key=key, kind="proof_decided", title=title, body=body, url=reverse("compliance_mine"))


def _requirement_text(row: Requirement) -> tuple[str, str]:
    name = row.template.name
    is_proof = row.template.kind == Kind.PROOF
    if row.state == "missing":
        if is_proof:
            return "Nachweis fehlt", f"Bitte reiche „{name}“ ein."
        return "Erklärung fehlt", f"Bitte gib „{name}“ ab."
    if row.state == "rejected":
        return "Nachweis abgelehnt", f"„{name}“ wurde abgelehnt: {row.rejection}"
    if row.state == "expired":
        return "Nachweis abgelaufen", f"„{name}“ ist abgelaufen. Bitte reiche einen neuen ein."
    if row.template.cycle == Cycle.YEARLY and not is_proof:
        return "Läuft bald ab", f"Bitte gib „{name}“ für {row.year} ab."
    return "Läuft bald ab", f"„{name}“ läuft am {row.due:%d.%m.%Y} ab."


def remind(today: date | None = None) -> int:
    """Erinnert Übungsleiter an fehlende, abgelehnte, abgelaufene (monatlich) und bald ablaufende (einmal) Punkte."""
    from .services import active_templates, member_users, requirements
    from .trainers import trainer_members

    today = today or timezone.localdate()
    url = reverse("compliance_mine")
    members = trainer_members(today)
    users = member_users(members)
    templates = active_templates()
    sent = 0
    for member in members:
        user = users.get(member.pk)
        if user is None:
            continue
        for row in requirements(member, today, templates=templates, check_trainer=False):
            if row.state in ("missing", "rejected", "expired"):
                when = f"{row.state}:{today:%Y-%m}"
            elif row.state == "expiring":
                when = f"{row.due}"
            else:
                continue
            title, body = _requirement_text(row)
            key = f"compliance:{row.template.pk}:{member.pk}:{row.year or ''}:{when}"
            if notifications.notify(user, key=key, kind="compliance_reminder", title=title, body=body, url=url):
                sent += 1
    return sent


def _heads() -> list[User]:
    users = User.objects.filter(is_active=True).order_by("pk")
    heads = [user for user in users if user.has_role(Role.DEPARTMENT_HEAD)]
    return heads or [user for user in users if user.has_role(Role.ADMIN)]


def digest(today: date | None = None) -> int:
    """Montags an die Abteilungsleitung: offene Prüfungen und Übungsleiter mit offenen Punkten."""
    from .services import can_review, overview_rows

    today = today or timezone.localdate()
    if today.weekday() != 0:
        return 0
    heads = _heads()
    if not heads:
        return 0
    open_proofs = list(
        Proof.objects.filter(
            status__in=[ProofStatus.ANNOUNCED, ProofStatus.SUBMITTED, ProofStatus.FIRST_REVIEW],
            template__is_active=True,
        ).select_related("template", "member")
    )
    trainers = sum(
        1
        for _member, _user, rows in overview_rows(today)
        if any(row.state in ("missing", "expired", "rejected") for row in rows)
    )
    iso = today.isocalendar()
    sent = 0
    for user in heads:
        reviews = sum(1 for proof in open_proofs if can_review(user, proof))
        if reviews == 0 and trainers == 0:
            continue
        parts = []
        if reviews:
            parts.append(
                f"{reviews} Nachweis{'e' if reviews != 1 else ''} warte{'n' if reviews != 1 else 't'} auf Prüfung"
            )
        if trainers:
            parts.append(
                f"{trainers} Übungsleiter {'haben' if trainers != 1 else 'hat'} offene Erklärungen oder Nachweise"
            )
        if notifications.notify(
            user,
            key=f"compliance-digest:{user.pk}:{iso.year}-W{iso.week:02d}",
            kind="compliance_digest",
            title="Erklärungen und Nachweise",
            body=", ".join(parts) + ".",
            url=reverse("compliance_overview"),
        ):
            sent += 1
    return sent


_last_run: list[date] = []  # Tag des letzten Laufs in diesem Prozess


def run_remind() -> None:
    """Läuft alle 5 Minuten; erinnert wird einmal am Tag zwischen 9 und 20 Uhr, die Schlüssel verhindern Doppeltes."""
    now = timezone.localtime()
    if not REMIND_HOUR <= now.hour < REMIND_UNTIL_HOUR or now.date() in _last_run:
        return
    remind(now.date())
    digest(now.date())
    _last_run[:] = [now.date()]
