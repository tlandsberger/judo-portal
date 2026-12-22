from __future__ import annotations

from datetime import date

import pytest
from django.urls import reverse

from portal.accounts.models import Role
from portal.compliance import services
from portal.compliance.models import Marker, Proof, ProofReview, ProofStatus, Template
from portal.compliance.tests.conftest import make_member, make_template
from portal.events.models import Participation
from portal.events.tests.conftest import make_occurrence, make_trainer, role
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


@pytest.fixture
def head():
    return make_user("leitung@example.org", Role.DEPARTMENT_HEAD)


def login(client, user):
    assert client.login(email=user.email, password=PASSWORD)


def _police(**extra):
    return make_template("Führungszeugnis", kind="proof", marker=Marker.POLICE_CERTIFICATE, valid_years=5, **extra)


def test_overview_marks_member_without_user(client, head):
    make_template("Ehrenkodex")
    unlinked = make_member("Bea", "Ohnekonto")
    Participation.objects.create(occurrence=make_occurrence(in_days=-5), member=unlinked, role=role("Trainer"))
    login(client, head)
    response = client.get(reverse("compliance_overview"))
    assert response.status_code == 200
    content = response.content.decode()
    assert "Bea Ohnekonto" in content
    assert "kein Benutzer verknüpft" in content


def test_overview_forbidden_for_trainer(client, trainer):
    login(client, trainer)
    assert client.get(reverse("compliance_overview")).status_code == 403
    assert client.get(reverse("compliance_export")).status_code == 403
    assert client.get(reverse("compliance_templates")).status_code == 403


def test_overview_filter_open_hides_complete_rows(client, head, trainer, member):
    template = make_template("Ehrenkodex")
    services.declare(member, template.current_version, trainer, None)
    login(client, head)
    assert "Anna Trainer" in client.get(reverse("compliance_overview")).content.decode()
    assert "Anna Trainer" not in client.get(reverse("compliance_overview") + "?offen=1").content.decode()


def _announced(trainer, member, **extra):
    template = _police(**extra)
    return services.announce(member, template, trainer)


def test_review_post_by_submitter_forbidden(client, trainer, member):
    proof = _announced(trainer, member)
    trainer.set_roles([Role.TRAINER, Role.DEPARTMENT_HEAD])
    login(client, trainer)
    url = reverse("compliance_review", args=[proof.pk])
    assert client.get(url).status_code == 403
    response = client.post(url, {"decision": "approve", "issued_on": "2026-01-01", "confirm": "on"})
    assert response.status_code == 403
    proof.refresh_from_db()
    assert proof.status == ProofStatus.ANNOUNCED


def test_review_approve_police_certificate(client, head, trainer, member):
    proof = _announced(trainer, member)
    login(client, head)
    url = reverse("compliance_review", args=[proof.pk])
    assert "Original eingesehen" in client.get(url).content.decode()
    response = client.post(url, {"decision": "approve", "issued_on": "2026-01-01", "confirm": "on"})
    assert response.status_code == 302
    proof.refresh_from_db()
    assert proof.status == ProofStatus.CONFIRMED
    assert proof.issued_on == date(2026, 1, 1)


def test_review_police_requires_confirmation(client, head, trainer, member):
    proof = _announced(trainer, member)
    login(client, head)
    response = client.post(
        reverse("compliance_review", args=[proof.pk]), {"decision": "approve", "issued_on": "2026-01-01"}
    )
    assert response.status_code == 200
    proof.refresh_from_db()
    assert proof.status == ProofStatus.ANNOUNCED


def _submitted(trainer, member):
    template = make_template("Erste Hilfe", kind="proof", valid_years=2)
    return services.submit_proof(member, template, trainer, issued_on=date(2026, 1, 1))


def test_review_reject_without_reason_shows_error(client, head, trainer, member):
    proof = _submitted(trainer, member)
    login(client, head)
    response = client.post(reverse("compliance_review", args=[proof.pk]), {"decision": "reject", "reason": " "})
    assert response.status_code == 200
    assert "Grund" in response.content.decode()
    proof.refresh_from_db()
    assert proof.status == ProofStatus.SUBMITTED


