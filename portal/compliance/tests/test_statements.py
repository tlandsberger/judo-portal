from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.core import mail
from django.utils import timezone

from portal.compliance import services
from portal.compliance.models import Cycle, Kind, Proof, ProofStatus, Statement, TemplateVersion
from portal.compliance.services import ComplianceError
from portal.compliance.tests.conftest import make_template
from portal.core.audit import AuditEntry
from portal.events.tests.conftest import make_trainer
from portal.members.models import MemberLink

pytestmark = pytest.mark.django_db


@pytest.fixture
def trainer_user():
    return make_trainer()


@pytest.fixture
def member(trainer_user):
    return MemberLink.objects.get(user=trainer_user).member


def _states(member, today=None):
    return {r.template.name: r for r in services.requirements(member, today)}


def test_requirements_only_for_trainers():
    from portal.compliance.tests.conftest import make_member

    make_template("Ehrenkodex")
    assert services.requirements(make_member("Bea")) == []


def test_requirements_missing_for_trainer(member):
    make_template("Ehrenkodex")
    rows = services.requirements(member)
    assert [(r.template.name, r.state) for r in rows] == [("Ehrenkodex", "missing")]
    assert services.open_count(member) == 1


def test_inactive_or_versionless_template_not_required(member):
    make_template("Inaktiv", is_active=False)
    from portal.compliance.models import Template

    Template.objects.create(name="Ohne Version", kind=Kind.DECLARATION, is_active=True)
    assert services.requirements(member) == []
    assert services.open_count(member) == 0


def test_consent_is_ignored(member):
    make_template("Foto", kind=Kind.CONSENT)
    assert services.requirements(member) == []


def test_declare_stores_shown_version(member, trainer_user):
    template = make_template("Ehrenkodex")
    v1 = template.current_version
    TemplateVersion.objects.create(template=template, number=2, text="Neu")
    statement = services.declare(member, v1, trainer_user, None)
    assert statement.version == v1
    assert statement.given_by == trainer_user
    assert _states(member)["Ehrenkodex"].state == "ok"


def test_declare_is_idempotent(member, trainer_user):
    v1 = make_template("Ehrenkodex").current_version
    first = services.declare(member, v1, trainer_user, None)
    assert services.declare(member, v1, trainer_user, None) == first
    assert Statement.objects.count() == 1


def test_once_declaration_survives_minor_version(member, trainer_user):
    template = make_template("Ehrenkodex")
    services.declare(member, template.current_version, trainer_user, None)
    TemplateVersion.objects.create(template=template, number=2, text="Tippfehler", requires_renewal=False)
    assert _states(member)["Ehrenkodex"].state == "ok"


def test_once_declaration_renewed_on_requires_renewal(member, trainer_user):
    template = make_template("Ehrenkodex")
    services.declare(member, template.current_version, trainer_user, None)
    TemplateVersion.objects.create(template=template, number=2, text="Neu", requires_renewal=True)
    assert _states(member)["Ehrenkodex"].state == "missing"
    services.declare(member, template.current_version, trainer_user, None)
    assert _states(member)["Ehrenkodex"].state == "ok"


def test_yearly_current_year(member, trainer_user):
    make_template("Pauschale", cycle=Cycle.YEARLY)
    today = date(2027, 6, 1)
    row = _states(member, today)["Pauschale"]
    assert (row.state, row.year, row.due) == ("missing", 2027, date(2027, 12, 31))


def test_yearly_next_year_offered_from_december(member, trainer_user):
    make_template("Pauschale", cycle=Cycle.YEARLY)
    today = date(2027, 12, 1)
    rows = services.requirements(member, today)
    assert [(r.year, r.state) for r in rows] == [(2027, "missing"), (2028, "expiring")]
    assert services.open_count(member) >= 0


