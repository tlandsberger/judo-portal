from __future__ import annotations

from typing import Any

from django import template

from portal.events.services import own_member

from .. import services
from ..context_processors import own_trainer
from ..trainers import is_trainer

register = template.Library()


@register.simple_tag(takes_context=True)
def open_requirements(context: Any, user: Any) -> list[services.Requirement]:
    """Für die Startseite: offene Erklärungen und Nachweise des eigenen Mitglieds (nur Übungsleiter)."""
    if not user.is_authenticated:
        return []
    request = context.get("request")
    if request is not None and getattr(request, "user", None) == user:
        member = own_trainer(request)
    else:
        member = own_member(user)
        if member is not None and not is_trainer(member):
            member = None
    if member is None:
        return []
    rows = services.requirements(member, check_trainer=False)
    return [row for row in rows if row.state in services.OPEN_STATES]
