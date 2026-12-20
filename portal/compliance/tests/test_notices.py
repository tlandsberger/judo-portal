from __future__ import annotations

from datetime import date, timedelta

import pytest

from portal.accounts.models import Role
from portal.compliance import notices
from portal.compliance.models import Proof, ProofStatus
from portal.compliance.tests.conftest import make_template
from portal.events.tests.conftest import make_trainer
from portal.members.models import MemberLink
from portal.members.tests.conftest import make_user
from portal.notifications.models import SentNotification

pytestmark = pytest.mark.django_db

MONDAY = date(2026, 12, 21)


@pytest.fixture
def trainer():
    return make_trainer()


@pytest.fixture
def member(trainer):
    return MemberLink.objects.get(user=trainer).member


def test_remind_once_per_month(trainer):
    make_template("Ehrenkodex")
    assert notices.remind(MONDAY) == 1
    assert notices.remind(MONDAY + timedelta(days=1)) == 0
    assert notices.remind(date(2027, 1, 5)) == 1
    n = SentNotification.objects.filter(user=trainer).first()
    assert n is not None


def test_remind_expiring_once(member, trainer):
    template = make_template("Erste Hilfe", kind="proof", valid_years=2)
    Proof.objects.create(
        template=template,
        member=member,
        status=ProofStatus.CONFIRMED,
        submitted_by=trainer,
        issued_on=date(2025, 1, 1),
        valid_until=date(2027, 1, 31),
    )
    assert notices.remind(MONDAY) == 1
    assert notices.remind(MONDAY + timedelta(days=1)) == 0


def test_no_reminder_for_inactive_template(trainer):
    make_template("Alt", is_active=False)
    assert notices.remind(MONDAY) == 0


def test_digest_only_on_monday_and_when_open(trainer):
    head = make_user("leitung@example.org", Role.DEPARTMENT_HEAD)
    assert notices.digest(MONDAY) == 0  # nichts offen
    make_template("Ehrenkodex")
    assert notices.digest(MONDAY + timedelta(days=1)) == 0  # kein Montag
    assert notices.digest(MONDAY) == 1
    assert notices.digest(MONDAY) == 0  # schon gesendet
    assert SentNotification.objects.filter(user=head).exists()


class _Clock:
    def __init__(self, now):
        self.now = now

    def localtime(self):
        return self.now

    def localdate(self):
        return self.now.date()


def test_run_remind_only_after_nine(trainer, monkeypatch):
    from datetime import datetime

    make_template("Ehrenkodex")
    monkeypatch.setattr(notices, "timezone", _Clock(datetime(2026, 12, 21, 8, 0)))
    notices.run_remind()
    assert not SentNotification.objects.exists()
    monkeypatch.setattr(notices, "timezone", _Clock(datetime(2026, 12, 21, 9, 0)))
    notices.run_remind()
    assert SentNotification.objects.exists()


def test_remind_again_when_state_changes_in_same_month(member, trainer):
    template = make_template("Erste Hilfe", kind="proof", valid_years=2)
    assert notices.remind(MONDAY) == 1  # fehlt
    Proof.objects.create(
        template=template,
        member=member,
        status=ProofStatus.CONFIRMED,
        submitted_by=trainer,
        issued_on=date(2024, 12, 1),
        valid_until=date(2026, 12, 1),
    )
    assert notices.remind(MONDAY + timedelta(days=1)) == 1  # abgelaufen
    assert notices.remind(MONDAY + timedelta(days=2)) == 0


def test_run_remind_not_after_eight_pm(trainer, monkeypatch):
    from datetime import datetime

    make_template("Ehrenkodex")
    monkeypatch.setattr(notices, "timezone", _Clock(datetime(2026, 12, 21, 20, 0)))
    notices.run_remind()
    assert not SentNotification.objects.exists()
    monkeypatch.setattr(notices, "timezone", _Clock(datetime(2026, 12, 21, 19, 59)))
    notices.run_remind()
    assert SentNotification.objects.exists()
