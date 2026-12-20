"""Hinweise zu eingeteilten Übungsleitern (Hook, den andere Apps füllen)."""

from __future__ import annotations

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from portal.events import services

from .conftest import make_occurrence, make_trainer, role

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(services, "_team_notices", [])


def test_team_notice_hook_called():
    services.register_team_notice(lambda member: f"Hinweis für {member.first_name}")
    services.register_team_notice(lambda member: None)
    member = services.own_member(make_trainer())
    assert services.team_notices(member) == ["Hinweis für Anna"]


def test_register_is_idempotent():
    def check(member):
        return "x"

    services.register_team_notice(check)
    services.register_team_notice(check)
    assert services.team_notices(services.own_member(make_trainer())) == ["x"]


def test_set_team_view_shows_warning(client):
    services.register_team_notice(lambda member: "Achtung")
    user = make_trainer()
    occurrence = make_occurrence()
    client.force_login(user)
    response = client.post(reverse("occurrence_team", args=[occurrence.pk]), {"role": role("Trainer").pk})
    assert [(m.level_tag, str(m)) for m in get_messages(response.wsgi_request)][-1] == ("warning", "Achtung")


def test_take_over_view_shows_warning(client):
    services.register_team_notice(lambda member: "Achtung")
    absent = make_trainer()
    other = make_trainer("ben@example.org", "Ben")
    occurrence = make_occurrence()
    shift = services.set_team(occurrence, services.own_member(absent), role("Trainer"))
    client.force_login(other)
    response = client.post(reverse("occurrence_take_over", args=[occurrence.pk, shift.pk]))
    assert [(m.level_tag, str(m)) for m in get_messages(response.wsgi_request)][-1] == ("warning", "Achtung")
