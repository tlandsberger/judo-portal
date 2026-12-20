from __future__ import annotations

from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from portal.accounts.models import Role
from portal.compliance import services
from portal.compliance.models import Attachment, Marker, Proof, ProofReview, ProofStatus
from portal.compliance.services import ComplianceError
from portal.compliance.tests.conftest import make_template
from portal.core.audit import AuditEntry
from portal.events.tests.conftest import make_trainer
from portal.members.models import MemberLink
from portal.members.tests.conftest import make_user
from portal.notifications.models import SentNotification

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


def _proof_template(**extra):
    extra.setdefault("valid_years", 2)
    return make_template("Erste Hilfe", kind="proof", **extra)


def _pdf(name="kurs.pdf", size=100):
    return SimpleUploadedFile(name, b"x" * size, content_type="application/pdf")


def _police():
    return make_template("Führungszeugnis", kind="proof", marker=Marker.POLICE_CERTIFICATE, valid_years=5)


def test_submit_computes_valid_until(member, trainer):
    template = _proof_template()
    proof = services.submit_proof(member, template, trainer, issued_on=date(2024, 2, 29))
    assert proof.valid_until == date(2026, 2, 28)
    assert proof.status == ProofStatus.SUBMITTED
    assert AuditEntry.objects.filter(area="compliance", action="proof_submitted").exists()


def test_valid_until_entered_required(member, trainer):
    template = _proof_template(valid_years=None, valid_until_entered=True)
    with pytest.raises(ComplianceError):
        services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1))
    proof = services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1), valid_until=date(2027, 1, 1))
    assert proof.valid_until == date(2027, 1, 1)


def test_police_certificate_rejects_upload(member, trainer):
    template = _police()
    with pytest.raises(ComplianceError):
        services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1), upload=_pdf())
    with pytest.raises(ComplianceError):
        services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1))


def test_required_attachment_missing_raises(member, trainer):
    template = _proof_template(attachment=Attachment.REQUIRED)
    with pytest.raises(ComplianceError):
        services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1))
    proof = services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1), upload=_pdf())
    assert proof.file and proof.filename == "kurs.pdf"


def test_only_own_user_submits(member, head):
    with pytest.raises(ComplianceError):
        services.submit_proof(member, _proof_template(), head, issued_on=date(2025, 1, 1))


def test_submitter_cannot_review(member, trainer):
    template = _proof_template()
    other = make_user("x@example.org", Role.DEPARTMENT_HEAD)
    MemberLink.objects.create(user=other, member=member, kind="guardian")
    proof = services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1))
    proof.submitted_by = other
    proof.save()
    assert not services.can_review(other, proof)
    with pytest.raises(ComplianceError):
        services.review(proof, other, approved=True)


def test_own_member_cannot_review(member, trainer):
    trainer.set_roles([Role.TRAINER, Role.DEPARTMENT_HEAD])
    template = _proof_template()
    proof = services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1))
    assert not services.can_review(trainer, proof)
    with pytest.raises(ComplianceError):
        services.review(proof, trainer, approved=True)


def test_non_reviewer_cannot_review(member, trainer):
    proof = services.submit_proof(member, _proof_template(), trainer, issued_on=date(2025, 1, 1))
    assert not services.can_review(make_user("t@example.org", Role.TRAINER), proof)


def test_review_confirms_and_notifies(member, trainer, head, django_capture_on_commit_callbacks):
    proof = services.submit_proof(member, _proof_template(), trainer, issued_on=date(2025, 1, 1))
    with django_capture_on_commit_callbacks(execute=True):
        proof = services.review(proof, head, approved=True)
    assert proof.status == ProofStatus.CONFIRMED
    assert ProofReview.objects.filter(proof=proof, reviewer=head, approved=True).exists()


