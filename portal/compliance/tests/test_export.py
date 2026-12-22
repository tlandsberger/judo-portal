from __future__ import annotations

from io import BytesIO

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from portal.accounts.models import Role
from portal.compliance import export, services
from portal.compliance.tests.conftest import make_template
from portal.events.tests.conftest import make_trainer
from portal.members.models import MemberLink
from portal.members.tests.conftest import PASSWORD, make_user

pytestmark = pytest.mark.django_db


def test_export_has_header_and_rows():
    trainer = make_trainer()
    member = MemberLink.objects.get(user=trainer).member
    template = make_template("Ehrenkodex")
    services.declare(member, template.current_version, trainer, None)
    make_template("Erste Hilfe", kind="proof")
    sheet = load_workbook(BytesIO(export.overview_xlsx(services.overview_rows()))).active
    header = [c.value for c in sheet[1]]
    assert header[:3] == ["Nachname", "Vorname", "Benutzer"]
    assert "Ehrenkodex" in header and "Erste Hilfe" in header
    row = {h: c.value for h, c in zip(header, sheet[2], strict=True)}
    assert row["Nachname"] == "Trainer"
    assert row["Ehrenkodex"].startswith("in Ordnung, ")
    assert row["Erste Hilfe"] == "fehlt"


def test_export_view_returns_xlsx(client):
    head = make_user("leitung@example.org", Role.DEPARTMENT_HEAD)
    assert client.login(email=head.email, password=PASSWORD)
    response = client.get(reverse("compliance_export"))
    assert response.status_code == 200
    assert response["Content-Type"] == export.CONTENT_TYPE
    assert "erklaerungen-und-nachweise.xlsx" in response["Content-Disposition"]