def test_review_reject_with_reason_shown_to_trainer(client, head, trainer, member):
    proof = _submitted(trainer, member)
    login(client, head)
    client.post(reverse("compliance_review", args=[proof.pk]), {"decision": "reject", "reason": "Unleserlich"})
    row = services.requirements(member)[0]
    assert row.state == "rejected"
    assert row.rejection == "Unleserlich"


def test_review_police_has_no_reason_field(client, head, trainer, member):
    proof = _announced(trainer, member)
    login(client, head)
    url = reverse("compliance_review", args=[proof.pk])
    content = client.get(url).content.decode()
    assert "Nicht bestätigen" in content
    assert "Grund der Ablehnung" not in content
    assert 'name="reason"' not in content
    response = client.post(url, {"decision": "reject", "reason": "Eintrag vorhanden"})
    assert response.status_code == 302
    assert not Proof.objects.filter(pk=proof.pk).exists()
    assert not ProofReview.objects.filter(reason__contains="Eintrag").exists()


def test_four_eyes_second_review_prefilled_with_issued_on(client, trainer, member):
    first = make_user("eins@example.org", Role.DEPARTMENT_HEAD)
    second = make_user("zwei@example.org", Role.DEPARTMENT_HEAD)
    proof = _announced(trainer, member, four_eyes=True)
    services.review(proof, first, approved=True, issued_on=date(2026, 2, 3))
    login(client, second)
    content = client.get(reverse("compliance_review", args=[proof.pk])).content.decode()
    assert 'value="2026-02-03"' in content
    login(client, first)
    assert client.get(reverse("compliance_review", args=[proof.pk])).status_code == 403
    assert ProofReview.objects.filter(proof=proof).count() == 1


def test_review_list_shows_open_proofs(client, head, trainer, member):
    _announced(trainer, member)
    login(client, head)
    content = client.get(reverse("compliance_reviews")).content.decode()
    assert "Führungszeugnis" in content
    assert "Anna Trainer" in content


def test_record_certificate_for_member_without_user(client, head):
    _police()
    unlinked = make_member("Cem", "Ohnekonto")
    login(client, head)
    url = reverse("compliance_record_certificate", args=[unlinked.pk])
    assert client.get(url).status_code == 200
    response = client.post(url, {"issued_on": "2026-03-01", "confirm": "on"})
    assert response.status_code == 302
    proof = Proof.objects.get(member=unlinked)
    assert proof.status == ProofStatus.CONFIRMED
    assert proof.issued_on == date(2026, 3, 1)


def test_record_certificate_forbidden_for_trainer(client, trainer, member):
    _police()
    login(client, trainer)
    assert client.post(reverse("compliance_record_certificate", args=[member.pk]), {}).status_code == 403


def test_template_add_and_version(client, head):
    login(client, head)
    response = client.post(
        reverse("compliance_template_add", args=["declaration"]),
        {"name": "Ehrenkodex", "description": "", "is_active": "on", "position": 0, "cycle": "once", "remind_weeks": 8},
    )
    assert response.status_code == 302
    template = Template.objects.get(name="Ehrenkodex")
    assert template.kind == "declaration"
    response = client.post(
        reverse("compliance_template_version", args=[template.pk]), {"text": "Ich halte mich daran."}
    )
    assert response.status_code == 302
    assert template.versions.get().number == 1
    content = client.get(reverse("compliance_template_edit", args=[template.pk])).content.decode()
    assert "Neue Textversion" in content
    assert "Ehrenkodex" in client.get(reverse("compliance_templates")).content.decode()


def test_template_four_eyes_warning_shown(client, head):
    login(client, head)
    response = client.post(
        reverse("compliance_template_add", args=["proof"]),
        {
            "name": "Erste Hilfe",
            "is_active": "on",
            "position": 0,
            "remind_weeks": 8,
            "attachment": "allowed",
            "reviewer_role": "department_head",
            "four_eyes": "on",
        },
    )
    assert "Vier-Augen" in response.content.decode()