def test_four_eyes_needs_two_different_reviewers(member, trainer, head):
    template = _proof_template(four_eyes=True)
    second = make_user("zwei@example.org", Role.DEPARTMENT_HEAD)
    assert services.four_eyes_possible(template)
    proof = services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1))
    proof = services.review(proof, head, approved=True)
    assert proof.status == ProofStatus.FIRST_REVIEW
    with pytest.raises(ComplianceError):
        services.review(proof, head, approved=True)
    assert proof.reviews.count() == 1
    proof = services.review(proof, second, approved=True)
    assert proof.status == ProofStatus.CONFIRMED
    assert proof.reviews.count() == 2
    with pytest.raises(ComplianceError):
        services.review(proof, make_user("drei@example.org", Role.ADMIN), approved=True)


def test_four_eyes_not_possible_with_one_reviewer(head):
    assert not services.four_eyes_possible(_proof_template(four_eyes=True))


def test_reject_requires_reason_and_notifies(member, trainer, head, django_capture_on_commit_callbacks):
    proof = services.submit_proof(member, _proof_template(), trainer, issued_on=date(2025, 1, 1))
    with pytest.raises(ComplianceError):
        services.review(proof, head, approved=False)
    with django_capture_on_commit_callbacks(execute=True):
        proof = services.review(proof, head, approved=False, reason="unleserlich")
    assert proof.status == ProofStatus.REJECTED
    assert SentNotification.objects.filter(user=trainer, kind="proof_decided").exists()
    with pytest.raises(ComplianceError):
        services.review(proof, head, approved=True)


def test_submit_notifies_reviewers(member, trainer, head, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        services.submit_proof(member, _proof_template(), trainer, issued_on=date(2025, 1, 1))
    assert SentNotification.objects.filter(user=head, kind="proof_submitted").exists()


def test_confirm_deletes_attachment_when_configured(member, trainer, head):
    template = _proof_template(attachment=Attachment.ALLOWED, delete_attachment_after_confirm=True)
    proof = services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1), upload=_pdf())
    path = proof.file.path
    proof = services.review(proof, head, approved=True)
    proof.refresh_from_db()
    assert not proof.file and proof.filename == ""
    import os

    assert not os.path.exists(path)


def test_confirm_keeps_attachment_otherwise(member, trainer, head):
    template = _proof_template(attachment=Attachment.ALLOWED, delete_attachment_after_confirm=False)
    proof = services.submit_proof(member, template, trainer, issued_on=date(2025, 1, 1), upload=_pdf())
    proof = services.review(proof, head, approved=True)
    assert proof.file


def test_police_certificate_announce_and_approve(member, trainer, head):
    template = _police()
    proof = services.announce(member, template, trainer)
    assert proof.status == ProofStatus.ANNOUNCED
    assert services.announce(member, template, trainer) == proof
    with pytest.raises(ComplianceError):
        services.review(proof, head, approved=True)  # issued_on fehlt
    proof = services.review(proof, head, approved=True, issued_on=date(2025, 3, 1))
    assert proof.status == ProofStatus.CONFIRMED
    assert proof.valid_until == date(2030, 3, 1)
    entry = AuditEntry.objects.filter(action="proof_confirmed").get()
    assert "eingesehen" in entry.summary


@pytest.fixture
def sent(monkeypatch):
    """Benachrichtigungen mitschreiben (der Text wird nicht gespeichert)."""
    from portal.compliance import notices

    calls: list[dict] = []
    original = notices.notifications.notify

    def notify(user, **kwargs):
        calls.append({"user": user, **kwargs})
        return original(user, **kwargs)

    monkeypatch.setattr(notices.notifications, "notify", notify)
    return calls


