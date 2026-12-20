from __future__ import annotations

from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from portal.accounts.models import Role
from portal.compliance import services
from portal.compliance.models import Marker, Proof, ProofStatus, Statement, TemplateVersion
from portal.compliance.tests.conftest import make_template
from portal.events.tests.conftest import make_trainer
from portal.members.models import MemberLink
from portal.members.tests.conftest import PASSWORD, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def trainer():
    return make_trainer()


@pytest.fixture
def member(trainer):
    return MemberLink.objects.get(user=trainer).member


def login(client, user):
    assert client.login(email=user.email, password=PASSWORD)


def test_mine_lists_requirements(client, trainer):
    make_template("Ehrenkodex")
    login(client, trainer)
    response = client.get(reverse("compliance_mine"))
    assert response.status_code == 200
    assert "Ehrenkodex" in response.content.decode()
    assert "Erklären" in response.content.decode()


def test_mine_forbidden_for_non_trainer(client):
    parent = make_user("eltern@example.org", Role.PARENT) if hasattr(Role, "PARENT") else make_user("x@example.org")
    login(client, parent)
    assert client.get(reverse("compliance_mine")).status_code == 403


def test_declare_post_uses_posted_version(client, trainer, member):
    template = make_template("Ehrenkodex")
    old = template.versions.get()
    TemplateVersion.objects.create(template=template, number=2, text="Neu")
    login(client, trainer)
    url = reverse("compliance_declare", args=[template.pk])
    assert client.get(url).status_code == 200
    response = client.post(url, {"version": old.pk, "confirm": "on"})
    assert response.status_code == 302
    assert Statement.objects.get(member=member).version == old


def test_declare_rejects_foreign_or_future_version(client, trainer, member):
    from datetime import timedelta

    from django.utils import timezone

    template = make_template("Ehrenkodex")
    other = make_template("Andere")
    future = TemplateVersion.objects.create(
        template=template, number=2, text="Später", valid_from=timezone.now() + timedelta(days=5)
    )
    login(client, trainer)
    url = reverse("compliance_declare", args=[template.pk])
    assert client.post(url, {"version": other.versions.get().pk, "confirm": "on"}).status_code == 404
    assert client.post(url, {"version": future.pk, "confirm": "on"}).status_code == 404
    assert not Statement.objects.exists()


def test_declare_requires_confirm(client, trainer, member):
    template = make_template("Ehrenkodex")
    login(client, trainer)
    url = reverse("compliance_declare", args=[template.pk])
    response = client.post(url, {"version": template.versions.get().pk})
    assert response.status_code == 200
    assert not Statement.objects.exists()


def test_proof_submit_with_upload(client, trainer, member):
    template = make_template("Erste Hilfe", kind="proof", attachment="required", valid_years=2)
    login(client, trainer)
    url = reverse("compliance_proof_submit", args=[template.pk])
    upload = SimpleUploadedFile("kurs.pdf", b"x" * 50, content_type="application/pdf")
    response = client.post(url, {"issued_on": "2025-03-01", "upload": upload})
    assert response.status_code == 302
    proof = Proof.objects.get(member=member)
    assert proof.file and proof.valid_until == date(2027, 3, 1)


def test_police_certificate_announce(client, trainer, member):
    template = make_template("Führungszeugnis", kind="proof", marker=Marker.POLICE_CERTIFICATE)
    login(client, trainer)
    url = reverse("compliance_proof_submit", args=[template.pk])
    assert "Liegt vor, bitte einsehen" in client.get(url).content.decode()
    assert client.post(url).status_code == 302
    assert Proof.objects.get(member=member).status == ProofStatus.ANNOUNCED


def _proof_with_file(member, trainer):
    template = make_template("Erste Hilfe", kind="proof", attachment="allowed", valid_years=2)
    upload = SimpleUploadedFile("kurs.pdf", b"x" * 50, content_type="application/pdf")
    return services.submit_proof(member, template, trainer, issued_on=date(2025, 3, 1), upload=upload)


def test_file_forbidden_for_other_trainer(client, trainer, member):
    proof = _proof_with_file(member, trainer)
    other = make_trainer("bernd@example.org", "Bernd")
    login(client, other)
    assert client.get(reverse("compliance_file", args=[proof.pk])).status_code == 403
    login(client, trainer)
    assert client.get(reverse("compliance_file", args=[proof.pk])).status_code == 200


def test_file_404_after_delete(client, trainer, member):
    proof = _proof_with_file(member, trainer)
    from portal.compliance import files

    files.remove(proof)
    login(client, trainer)
    assert client.get(reverse("compliance_file", args=[proof.pk])).status_code == 404


def test_home_shows_open_card(client, trainer):
    make_template("Ehrenkodex")
    login(client, trainer)
    content = client.get(reverse("home")).content.decode()
    assert "Offene Erklärungen und Nachweise" in content
    assert "Ehrenkodex" in content


def test_home_without_open_has_no_card(client, trainer):
    login(client, trainer)
    assert "Offene Erklärungen und Nachweise" not in client.get(reverse("home")).content.decode()


def test_navigation_item_for_trainer(client, trainer):
    login(client, trainer)
    assert reverse("compliance_mine") in client.get(reverse("home")).content.decode()


def _home_queries(client):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as ctx:
        assert client.get(reverse("home")).status_code == 200
    return len(ctx.captured_queries)


def test_home_query_count_independent_of_trainer_count(client, trainer):
    make_template("Ehrenkodex")
    login(client, trainer)
    _home_queries(client)  # Sitzung und Caches aufwärmen
    before = _home_queries(client)
    for i in range(10):
        make_trainer(f"t{i}@example.org", f"Trainer{i}")
    assert _home_queries(client) == before
