from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.core.files.base import ContentFile
from django.utils import timezone

from portal.compliance import retention
from portal.compliance.models import Kind, Marker, Proof, ProofReview, ProofStatus, Statement, TrainerActivity
from portal.compliance.tests.conftest import make_member, make_template
from portal.core.models import AuditEntry
from portal.events.models import Participation
from portal.events.tests.conftest import make_occurrence, role
from portal.privacy import services

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 20)


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _police():
    return make_template("Führungszeugnis", Kind.PROOF, marker=Marker.POLICE_CERTIFICATE)


def _proof(member, template, **extra):
    extra.setdefault("status", ProofStatus.CONFIRMED)
    return Proof.objects.create(member=member, template=template, **extra)


def _ended(member, day):
    TrainerActivity.objects.update_or_create(member=member, defaults={"ended_on": day})


def test_police_certificate_deleted_three_months_after_end():
    member = make_member("Bea")
    proof = _proof(member, _police())
    _ended(member, date(2026, 9, 20))
    # update_activity setzt bei Nicht-Übungsleitern nur fehlende/offene Enden; ein gesetztes bleibt
    retention.run(TODAY)
    assert not Proof.objects.filter(pk=proof.pk).exists()
    entry = AuditEntry.objects.get(action="retention_deleted")
    assert entry.user_id is None and entry.member_id == member.pk
    assert entry.summary == "Führungszeugnis-Vermerk nach Ende der Tätigkeit gelöscht"


def test_police_certificate_kept_before_three_months():
    member = make_member("Bea")
    proof = _proof(member, _police())
    _ended(member, date(2026, 9, 21))
    retention.run(TODAY)
    assert Proof.objects.filter(pk=proof.pk).exists()


def test_police_certificate_kept_when_trainer_again():
    member = make_member("Bea")
    proof = _proof(member, _police())
    _ended(member, date(2026, 1, 1))
    Participation.objects.create(
        occurrence=make_occurrence(in_days=-5), member=member, role=role("Trainer"), status="registered"
    )
    retention.run(timezone.localdate())
    assert Proof.objects.filter(pk=proof.pk).exists()
    assert TrainerActivity.objects.get(member=member).ended_on is None


def test_allowance_statement_kept_ten_years():
    member = make_member("Bea")
    template = make_template("Pauschale", Kind.DECLARATION, marker=Marker.TRAINER_ALLOWANCE)
    version = template.versions.get()
    old = Statement.objects.create(template=template, version=version, member=member, year=2015)
    keep = Statement.objects.create(template=template, version=version, member=member, year=2016)
    _ended(member, date(2020, 1, 1))
    retention.run(TODAY)
    assert not Statement.objects.filter(pk=old.pk).exists()
    assert Statement.objects.filter(pk=keep.pk).exists()


def test_other_statement_deleted_three_years_after_end():
    member = make_member("Bea")
    template = make_template("Kodex")
    Statement.objects.create(template=template, version=template.versions.get(), member=member)
    _ended(member, date(2023, 12, 20))
    retention.run(TODAY)
    assert not Statement.objects.exists()


def test_old_proof_deleted_only_with_newer_or_ended():
    member = make_member("Bea")
    template = make_template("Erste Hilfe", Kind.PROOF)
    old = _proof(member, template, valid_until=date(2023, 1, 1), submitted_at=timezone.now() - timedelta(days=2000))
    other = make_member("Cem")
    lone = _proof(other, template, valid_until=date(2023, 1, 1))
    retention.run(TODAY)
    assert Proof.objects.filter(pk=old.pk).exists() and Proof.objects.filter(pk=lone.pk).exists()
    _proof(member, template, valid_until=date(2030, 1, 1))
    retention.run(TODAY)
    assert not Proof.objects.filter(pk=old.pk).exists()
    assert Proof.objects.filter(pk=lone.pk).exists()


def test_export_member_contains_statements_and_proofs():
    member = make_member("Bea")
    template = make_template("Kodex")
    Statement.objects.create(
        template=template, version=template.versions.get(), member=member, year=2026, given_by_name="Bea B."
    )
    proof_template = make_template("Erste Hilfe", Kind.PROOF)
    proof = _proof(member, proof_template, filename="kurs.pdf", valid_until=date(2028, 1, 1))
    ProofReview.objects.create(proof=proof, reviewer_name="Leitung", approved=True)
    data = services.export_member(member)
    assert data["Erklärungen"][0]["Vorlage"] == "Kodex"
    assert data["Erklärungen"][0]["Version"] == 1 and data["Erklärungen"][0]["Text"] == "Text"
    assert data["Erklärungen"][0]["Abgegeben von"] == "Bea B."
    row = data["Nachweise"][0]
    assert row["Dateiname"] == "kurs.pdf" and row["Gültig bis"] == "01.01.2028"
    assert row["Prüfungen"][0]["Prüfer"] == "Leitung" and row["Prüfungen"][0]["Bestätigt"] is True


