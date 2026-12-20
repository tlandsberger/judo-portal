from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from portal.compliance.files import proof_path
from portal.compliance.models import Attachment, Kind, Marker, Template, TemplateVersion

from .conftest import make_template

pytestmark = pytest.mark.django_db


def test_police_certificate_forces_forbidden_attachment() -> None:
    template = Template.objects.create(
        name="FZ", kind=Kind.PROOF, marker=Marker.POLICE_CERTIFICATE, attachment=Attachment.ALLOWED
    )
    template.refresh_from_db()
    assert template.attachment == "forbidden"


def test_police_certificate_clean_rejects_attachment() -> None:
    template = Template(name="FZ", kind=Kind.PROOF, marker=Marker.POLICE_CERTIFICATE, attachment=Attachment.ALLOWED)
    with pytest.raises(ValidationError):
        template.full_clean()


def test_marker_must_match_kind() -> None:
    template = Template(name="X", kind=Kind.PROOF, marker=Marker.TRAINER_ALLOWANCE)
    with pytest.raises(ValidationError):
        template.full_clean()


def test_one_active_template_per_marker() -> None:
    make_template("A", Kind.DECLARATION, marker=Marker.TRAINER_ALLOWANCE)
    second = Template(name="B", kind=Kind.DECLARATION, marker=Marker.TRAINER_ALLOWANCE, is_active=True)
    with pytest.raises(ValidationError):
        second.full_clean()
    Template(name="C", kind=Kind.DECLARATION, marker=Marker.TRAINER_ALLOWANCE, is_active=False).full_clean()


def test_current_version_ignores_future() -> None:
    template = make_template()
    TemplateVersion.objects.create(
        template=template, number=2, text="neu", valid_from=timezone.now() + timedelta(days=1)
    )
    assert template.current_version.number == 1


def test_seed_templates_inactive() -> None:
    templates = Template.objects.all()
    assert {t.name for t in templates} == {
        "Erklärung zur Übungsleiterpauschale",
        "Ehrenkodex / Selbstverpflichtung",
        "Erweitertes Führungszeugnis",
        "Erste-Hilfe-Kurs",
        "Trainerlizenz",
    }
    assert not any(t.is_active for t in templates)
    for template in templates:
        version = template.versions.get()
        assert version.number == 1 and "Platzhalter" in version.text


def test_proof_path_uses_member_and_random_name() -> None:
    class Dummy:
        member_id = 7

    path = proof_path(Dummy(), "Zeugnis.PDF")
    assert path.startswith("nachweise/7/") and path.endswith(".pdf")
    assert path != proof_path(Dummy(), "Zeugnis.PDF")
