"""Aufbewahrungsfristen für Erklärungen und Nachweise (ADR 0037); jede Löschung steht ohne Inhalte im Protokoll."""

from __future__ import annotations

from datetime import date

from django.utils import timezone

from portal.core import audit

from . import trainers
from .models import Marker, Proof, ProofStatus, Statement, TrainerActivity

POLICE_MONTHS = 3
ALLOWANCE_YEARS = 10
OTHER_YEARS = 3


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = index // 12, index % 12 + 1
    for last in (31, 30, 29, 28):
        try:
            return date(year, month, min(day.day, last))
        except ValueError:
            continue
    raise ValueError(day)


def _ended() -> dict[int, date]:
    return {a.member_id: a.ended_on for a in TrainerActivity.objects.filter(ended_on__isnull=False) if a.ended_on}


def _log(summary: str, member: object) -> None:
    audit.log(None, audit.Area.COMPLIANCE, "retention_deleted", summary, member=member)


def _delete_police_proofs(today: date, ended: dict[int, date]) -> None:
    for proof in Proof.objects.filter(template__marker=Marker.POLICE_CERTIFICATE).select_related("member"):
        end = ended.get(proof.member_id)
        if end is not None and add_months(end, POLICE_MONTHS) <= today:
            member = proof.member
            proof.delete()
            _log("Führungszeugnis-Vermerk nach Ende der Tätigkeit gelöscht", member)


def _delete_statements(today: date, ended: dict[int, date]) -> None:
    for statement in Statement.objects.select_related("template", "member"):
        if statement.template.marker == Marker.TRAINER_ALLOWANCE:
            year = statement.year or timezone.localtime(statement.given_at).year
            due = year + ALLOWANCE_YEARS < today.year
            what = "Erklärung zur Übungsleiterpauschale nach zehn Jahren gelöscht"
        else:
            end = ended.get(statement.member_id)
            due = end is not None and add_months(end, 12 * OTHER_YEARS) <= today
            what = "Erklärung drei Jahre nach Ende der Tätigkeit gelöscht"
        if due:
            member = statement.member
            statement.delete()
            _log(what, member)


def _reference_date(proof: Proof) -> date | None:
    """Ende der Gültigkeit bzw. Tag des letzten Prüfschritts, an dem die Frist beginnt."""
    if proof.status == ProofStatus.REJECTED:
        review = proof.reviews.order_by("-at").first()
        moment = review.at if review else proof.submitted_at
        return timezone.localtime(moment).date()
    if proof.status == ProofStatus.CONFIRMED and proof.valid_until is not None:
        return proof.valid_until
    return None


def _delete_old_proofs(today: date, ended: dict[int, date]) -> None:
    """Abgelaufene oder ersetzte Nachweise nach drei Jahren; alles andere drei Jahre nach Ende der Tätigkeit."""
    proofs = Proof.objects.exclude(template__marker=Marker.POLICE_CERTIFICATE).select_related("member")
    for proof in proofs:
        end = ended.get(proof.member_id)
        trainer_gone = end is not None and add_months(end, 12 * OTHER_YEARS) <= today
        ref = _reference_date(proof)
        if ref is None:
            # Unbefristet oder noch in Prüfung: Die Frist beginnt mit dem Ende der Tätigkeit.
            due = trainer_gone
        elif add_months(ref, 12 * OTHER_YEARS) > today:
            due = False
        else:
            newer = Proof.objects.filter(
                member_id=proof.member_id, template_id=proof.template_id, submitted_at__gt=proof.submitted_at
            ).exists()
            due = newer or trainer_gone
        if due:
            member = proof.member
            proof.delete()
            _log("Nachweis nach Ablauf der Aufbewahrungsfrist gelöscht", member)


def run(today: date | None = None) -> None:
    today = today or timezone.localdate()
    trainers.update_activity(today)
    ended = _ended()
    _delete_police_proofs(today, ended)
    _delete_statements(today, ended)
    _delete_old_proofs(today, ended)


def run_daily() -> None:
    run()
