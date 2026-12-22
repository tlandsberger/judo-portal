from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from portal.compliance import hooks
from portal.compliance.models import Cycle, Kind, Marker, Proof, ProofStatus, Statement
from portal.compliance.tests.conftest import make_template
from portal.events import services as events
from portal.events.tests.conftest import make_trainer

pytestmark = pytest.mark.django_db


@pytest.fixture
def member():
    return events.own_member(make_trainer())


def police():
    return make_template("Führungszeugnis", Kind.PROOF, marker=Marker.POLICE_CERTIFICATE, attachment="forbidden")


def test_registered_in_hooks():
    assert hooks.missing_police_certificate in events._team_notices
    assert hooks.missing_allowance in __import__("portal.billing.services", fromlist=["x"])._submit_notices


def test_no_message_without_active_template(member):
    assert hooks.missing_police_certificate(member) is None
    make_template("Führungszeugnis", Kind.PROOF, marker=Marker.POLICE_CERTIFICATE, is_active=False)
    assert hooks.missing_police_certificate(member) is None
    assert hooks.missing_allowance(member, date(2026, 3, 1)) is None


def test_missing_police_certificate_message(member):
    template = police()
    assert hooks.missing_police_certificate(member) == "Für Anna liegt kein gültiges Führungszeugnis vor."
    today = timezone.localdate()
    proof = Proof.objects.create(template=template, member=member, status=ProofStatus.SUBMITTED)
    assert hooks.missing_police_certificate(member)
    proof.status = ProofStatus.CONFIRMED
    proof.valid_until = today - timedelta(days=1)
    proof.save()
    assert hooks.missing_police_certificate(member)
    proof.valid_until = None
    proof.save()
    assert hooks.missing_police_certificate(member) is None


def test_missing_allowance_message(member):
    template = make_template("Pauschale", marker=Marker.TRAINER_ALLOWANCE, cycle=Cycle.YEARLY)
    assert hooks.missing_allowance(member, date(2026, 3, 1)) == (
        "Deine Erklärung zur Übungsleiterpauschale für 2026 fehlt noch."
    )
    Statement.objects.create(
        template=template, member=member, version=template.current_version, year=2026, given_by=None
    )
    assert hooks.missing_allowance(member, date(2026, 3, 1)) is None
    assert hooks.missing_allowance(member, date(2025, 3, 1))


def test_mine_page_shows_year_total(client, member):
    make_template("Pauschale", marker=Marker.TRAINER_ALLOWANCE, cycle=Cycle.YEARLY)
    user = member.links.first().user
    client.force_login(user)
    page = client.get(reverse("compliance_mine")).content.decode()
    assert "Bisher abgerechnet 0,00 € von 3.300,00 €" in page


def test_mine_page_in_december_next_year_due_and_total_once(client, member, monkeypatch):
    """Im Dezember: Erklärung fürs Folgejahr heißt „bald fällig“, die Summe steht nur beim laufenden Jahr."""
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: date(2026, 12, 15))
    make_template("Pauschale", marker=Marker.TRAINER_ALLOWANCE, cycle=Cycle.YEARLY)
    client.force_login(member.links.first().user)
    page = client.get(reverse("compliance_mine")).content.decode()
    assert page.count("Bisher abgerechnet") == 1
    assert "bald fällig" in page and "läuft bald ab" not in page
