"""Erklärungen und Nachweise: Status je Mitglied, Erklärung abgeben (ADR 0037)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.utils import timezone

from portal.accounts.models import Role, User
from portal.core import audit
from portal.events.services import member_user
from portal.members.models import LinkKind, Member, MemberLink

from . import files, notices
from .models import (
    Attachment,
    Cycle,
    Kind,
    Marker,
    Proof,
    ProofReview,
    ProofStatus,
    Statement,
    Template,
    TemplateVersion,
)
from .trainers import is_trainer, trainer_members

State = Literal["missing", "ok", "expiring", "expired", "pending", "rejected", "announced"]
OPEN_STATES: frozenset[str] = frozenset({"missing", "expired", "rejected", "expiring"})


class ComplianceError(Exception):
    """Fachliche Ablehnung; die Nachricht ist für die Oberfläche."""


@dataclass
class Requirement:
    template: Template
    state: State
    statement: Statement | None = None
    proof: Proof | None = None
    due: date | None = None
    year: int | None = None
    rejection: str = ""


@dataclass
class ActiveTemplate:
    """Aktive Vorlage mit ihrer gültigen Textversion, einmal geladen für viele Mitglieder."""

    template: Template
    version: TemplateVersion
    renewal: int = 0  # höchste gültige Versionsnummer mit „Erneute Abgabe nötig“ (0: keine)


def active_templates() -> list[ActiveTemplate]:
    """Aktive Erklärungen und Nachweise mit gültiger Version (zwei Abfragen)."""
    now = timezone.now()
    result: list[ActiveTemplate] = []
    for template in Template.objects.filter(is_active=True).exclude(kind=Kind.CONSENT).prefetch_related("versions"):
        valid = sorted((v for v in template.versions.all() if v.valid_from <= now), key=lambda v: -v.number)
        if not valid:
            continue
        version = valid[0]
        renewal = next((v.number for v in valid if v.requires_renewal), 0)
        result.append(ActiveTemplate(template, version, renewal))
    return result


def _once_requirement(active: ActiveTemplate, member: Member) -> Requirement:
    template = active.template
    statement = (
        Statement.objects.filter(
            template=template, member=member, year__isnull=True, version__number__gte=active.renewal
        )
        .select_related("version")
        .order_by("-given_at")
        .first()
    )
    return Requirement(template, "ok" if statement else "missing", statement=statement)


def _yearly_requirements(template: Template, member: Member, today: date) -> list[Requirement]:
    years = [today.year] + ([today.year + 1] if today.month == 12 else [])
    given = {
        s.year: s
        for s in Statement.objects.filter(template=template, member=member, year__in=years).order_by("given_at")
    }
    rows = []
    for year in years:
        statement = given.get(year)
        if statement:
            state: State = "ok"
        else:
            state = "missing" if year == today.year else "expiring"
        rows.append(Requirement(template, state, statement=statement, due=date(year, 12, 31), year=year))
    return rows


def _validity_state(template: Template, proof: Proof, today: date) -> State:
    if proof.valid_until is not None and proof.valid_until < today:
        return "expired"
    if proof.valid_until is not None and today >= proof.valid_until - timedelta(weeks=template.remind_weeks):
        return "expiring"
    return "ok"


def _proof_requirement(template: Template, member: Member, today: date) -> Requirement:
    proofs = list(
        Proof.objects.filter(template=template, member=member)
        .prefetch_related("reviews")
        .order_by("-submitted_at", "-pk")
    )
    if not proofs:
        return Requirement(template, "missing")
    proof = proofs[0]
    state: State
    if proof.status == ProofStatus.ANNOUNCED:
        state = "announced"
    elif proof.status in (ProofStatus.SUBMITTED, ProofStatus.FIRST_REVIEW):
        state = "pending"
    elif proof.status == ProofStatus.REJECTED:
        confirmed = next((p for p in proofs[1:] if p.status == ProofStatus.CONFIRMED), None)
        if confirmed is not None and _validity_state(template, confirmed, today) != "expired":
            # Abgelehnter neuer Nachweis: Der ältere bestätigte gilt weiter.
            proof = confirmed
            state = _validity_state(template, confirmed, today)
        else:
            state = "rejected"
    else:
        state = _validity_state(template, proof, today)
    rejection = ""
    if state == "rejected":
        refused = [r for r in proof.reviews.all() if not r.approved]
        rejection = max(refused, key=lambda r: r.pk).reason if refused else ""
    return Requirement(template, state, proof=proof, due=proof.valid_until, rejection=rejection)


def requirements(
    member: Member,
    today: date | None = None,
    *,
    templates: list[ActiveTemplate] | None = None,
    check_trainer: bool = True,
) -> list[Requirement]:
    """Was von einem Übungsleiter verlangt wird und wie der Stand ist (Vorlagen aktiv und mit gültiger Version).

    Wer viele Mitglieder durchgeht, lädt die Vorlagen einmal mit ``active_templates`` und übergibt sie; wer schon
    weiß, dass das Mitglied Übungsleiter ist, setzt ``check_trainer=False``."""
    today = today or timezone.localdate()
    if check_trainer and not is_trainer(member, today):
        return []
    rows: list[Requirement] = []
    for active in templates if templates is not None else active_templates():
        template = active.template
        if template.kind == Kind.PROOF:
            rows.append(_proof_requirement(template, member, today))
        elif template.cycle == Cycle.YEARLY:
            rows.extend(_yearly_requirements(template, member, today))
        else:
            rows.append(_once_requirement(active, member))
    return rows


def member_users(members: list[Member]) -> dict[int, User]:
    """Eigene aktive Benutzer zu vielen Mitgliedern in einer Abfrage (wie ``events.services.member_user``)."""
    links = MemberLink.objects.filter(member__in=members, kind=LinkKind.SELF, user__is_active=True).select_related(
        "user"
    )
    result: dict[int, User] = {}
    for link in links.order_by("pk"):
        result.setdefault(link.member_id, link.user)
    return result


def overview_rows(today: date | None = None) -> list[tuple[Member, User | None, list[Requirement]]]:
    """Alle Übungsleiter mit ihrem Benutzer (``None``: kein Benutzer verknüpft) und dem Stand je aktiver Vorlage."""
    today = today or timezone.localdate()
    members = trainer_members(today)
    users = member_users(members)
    templates = active_templates()
    return [
        (member, users.get(member.pk), requirements(member, today, templates=templates, check_trainer=False))
        for member in members
    ]


def open_count(member: Member) -> int:
    return sum(1 for row in requirements(member) if row.state in OPEN_STATES)


def _allowed_years(today: date) -> set[int]:
    return {today.year} | ({today.year + 1} if today.month == 12 else set())


def declare(member: Member, version: TemplateVersion, by: User, year: int | None) -> Statement:
    """Erklärung zur angezeigten Textversion abgeben; wiederholtes Abgeben liefert die vorhandene zurück."""
    template = version.template
    if not template.is_active or template.kind != Kind.DECLARATION:
        raise ComplianceError("Diese Erklärung kann nicht abgegeben werden.")
    if member_user(member) != by:
        raise ComplianceError("Du kannst Erklärungen nur für dich selbst abgeben.")
    if template.cycle == Cycle.YEARLY:
        if year is None or year not in _allowed_years(timezone.localdate()):
            raise ComplianceError("Das Jahr ist für diese Erklärung nicht möglich.")
    elif year is not None:
        raise ComplianceError("Diese Erklärung gilt nicht für ein bestimmtes Jahr.")
    with transaction.atomic():
        existing = Statement.objects.filter(template=template, member=member, year=year, version=version).first()
        if existing:
            return existing
        statement = Statement.objects.create(
            template=template,
            version=version,
            member=member,
            year=year,
            given_by=by,
            given_by_name=by.display_name,
        )
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "statement_given",
            f"Erklärung „{template.name}“ (Version {version.number}) abgegeben",
            member=member,
            user=by,
        )
        transaction.on_commit(lambda: notices.statement_confirmed(statement))
    return statement


REVIEWABLE = (ProofStatus.ANNOUNCED, ProofStatus.SUBMITTED, ProofStatus.FIRST_REVIEW)


def _has_reviewer_role(user: User, template: Template) -> bool:
    return user.has_role(template.reviewer_role) or user.has_role(Role.ADMIN)


def _may_review(user: User, template: Template, member: Member, submitted_by_id: int | None) -> bool:
    if not _has_reviewer_role(user, template):
        return False
    if submitted_by_id == user.pk:
        return False
    own = member_user(member)
    return own is None or own.pk != user.pk


def can_review(user: User, proof: Proof) -> bool:
    """Prüfer-Rolle, nicht der Einreicher, nicht der Betroffene und noch kein eigener Prüfschritt."""
    if not _may_review(user, proof.template, proof.member, proof.submitted_by_id):
        return False
    return not proof.reviews.filter(reviewer=user).exists()


def can_see_file(user: User, proof: Proof) -> bool:
    return _has_reviewer_role(user, proof.template) or proof.submitted_by_id == user.pk


def four_eyes_possible(template: Template) -> bool:
    users = User.objects.filter(is_active=True)
    return sum(1 for u in users if _has_reviewer_role(u, template)) >= 2


def _valid_until(template: Template, issued_on: date | None, valid_until: date | None = None) -> date | None:
    if template.valid_years and issued_on:
        try:
            return issued_on.replace(year=issued_on.year + template.valid_years)
        except ValueError:  # 29. Februar
            return issued_on.replace(year=issued_on.year + template.valid_years, day=28)
    if template.valid_until_entered:
        return valid_until
    return None


def _own_proof_template(template: Template) -> None:
    if not template.is_active or template.kind != Kind.PROOF:
        raise ComplianceError("Dieser Nachweis kann nicht eingereicht werden.")


def _check_own(member: Member, by: User) -> None:
    if member_user(member) != by:
        raise ComplianceError("Du kannst Nachweise nur für dich selbst einreichen.")


def announce(member: Member, template: Template, by: User) -> Proof:
    """Führungszeugnis ankündigen: Der Übungsleiter zeigt es persönlich vor, der Prüfer erfasst die Einsicht."""
    _own_proof_template(template)
    if template.marker != Marker.POLICE_CERTIFICATE:
        raise ComplianceError("Nur das Führungszeugnis wird angekündigt.")
    _check_own(member, by)
    with transaction.atomic():
        existing = Proof.objects.filter(template=template, member=member, status__in=REVIEWABLE).first()
        if existing:
            return existing
        proof = Proof.objects.create(
            template=template,
            member=member,
            submitted_by=by,
            submitted_by_name=by.display_name,
            status=ProofStatus.ANNOUNCED,
        )
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "proof_announced",
            f"Nachweis „{template.name}“ angekündigt",
            member=member,
            user=by,
        )
    notices.proof_submitted(proof)
    return proof


def submit_proof(
    member: Member,
    template: Template,
    by: User,
    *,
    issued_on: date | None,
    valid_until: date | None = None,
    upload: UploadedFile | None = None,
    note: str = "",
) -> Proof:
    _own_proof_template(template)
    if template.marker == Marker.POLICE_CERTIFICATE:
        raise ComplianceError("Das Führungszeugnis wird angekündigt und vom Prüfer eingesehen, nicht hochgeladen.")
    _check_own(member, by)
    if issued_on is None:
        raise ComplianceError("Bitte gib an, wann der Nachweis ausgestellt wurde.")
    if template.valid_until_entered and valid_until is None:
        raise ComplianceError("Bitte gib an, bis wann der Nachweis gilt.")
    if template.attachment == Attachment.REQUIRED and upload is None:
        raise ComplianceError("Bitte hänge den Nachweis als Datei an.")
    if template.attachment == Attachment.FORBIDDEN and upload is not None:
        raise ComplianceError("Zu diesem Nachweis ist kein Anhang vorgesehen.")
    if upload is not None:
        files.check(upload)
    proof = Proof(
        template=template,
        member=member,
        submitted_by=by,
        submitted_by_name=by.display_name,
        issued_on=issued_on,
        valid_until=_valid_until(template, issued_on, valid_until),
        note=note.strip(),
        status=ProofStatus.SUBMITTED,
    )
    with transaction.atomic():
        if upload is not None:
            proof.filename = (upload.name or "anhang")[:200]
            proof.file.save(proof.filename, upload, save=False)
        proof.save()
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "proof_submitted",
            f"Nachweis „{template.name}“ eingereicht" + (" (mit Anhang)" if upload is not None else ""),
            member=member,
            user=by,
        )
    notices.proof_submitted(proof)
    return proof


def _replace_older(proof: Proof, by: User | None = None) -> None:
    """Beim Führungszeugnis bleibt nur der neueste Vermerk."""
    older = Proof.objects.filter(template=proof.template, member=proof.member).exclude(pk=proof.pk)
    count = older.count()
    if count:
        for old in older:
            old.delete()
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "proof_replaced",
            f"{count} älterer Vermerk „{proof.template.name}“ ersetzt",
            member=proof.member,
        )


def review(proof: Proof, by: User, *, approved: bool, reason: str = "", issued_on: date | None = None) -> Proof:
    reason = reason.strip()
    with transaction.atomic():
        proof = Proof.objects.select_for_update().select_related("template", "member").get(pk=proof.pk)
        template = proof.template
        if proof.status not in REVIEWABLE:
            raise ComplianceError("Dieser Nachweis wird nicht mehr geprüft.")
        if not can_review(by, proof):
            raise ComplianceError("Du darfst diesen Nachweis nicht prüfen.")
        is_police = template.marker == Marker.POLICE_CERTIFICATE
        if not approved and is_police:
            # Beim Führungszeugnis wird kein Grund gespeichert und der Vermerk sofort gelöscht (ADR 0037).
            if reason:
                raise ComplianceError("Beim Führungszeugnis wird kein Grund gespeichert.")
            member, proof_pk = proof.member, proof.pk
            proof.delete()
            audit.log(
                by,
                audit.Area.COMPLIANCE,
                "proof_rejected",
                f"Nachweis „{template.name}“ nicht bestätigt, Vermerk gelöscht",
                member=member,
            )
            notices.police_certificate_rejected(member, proof_pk)
            return proof
        if not approved:
            if not reason:
                raise ComplianceError("Bitte gib einen Grund für die Ablehnung an.")
            step = ProofReview.objects.create(
                proof=proof, reviewer=by, reviewer_name=by.display_name, approved=False, reason=reason
            )
            proof.status = ProofStatus.REJECTED
            proof.save(update_fields=["status"])
            audit.log(
                by,
                audit.Area.COMPLIANCE,
                "proof_rejected",
                f"Nachweis „{template.name}“ abgelehnt",
                member=proof.member,
            )
            notices.proof_decided(proof, step)
            return proof
        if is_police:
            if issued_on is None:
                raise ComplianceError("Bitte trage ein, wann das Führungszeugnis ausgestellt wurde.")
            proof.issued_on = issued_on
            proof.valid_until = _valid_until(template, issued_on)
        first_done = proof.reviews.filter(approved=True).exists()
        step = ProofReview.objects.create(proof=proof, reviewer=by, reviewer_name=by.display_name, approved=True)
        if template.four_eyes and not first_done:
            proof.status = ProofStatus.FIRST_REVIEW
            proof.save(update_fields=["status", "issued_on", "valid_until"])
            audit.log(
                by,
                audit.Area.COMPLIANCE,
                "proof_first_review",
                f"Nachweis „{template.name}“: erste Prüfung",
                member=proof.member,
            )
            return proof
        proof.status = ProofStatus.CONFIRMED
        proof.save(update_fields=["status", "issued_on", "valid_until"])
        if proof.file and template.delete_attachment_after_confirm:
            files.remove(proof)
        if is_police:
            _replace_older(proof, by)
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "proof_confirmed",
            f"Nachweis „{template.name}“ bestätigt" + (" (Führungszeugnis eingesehen)" if is_police else ""),
            member=proof.member,
        )
        notices.proof_decided(proof, step)
    return proof


def record_police_certificate(member: Member, by: User, issued_on: date) -> Proof:
    """Prüfer erfasst die Einsicht in ein Führungszeugnis direkt (ohne vorherige Ankündigung)."""
    template = Template.objects.filter(marker=Marker.POLICE_CERTIFICATE, is_active=True).first()
    if template is None:
        raise ComplianceError("Es gibt keine aktive Vorlage für das Führungszeugnis.")
    if not _may_review(by, template, member, None):
        raise ComplianceError("Du darfst das Führungszeugnis nicht erfassen.")
    if member.left_on is not None and member.left_on <= timezone.localdate():
        raise ComplianceError("Das Mitglied ist ausgetreten.")
    with transaction.atomic():
        proof = Proof.objects.create(
            template=template,
            member=member,
            submitted_by=by,
            submitted_by_name=by.display_name,
            issued_on=issued_on,
            valid_until=_valid_until(template, issued_on),
            status=ProofStatus.CONFIRMED,
        )
        ProofReview.objects.create(proof=proof, reviewer=by, reviewer_name=by.display_name, approved=True)
        _replace_older(proof, by)
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "proof_recorded",
            f"Nachweis „{template.name}“ erfasst (Führungszeugnis eingesehen)",
            member=member,
        )
    return proof


# Vorlagen pflegen

TEMPLATE_AUDIT_FIELDS = [
    "name",
    "description",
    "marker",
    "is_active",
    "cycle",
    "valid_years",
    "valid_until_entered",
    "remind_weeks",
    "attachment",
    "delete_attachment_after_confirm",
    "reviewer_role",
    "four_eyes",
    "position",
]


def can_manage(user: User) -> bool:
    return user.has_role(Role.DEPARTMENT_HEAD) or user.has_role(Role.ADMIN)


def template_snapshot(template: Template) -> dict[str, object]:
    """Stand der Vorlage für ``save_template`` (vor der Änderung aufnehmen)."""
    return audit.snapshot(template, TEMPLATE_AUDIT_FIELDS)


def save_template(template: Template, by: User, before: dict[str, object] | None) -> Template:
    template.full_clean()
    template.save()
    if before is None:
        audit.log(by, audit.Area.COMPLIANCE, "template_created", f"Vorlage „{template.name}“ angelegt")
        return template
    after = audit.snapshot(template, TEMPLATE_AUDIT_FIELDS)
    changes = audit.diff(before, after, audit.labels_for(Template, TEMPLATE_AUDIT_FIELDS))
    if changes:
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "template_changed",
            f"Vorlage „{template.name}“ geändert: {', '.join(changes)}",
            changes=changes,
        )
    return template


def add_version(
    template: Template, text: str, requires_renewal: bool, by: User, valid_from: datetime | None = None
) -> TemplateVersion:
    with transaction.atomic():
        last = template.versions.order_by("-number").values_list("number", flat=True).first() or 0
        version = TemplateVersion.objects.create(
            template=template,
            number=last + 1,
            text=text,
            requires_renewal=requires_renewal,
            valid_from=valid_from or timezone.now(),
            created_by_name=by.display_name,
        )
        audit.log(
            by,
            audit.Area.COMPLIANCE,
            "version_added",
            f"Vorlage „{template.name}“: Textversion {version.number} angelegt",
        )
    return version