def test_file_forbidden_for_foreign_trainer(client, head, trainer, member):
    other = make_trainer("zweite@example.org", "Zora")
    template = make_template("Erste Hilfe", kind="proof", valid_years=2)
    proof = Proof.objects.create(template=template, member=member, submitted_by=trainer, status=ProofStatus.SUBMITTED)
    login(client, other)
    assert client.get(reverse("compliance_file", args=[proof.pk])).status_code == 403


def test_navigation_points_manager_to_overview_and_trainer_to_mine(client, head, trainer):
    login(client, head)
    assert reverse("compliance_overview") in client.get(reverse("home")).content.decode()
    client.logout()
    login(client, trainer)
    content = client.get(reverse("home")).content.decode()
    assert reverse("compliance_mine") in content
    assert reverse("compliance_overview") not in content


def test_file_download_is_audited(client, head, trainer, member):
    from django.core.files.base import ContentFile

    from portal.core.audit import AuditEntry

    template = make_template("Erste Hilfe", kind="proof", valid_years=2, attachment="allowed")
    proof = Proof(template=template, member=member, submitted_by=trainer, status=ProofStatus.SUBMITTED)
    proof.file.save("kurs.pdf", ContentFile(b"%PDF-1.4 geheim"), save=True)
    login(client, head)
    assert client.get(reverse("compliance_file", args=[proof.pk])).status_code == 200
    entry = AuditEntry.objects.get(action="file_viewed")
    assert entry.area == "compliance"
    assert entry.member_id == member.pk
    assert entry.actor_id == head.pk
    assert "geheim" not in entry.summary and "kurs.pdf" not in entry.summary


def test_overview_hides_record_button_for_own_member(client, trainer, member):
    _police()
    other = MemberLink.objects.get(user=make_trainer("zweite@example.org", "Zora")).member
    trainer.set_roles([Role.TRAINER, Role.DEPARTMENT_HEAD])
    login(client, trainer)
    content = client.get(reverse("compliance_overview")).content.decode()
    assert reverse("compliance_record_certificate", args=[other.pk]) in content
    assert reverse("compliance_record_certificate", args=[member.pk]) not in content


def test_template_version_404_for_consent(client, head):
    template = make_template("Testeinwilligung", kind="consent")
    login(client, head)
    url = reverse("compliance_template_version", args=[template.pk])
    assert client.get(url).status_code == 404
    assert client.post(url, {"text": "Neu"}).status_code == 404
    assert template.versions.count() == 1


def test_overview_query_count_bounded(client, head, django_assert_max_num_queries):
    make_template("Ehrenkodex")
    make_template("Pauschale", cycle="yearly")
    make_template("Erste Hilfe", kind="proof", valid_years=2)
    for i in range(10):
        make_trainer(f"t{i}@example.org", f"Trainer{i}")
    login(client, head)
    with django_assert_max_num_queries(80):
        response = client.get(reverse("compliance_overview"))
    assert response.status_code == 200
    assert "Trainer9" in response.content.decode()


def test_overview_in_december_short_next_year_column_and_record_in_cell(client, head, member, monkeypatch):
    """Folgejahr derselben Erklärung nur mit Jahreszahl (voller Name für Screenreader), „Erfassen“ in der Zelle."""
    from django.utils import timezone

    from portal.compliance.models import Cycle

    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: date(2026, 12, 15))
    make_template("Pauschale", marker=Marker.TRAINER_ALLOWANCE, cycle=Cycle.YEARLY)
    _police()
    login(client, head)
    content = client.get(reverse("compliance_overview")).content.decode()
    assert '<span aria-hidden="true">2027</span><span class="sr-only">Pauschale 2027</span>' in content
    assert ">Pauschale 2026</th>" in content
    assert "bald fällig" in content
    assert content.count(">Erfassen</a>") == 1
