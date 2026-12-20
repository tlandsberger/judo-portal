from __future__ import annotations

import pytest

from portal.compliance.models import Attachment, Kind, Marker, Template, TemplateVersion
from portal.members.tests.conftest import make_member, make_user

__all__ = ["make_member", "make_template", "make_user"]


def make_template(name: str = "Testvorlage", kind: str = Kind.DECLARATION, **extra: object) -> Template:
    """Aktive Vorlage mit Version 1 (ohne Merkmal, Anhang nach Wunsch)."""
    extra.setdefault("is_active", True)
    template = Template.objects.create(name=name, kind=kind, **extra)
    TemplateVersion.objects.create(template=template, number=1, text="Text")
    return template


__all__ += ["Attachment", "Marker"]


@pytest.fixture(autouse=True)
def _reset_remind_day():
    from portal.compliance import notices

    notices._last_run.clear()
