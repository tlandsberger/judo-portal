from __future__ import annotations

import pytest

from portal.accounts.models import Role
from portal.compliance import services
from portal.compliance.forms import TemplateForm, VersionForm
from portal.compliance.models import Attachment, Kind, Marker, Template
from portal.compliance.tests.conftest import make_template
from portal.core.audit import AuditEntry
from portal.members.tests.conftest import make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def head():
    return make_user("leitung@example.org", Role.DEPARTMENT_HEAD)


def test_can_manage(head):
    assert services.can_manage(head)
    assert services.can_manage(make_user("admin@example.org", Role.ADMIN))
    assert not services.can_manage(make_user("ul@example.org", Role.TRAINER))


def test_add_version_increments_number(head):
    template = make_template()
    version = services.add_version(template, "Neuer Text", True, head)
    assert version.number == 2
    assert version.requires_renewal
    assert version.created_by_name == head.display_name
    assert AuditEntry.objects.filter(action="version_added").exists()


def test_save_template_audited_with_diff(head):
    template = make_template()
    before = services.template_snapshot(template)
    template.name = "Anders"
    services.save_template(template, head, before)
    entry = AuditEntry.objects.get(action="template_changed")
    assert entry.changes["Name"] == ["Testvorlage", "Anders"]


def test_save_new_template_logs_created(head):
    template = Template(kind=Kind.DECLARATION, name="Neu")
    services.save_template(template, head, None)
    assert template.pk
    assert AuditEntry.objects.filter(action="template_created").exists()


def test_template_form_cannot_enable_attachment_for_police_certificate():
    form = TemplateForm(
        {
            "name": "Führungszeugnis",
            "marker": Marker.POLICE_CERTIFICATE,
            "attachment": Attachment.ALLOWED,
            "reviewer_role": Role.DEPARTMENT_HEAD,
            "remind_weeks": 8,
            "position": 0,
        },
        kind=Kind.PROOF,
    )
    assert form.fields["attachment"].disabled
    assert form.is_valid(), form.errors
    assert form.save().attachment == Attachment.FORBIDDEN


def test_form_marker_choices_match_kind():
    form = TemplateForm(kind=Kind.DECLARATION)
    assert [v for v, _ in form.fields["marker"].choices] == ["", Marker.TRAINER_ALLOWANCE]
    assert "four_eyes" not in form.fields


def test_four_eyes_warning_with_single_reviewer(head):
    data = {
        "name": "N",
        "reviewer_role": Role.DEPARTMENT_HEAD,
        "four_eyes": "on",
        "attachment": Attachment.ALLOWED,
        "remind_weeks": 8,
        "position": 0,
    }
    form = TemplateForm(data, kind=Kind.PROOF)
    assert form.is_valid(), form.errors
    assert form.warnings
    make_user("leitung2@example.org", Role.DEPARTMENT_HEAD)
    form = TemplateForm(data, kind=Kind.PROOF)
    form.is_valid()
    assert form.warnings == []


def test_version_form():
    assert VersionForm({"text": "x"}).is_valid()
    assert not VersionForm({"text": ""}).is_valid()