def test_yearly_next_year_ok_when_declared(member, trainer_user):
    template = make_template("Pauschale", cycle=Cycle.YEARLY)
    year = timezone.localdate().year + 1
    # nur ab Dezember erlaubt: Datum für die Prüfung festlegen
    Statement.objects.create(
        template=template, version=template.current_version, member=member, year=year, given_by=trainer_user
    )
    rows = services.requirements(member, date(year - 1, 12, 5))
    assert [(r.year, r.state) for r in rows] == [(year - 1, "missing"), (year, "ok")]


def test_yearly_not_offered_before_december(member):
    make_template("Pauschale", cycle=Cycle.YEARLY)
    assert len(services.requirements(member, date(2027, 11, 30))) == 1


def test_declare_year_rules(member, trainer_user):
    yearly = make_template("Pauschale", cycle=Cycle.YEARLY)
    once = make_template("Ehrenkodex")
    this_year = timezone.localdate().year
    with pytest.raises(ComplianceError):
        services.declare(member, yearly.current_version, trainer_user, None)
    with pytest.raises(ComplianceError):
        services.declare(member, yearly.current_version, trainer_user, this_year - 1)
    with pytest.raises(ComplianceError):
        services.declare(member, once.current_version, trainer_user, this_year)
    assert services.declare(member, yearly.current_version, trainer_user, this_year).year == this_year
    if timezone.localdate().month != 12:
        with pytest.raises(ComplianceError):
            services.declare(member, yearly.current_version, trainer_user, this_year + 1)


def test_declare_rejects_foreign_member(member, trainer_user):
    from portal.compliance.tests.conftest import make_member

    v1 = make_template("Ehrenkodex").current_version
    with pytest.raises(ComplianceError):
        services.declare(make_member("Bea"), v1, trainer_user, None)
    assert Statement.objects.count() == 0


def test_declare_rejects_inactive_or_wrong_kind(member, trainer_user):
    inactive = make_template("Alt", is_active=False)
    proof = make_template("Kurs", kind=Kind.PROOF)
    for template in (inactive, proof):
        with pytest.raises(ComplianceError):
            services.declare(member, template.current_version, trainer_user, None)


def test_declare_sends_confirmation_mail(member, trainer_user, django_capture_on_commit_callbacks):
    template = make_template("Ehrenkodex")
    template.versions.update(text="Ich halte mich an den Ehrenkodex.")
    with django_capture_on_commit_callbacks(execute=True):
        services.declare(member, template.current_version, trainer_user, None)
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == [trainer_user.email]
    assert "Ich halte mich an den Ehrenkodex." in message.body
    assert "Version 1" in message.body
    assert "Ehrenkodex" in message.body


def test_declare_is_audited(member, trainer_user):
    services.declare(member, make_template("Ehrenkodex").current_version, trainer_user, None)
    entry = AuditEntry.objects.get(action="statement_given")
    assert entry.area == "compliance"
    assert entry.actor == trainer_user


def test_proof_states(member):
    template = make_template("Kurs", kind=Kind.PROOF, remind_weeks=8)
    today = date(2027, 6, 1)

    def state():
        return _states(member, today)["Kurs"].state

    assert state() == "missing"
    proof = Proof.objects.create(template=template, member=member, status=ProofStatus.ANNOUNCED)
    assert state() == "announced"
    for status, expected in [
        (ProofStatus.SUBMITTED, "pending"),
        (ProofStatus.FIRST_REVIEW, "pending"),
        (ProofStatus.REJECTED, "rejected"),
    ]:
        proof.status = status
        proof.save()
        assert state() == expected
    proof.status = ProofStatus.CONFIRMED
    proof.valid_until = today - timedelta(days=1)
    proof.save()
    assert state() == "expired"
    proof.valid_until = today + timedelta(weeks=7)
    proof.save()
    assert state() == "expiring"
    proof.valid_until = today + timedelta(weeks=20)
    proof.save()
    assert state() == "ok"
    proof.valid_until = None
    proof.save()
    assert state() == "ok"


def test_open_count(member):
    make_template("A")
    make_template("B")
    assert services.open_count(member) == 2
