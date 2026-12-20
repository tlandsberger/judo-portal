"""Einträge in die Hooks von ``events`` und ``billing`` (die beiden Apps kennen ``compliance`` nicht)."""

from __future__ import annotations

from datetime import date

from django.utils import timezone

from portal.billing import services as billing
from portal.events import services as events
from portal.members.models import Member

from .models import Cycle, Marker, Proof, ProofStatus, Statement, Template


def _active(marker: str) -> Template | None:
    template = Template.objects.filter(is_active=True, marker=marker).first()
    return template if template is not None and template.current_version is not None else None


def missing_police_certificate(member: Member) -> str | None:
    template = _active(Marker.POLICE_CERTIFICATE)
    if template is None:
        return None
    today = timezone.localdate()
    valid = (
        Proof.objects.filter(template=template, member=member, status=ProofStatus.CONFIRMED)
        .exclude(valid_until__lt=today)
        .exists()
    )
    return None if valid else f"Für {member.first_name} liegt kein gültiges Führungszeugnis vor."


def missing_allowance(member: Member, month: date) -> str | None:
    template = _active(Marker.TRAINER_ALLOWANCE)
    if template is None:
        return None
    statements = Statement.objects.filter(template=template, member=member)
    done = statements.filter(year=month.year).exists() if template.cycle == Cycle.YEARLY else statements.exists()
    return None if done else f"Deine Erklärung zur Übungsleiterpauschale für {month.year} fehlt noch."


def register_all() -> None:
    events.register_team_notice(missing_police_certificate)
    billing.register_submit_notice(missing_allowance)
