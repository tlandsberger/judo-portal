from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from portal.events.services import own_member
from portal.members.models import Member

from . import services
from .trainers import is_trainer

_UNSET = object()


def own_trainer(request: HttpRequest) -> Member | None:
    """Eigenes Mitglied des angemeldeten Benutzers, wenn es Übungsleiter ist; je Anfrage nur einmal ermittelt."""
    cached = getattr(request, "_compliance_trainer", _UNSET)
    if cached is not _UNSET:
        return cached  # type: ignore[return-value]
    user = getattr(request, "user", None)
    member = own_member(user) if user is not None and user.is_authenticated else None
    result = member if member is not None and is_trainer(member) else None
    request._compliance_trainer = result  # type: ignore[attr-defined]
    return result


def compliance(request: HttpRequest) -> dict[str, Any]:
    """Navigation: „Erklärungen und Nachweise“ für Übungsleiter und die Abteilungsleitung."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {
        "can_compliance_self": own_trainer(request) is not None,
        "can_manage_compliance": services.can_manage(user),
    }
