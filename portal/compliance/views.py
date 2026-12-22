"""Seiten für Übungsleiter und Abteilungsleitung: Stand, Abgaben, Prüfung, Vorlagen, Export (ADR 0037)."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from portal.accounts.models import Role, User
from portal.accounts.permissions import role_required
from portal.billing import services as billing
from portal.core import audit
from portal.members.models import Member

from . import export, files, services
from .context_processors import own_trainer
from .forms import DeclareForm, ProofForm, RecordCertificateForm, ReviewForm, TemplateForm, VersionForm
from .models import Kind, Marker, Proof, Statement, Template, TemplateVersion
from .services import ComplianceError


def _user(request: HttpRequest) -> User:
    return request.user  # type: ignore[return-value]


def _own_trainer(request: HttpRequest) -> Member:
    member = own_trainer(request)
    if member is None:
        raise PermissionDenied
    return member


@login_required
def compliance_mine(request: HttpRequest) -> HttpResponse:
    member = _own_trainer(request)
    statements = Statement.objects.filter(member=member).select_related("template", "version")
    proofs = Proof.objects.filter(member=member).select_related("template").prefetch_related("reviews")
    history = sorted(
        [("statement", s, s.given_at) for s in statements] + [("proof", p, p.submitted_at) for p in proofs],
        key=lambda row: row[2],
        reverse=True,
    )
    rows = services.requirements(member, check_trainer=False)
    year = timezone.localdate().year
    allowance = {"total": billing.year_total(member, year), "limit": settings.TRAINER_ALLOWANCE_LIMIT, "year": year}
    return render(request, "compliance/mine.html", {"rows": rows, "history": history, "allowance": allowance})


@login_required
def compliance_declare(request: HttpRequest, template_pk: int, year: int | None = None) -> HttpResponse:
    member = _own_trainer(request)
    template = get_object_or_404(Template, pk=template_pk, is_active=True, kind=Kind.DECLARATION)
    version = template.current_version
    if version is None:
        raise Http404
    shown: TemplateVersion
    if request.method == "POST":
        form = DeclareForm(request.POST)
        if form.is_valid():
            posted = template.versions.filter(pk=form.cleaned_data["version"], valid_from__lte=timezone.now()).first()
            if posted is None:
                raise Http404
            try:
                services.declare(member, posted, _user(request), year)
            except ComplianceError as error:
                messages.error(request, str(error))
            else:
                messages.success(request, f"Danke, deine Erklärung „{template.name}“ ist gespeichert.")
                return redirect("compliance_mine")
            shown = posted
        else:
            candidate = template.versions.filter(
                pk=request.POST.get("version") or 0, valid_from__lte=timezone.now()
            ).first()
            shown = candidate or version
    else:
        form = DeclareForm(initial={"version": version.pk})
        shown = version
    return render(
        request, "compliance/declare.html", {"template": template, "version": shown, "year": year, "form": form}
    )


@login_required
def compliance_proof_submit(request: HttpRequest, template_pk: int) -> HttpResponse:
    member = _own_trainer(request)
    template = get_object_or_404(Template, pk=template_pk, is_active=True, kind=Kind.PROOF)
    if template.current_version is None:
        raise Http404
    police = template.marker == Marker.POLICE_CERTIFICATE
    if police:
        if request.method == "POST":
            try:
                services.announce(member, template, _user(request))
            except ComplianceError as error:
                messages.error(request, str(error))
            else:
                messages.success(
                    request, "Danke, die Abteilungsleitung sieht dein Führungszeugnis bei Gelegenheit ein."
                )
                return redirect("compliance_mine")
        return render(request, "compliance/proof_submit.html", {"template": template, "police": True, "form": None})
    if request.method == "POST":
        form = ProofForm(request.POST, request.FILES, template=template)
        if form.is_valid():
            data = form.cleaned_data
            try:
                services.submit_proof(
                    member,
                    template,
                    _user(request),
                    issued_on=data["issued_on"],
                    valid_until=data.get("valid_until"),
                    upload=data.get("upload"),
                    note=data.get("note", ""),
                )
            except ComplianceError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Danke, dein Nachweis „{template.name}“ ist eingereicht.")
                return redirect("compliance_mine")
    else:
        form = ProofForm(template=template)
    return render(request, "compliance/proof_submit.html", {"template": template, "police": False, "form": form})


@login_required
def compliance_file(request: HttpRequest, proof_pk: int) -> HttpResponseBase:
    proof = get_object_or_404(Proof.objects.select_related("template", "member"), pk=proof_pk)
    if not services.can_see_file(_user(request), proof):
        raise PermissionDenied
    if not proof.file:
        raise Http404
    audit.log(
        request.user,
        audit.Area.COMPLIANCE,
        "file_viewed",
        f"Anhang zum Nachweis „{proof.template.name}“ angesehen",
        member=proof.member,
    )
    return files.response(proof)


# Abteilungsleitung (ADR 0037)

MANAGE = (Role.DEPARTMENT_HEAD, Role.ADMIN)


def _matrix(rows: list[tuple[Member, User | None, list[services.Requirement]]]) -> list[dict[str, object]]:
    return [
        {
            "member": member,
            "user": user,
            "requirements": requirements,
            "open": any(r.state in services.OPEN_STATES for r in requirements),
        }
        for member, user, requirements in rows
    ]


def _columns(
    rows: list[tuple[Member, User | None, list[services.Requirement]]],
) -> list[tuple[int, int | None, str, str]]:
    """Spalten der Übersicht als (Vorlage-ID, Jahr, Beschriftung, sichtbare Kurzform), sortiert wie die Vorlagen."""
    seen: dict[tuple[int, int | None], str] = {}
    for _member, _user, requirements in rows:
        for requirement in requirements:
            key = (requirement.template.pk, requirement.year)
            if key not in seen:
                seen[key] = (
                    f"{requirement.template.name} {requirement.year}" if requirement.year else requirement.template.name
                )
    columns = [(pk, year, label) for (pk, year), label in seen.items()]
    # Folgejahr derselben Vorlage direkt daneben: nur die Jahreszahl, damit die Tabelle schmal bleibt
    return [
        (pk, year, label, str(year) if index and year and columns[index - 1][0] == pk else label)
        for index, (pk, year, label) in enumerate(columns)
    ]


@role_required(*MANAGE)
def compliance_overview(request: HttpRequest) -> HttpResponse:
    only_open = request.GET.get("offen") == "1"
    rows = services.overview_rows()
    columns = _columns(rows)
    police = Template.objects.filter(marker=Marker.POLICE_CERTIFICATE, is_active=True).first()
    police_pk = police.pk if police else None
    table = []
    for entry in _matrix(rows):
        if only_open and not entry["open"]:
            continue
        by_key = {(r.template.pk, r.year): r for r in entry["requirements"]}  # type: ignore[attr-defined]
        cells = []
        for pk, year, _label, _short in columns:
            row = by_key.get((pk, year))
            cells.append((row, export.state_date(row) if row else "", pk == police_pk))
        table.append({**entry, "cells": cells})
    pending = Proof.objects.filter(status__in=services.REVIEWABLE).count()
    member = own_trainer(request)
    return render(
        request,
        "compliance/overview.html",
        {
            "table": table,
            "columns": columns,
            "only_open": only_open,
            "pending": pending,
            "own_trainer": member is not None,
            "own_member_pk": member.pk if member is not None else None,
        },
    )


@role_required(*MANAGE)
def compliance_export(request: HttpRequest) -> HttpResponse:
    audit.log(request.user, audit.Area.COMPLIANCE, "export", "Übersicht der Erklärungen und Nachweise exportiert")
    response = HttpResponse(export.overview_xlsx(services.overview_rows()), content_type=export.CONTENT_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{export.FILENAME}"'
    response["Cache-Control"] = "no-store"
    return response


@role_required(*MANAGE)
def compliance_reviews(request: HttpRequest) -> HttpResponse:
    proofs = (
        Proof.objects.filter(status__in=services.REVIEWABLE)
        .select_related("template", "member")
        .prefetch_related("reviews")
        .order_by("submitted_at")
    )
    user = _user(request)
    rows = [(proof, services.can_review(user, proof)) for proof in proofs]
    return render(request, "compliance/review_list.html", {"rows": rows})


@role_required(*MANAGE)
def compliance_review(request: HttpRequest, pk: int) -> HttpResponse:
    proof = get_object_or_404(Proof.objects.select_related("template", "member"), pk=pk)
    user = _user(request)
    if not services.can_review(user, proof):
        raise PermissionDenied
    if proof.status not in services.REVIEWABLE:
        messages.info(request, "Dieser Nachweis wird nicht mehr geprüft.")
        return redirect("compliance_reviews")
    police = proof.template.marker == Marker.POLICE_CERTIFICATE
    if request.method == "POST":
        form = ReviewForm(request.POST, police=police)
        if form.is_valid():
            data = form.cleaned_data
            try:
                services.review(
                    proof,
                    user,
                    approved=data["decision"] == "approve",
                    reason=data.get("reason", ""),
                    issued_on=data.get("issued_on"),
                )
            except ComplianceError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Danke, deine Prüfung ist gespeichert.")
                return redirect("compliance_reviews")
    else:
        form = ReviewForm(police=police, initial={"issued_on": proof.issued_on} if police else None)
    first_reviews = proof.reviews.filter(approved=True)
    return render(
        request,
        "compliance/review.html",
        {"proof": proof, "form": form, "police": police, "first_reviews": first_reviews},
    )


@role_required(*MANAGE)
def compliance_record_certificate(request: HttpRequest, member_pk: int) -> HttpResponse:
    member = get_object_or_404(Member, pk=member_pk)
    if not Template.objects.filter(marker=Marker.POLICE_CERTIFICATE, is_active=True).exists():
        raise Http404
    if request.method == "POST":
        form = RecordCertificateForm(request.POST)
        if form.is_valid():
            try:
                services.record_police_certificate(member, _user(request), form.cleaned_data["issued_on"])
            except ComplianceError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Das Führungszeugnis von {member} ist erfasst.")
                return redirect("compliance_overview")
    else:
        form = RecordCertificateForm()
    return render(request, "compliance/record_certificate.html", {"member": member, "form": form})


@role_required(*MANAGE)
def compliance_templates(request: HttpRequest) -> HttpResponse:
    templates = Template.objects.exclude(kind=Kind.CONSENT)
    return render(
        request,
        "compliance/templates.html",
        {
            "declarations": [t for t in templates if t.kind == Kind.DECLARATION],
            "proofs": [t for t in templates if t.kind == Kind.PROOF],
        },
    )


def _template_form(request: HttpRequest, template: Template | None, kind: str) -> HttpResponse:
    user = _user(request)
    before = services.template_snapshot(template) if template is not None else None
    if request.method == "POST":
        form = TemplateForm(request.POST, instance=template, kind=kind)
        if form.is_valid():
            saved = form.save(commit=False)
            try:
                services.save_template(saved, user, before)
            except ValidationError as error:
                for field, messages_ in error.message_dict.items():
                    form.add_error(field if field in form.fields else None, messages_)
            else:
                messages.success(request, f"Die Vorlage „{saved.name}“ ist gespeichert.")
                if not form.warnings:
                    return redirect("compliance_template_edit", saved.pk)
                # Hinweise gehen bei einer Weiterleitung verloren: Seite der gespeicherten Vorlage direkt zeigen.
                warnings = form.warnings
                template = saved
                form = TemplateForm(instance=saved)
                form.warnings = warnings
    else:
        form = TemplateForm(instance=template, kind=kind)
    return render(
        request,
        "compliance/template_form.html",
        {
            "form": form,
            "template": template,
            "kind": kind,
            "versions": template.versions.all() if template is not None else [],
        },
    )


@role_required(*MANAGE)
def compliance_template_add(request: HttpRequest, kind: str) -> HttpResponse:
    if kind not in (Kind.DECLARATION, Kind.PROOF):
        raise Http404
    return _template_form(request, None, kind)


@role_required(*MANAGE)
def compliance_template_edit(request: HttpRequest, pk: int) -> HttpResponse:
    template = get_object_or_404(Template, pk=pk)
    if template.kind == Kind.CONSENT:
        raise Http404
    return _template_form(request, template, template.kind)


@role_required(*MANAGE)
def compliance_template_version(request: HttpRequest, pk: int) -> HttpResponse:
    template = get_object_or_404(Template, pk=pk)
    if template.kind == Kind.CONSENT:
        raise Http404
    if request.method == "POST":
        form = VersionForm(request.POST)
        if form.is_valid():
            version = services.add_version(
                template, form.cleaned_data["text"], form.cleaned_data["requires_renewal"], _user(request)
            )
            messages.success(request, f"Textversion {version.number} ist angelegt.")
            return redirect("compliance_template_edit", template.pk)
    else:
        latest = template.versions.order_by("-number").first()
        form = VersionForm(initial={"text": latest.text if latest else ""})
    return render(request, "compliance/version_form.html", {"template": template, "form": form})