def test_export_user_lists_given_statements(admin_user=None):
    from portal.members.tests.conftest import make_user

    user = make_user("geber@example.com")
    member = make_member("Bea")
    template = make_template("Kodex")
    Statement.objects.create(template=template, version=template.versions.get(), member=member, given_by=user)
    rows = services.export_user(user)["Abgegebene Erklärungen"]
    assert rows[0]["Mitglied"] == member.display_name and rows[0]["Vorlage"] == "Kodex"


def test_delete_member_removes_files(run_on_commit=None):
    member = make_member("Bea")
    template = make_template("Erste Hilfe", Kind.PROOF)
    proof = _proof(member, template)
    proof.file.save("x.pdf", ContentFile(b"%PDF"), save=True)
    path = proof.file.path
    import os

    assert os.path.exists(path)
    preview = services.preview_deletion(member)
    assert preview.proofs == 1 and preview.statements == 0
    services.delete_member(member, None, "Test")
    assert not os.path.exists(path)
    assert not Proof.objects.exists()


def test_unlimited_proof_deleted_three_years_after_end():
    member = make_member("Bea")
    template = make_template("Unbefristeter Nachweis", Kind.PROOF)
    proof = _proof(member, template, valid_until=None)
    _ended(member, date(2023, 12, 21))
    retention.run(TODAY)
    assert Proof.objects.filter(pk=proof.pk).exists()
    _ended(member, date(2023, 12, 20))
    retention.run(TODAY)
    assert not Proof.objects.filter(pk=proof.pk).exists()


@pytest.mark.parametrize("status", [ProofStatus.ANNOUNCED, ProofStatus.SUBMITTED, ProofStatus.FIRST_REVIEW])
def test_pending_proof_deleted_three_years_after_end(status):
    member = make_member("Bea")
    template = make_template("Erste Hilfe", Kind.PROOF, valid_years=2)
    proof = _proof(member, template, status=status, valid_until=date(2030, 1, 1))
    _ended(member, date(2024, 1, 1))
    retention.run(TODAY)
    assert Proof.objects.filter(pk=proof.pk).exists()
    _ended(member, date(2023, 12, 1))
    retention.run(TODAY)
    assert not Proof.objects.filter(pk=proof.pk).exists()


def test_unlimited_proof_kept_while_trainer():
    member = make_member("Bea")
    template = make_template("Unbefristeter Nachweis", Kind.PROOF)
    proof = _proof(member, template, valid_until=None, submitted_at=timezone.now() - timedelta(days=3650))
    retention.run(TODAY)
    assert Proof.objects.filter(pk=proof.pk).exists()


def test_export_user_lists_submitted_and_reviewed_proofs():
    from portal.members.tests.conftest import make_user

    submitter = make_user("einreicher@example.com")
    reviewer = make_user("pruefer@example.com")
    member = make_member("Bea")
    template = make_template("Erste Hilfe", Kind.PROOF)
    proof = _proof(member, template, submitted_by=submitter, status=ProofStatus.REJECTED)
    ProofReview.objects.create(proof=proof, reviewer=reviewer, approved=False, reason="Unleserlich")
    submitted = services.export_user(submitter)["Eingereichte Nachweise"]
    assert submitted == [
        {
            "Vorlage": "Erste Hilfe",
            "Mitglied": member.display_name,
            "Eingereicht": submitted[0]["Eingereicht"],
            "Stand": "abgelehnt",
        }
    ]
    assert submitted[0]["Eingereicht"]
    reviewed = services.export_user(reviewer)["Geprüfte Nachweise"]
    assert reviewed[0]["Vorlage"] == "Erste Hilfe" and reviewed[0]["Mitglied"] == member.display_name
    assert reviewed[0]["Bestätigt"] is False and reviewed[0]["Zeitpunkt"]
    assert services.export_user(submitter)["Geprüfte Nachweise"] == []