def test_police_certificate_rejection_deletes_without_reason(member, trainer, head, sent):
    proof = services.announce(member, _police(), trainer)
    with pytest.raises(ComplianceError):
        services.review(proof, head, approved=False, reason="Eintrag nach § 174 StGB")
    assert Proof.objects.filter(pk=proof.pk, status=ProofStatus.ANNOUNCED).exists()
    services.review(proof, head, approved=False)
    assert not Proof.objects.filter(member=member).exists()
    assert not ProofReview.objects.exists()
    entry = AuditEntry.objects.filter(action="proof_rejected").get()
    assert entry.member_id == member.pk
    assert "174" not in entry.summary
    decided = [c for c in sent if c["kind"] == "proof_decided"]
    assert len(decided) == 1
    assert decided[0]["user"] == trainer
    assert decided[0]["body"] == "Dein Führungszeugnis wurde nicht bestätigt. Bitte sprich die Abteilungsleitung an."


def test_announce_notifies_reviewers(member, trainer, head, sent):
    template = _police()
    services.announce(member, template, trainer)
    services.announce(member, template, trainer)  # schon angekündigt: nichts Neues
    submitted = [c for c in sent if c["kind"] == "proof_submitted"]
    assert len(submitted) == 1
    assert submitted[0]["user"] == head
    assert submitted[0]["body"] == "Anna Trainer hat ein Führungszeugnis zur Einsicht angekündigt.".replace(
        "Anna Trainer", member.display_name
    )


def test_announce_only_police(member, trainer):
    with pytest.raises(ComplianceError):
        services.announce(member, _proof_template(), trainer)


def test_confirmed_police_certificate_replaces_older(member, trainer, head):
    template = _police()
    first = services.review(
        services.announce(member, template, trainer), head, approved=True, issued_on=date(2020, 1, 1)
    )
    second = services.review(
        services.announce(member, template, trainer), head, approved=True, issued_on=date(2025, 1, 1)
    )
    assert list(Proof.objects.filter(member=member)) == [second]
    assert not Proof.objects.filter(pk=first.pk).exists()


def test_record_police_certificate_directly(member, head):
    template = _police()
    proof = services.record_police_certificate(member, head, date(2025, 1, 1))
    assert proof.status == ProofStatus.CONFIRMED
    assert proof.valid_until == date(2030, 1, 1)
    assert proof.reviews.get().reviewer == head
    newer = services.record_police_certificate(member, head, date(2026, 1, 1))
    assert list(Proof.objects.filter(template=template, member=member)) == [newer]


def test_record_police_certificate_not_for_self(member, trainer):
    _police()
    trainer.set_roles([Role.TRAINER, Role.DEPARTMENT_HEAD])
    with pytest.raises(ComplianceError):
        services.record_police_certificate(member, trainer, date(2025, 1, 1))


def test_can_see_file(member, trainer, head):
    proof = services.submit_proof(member, _proof_template(), trainer, issued_on=date(2025, 1, 1))
    assert services.can_see_file(head, proof)
    assert services.can_see_file(trainer, proof)
    assert not services.can_see_file(make_user("o@example.org", Role.TRAINER), proof)


def test_rejected_newer_proof_keeps_older_confirmed_state(member, trainer, head):
    template = _proof_template()
    today = date.today()
    older = Proof.objects.create(
        template=template,
        member=member,
        status=ProofStatus.CONFIRMED,
        issued_on=today.replace(year=today.year - 1),
        valid_until=date(today.year + 2, 1, 1),
    )
    newer = services.submit_proof(member, template, trainer, issued_on=today)
    assert services.requirements(member)[0].state == "pending"
    services.review(newer, head, approved=False, reason="Unleserlich")
    row = services.requirements(member)[0]
    assert row.state == "ok"
    assert row.proof == older
    older.valid_until = today.replace(year=today.year - 1)
    older.save()
    assert services.requirements(member)[0].state == "rejected"


def test_record_police_certificate_rejects_left_member(member, head):
    _police()
    member.left_on = date.today()
    member.save()
    with pytest.raises(ComplianceError):
        services.record_police_certificate(member, head, date(2025, 1, 1))
    assert not Proof.objects.exists()
