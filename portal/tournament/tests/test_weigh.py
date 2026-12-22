from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from portal.events.tests.conftest import make_occurrence
from portal.tournament import competitors, devices, services
from portal.tournament.models import Competitor, CompetitorStatus, TournamentLog


@pytest.fixture
def tournament(head):
    return services.create_for_occurrence(make_occurrence().pk, head)


@pytest.fixture
def anna(tournament) -> Competitor:
    return Competitor.objects.create(
        tournament=tournament,
        first_name="Anna",
        last_name="Muster",
        club="TSV Test",
        birth_year=2014,
        reported_kg=Decimal("35.0"),
    )


@pytest.fixture
def scale_client(client, tournament, head):
    device = devices.create(tournament, "scale", by=head)
    client.post(reverse("tournament_pair_token", args=[device.token]))
    return client


def _post(client, tournament, competitor, **data):
    return client.post(reverse("tournament_weigh_competitor", args=[tournament.pk, competitor.pk]), data)


@pytest.mark.parametrize("raw", ["34,8", "34.8", " 34,8 "])
def test_weigh_from_scale_device(scale_client, tournament, anna, raw) -> None:
    response = _post(scale_client, tournament, anna, kg=raw)
    assert response.status_code == 302
    anna.refresh_from_db()
    assert anna.weighed_kg == Decimal("34.8") and anna.weighed_at is not None
    entry = TournamentLog.objects.get(action="competitor_weighed")
    assert entry.actor_name == "Waage"
    assert entry.changes["competitor"] == anna.pk


def test_weigh_invalid(scale_client, tournament, anna) -> None:
    response = _post(scale_client, tournament, anna, kg="abc")
    assert response.status_code == 200
    assert "Bitte ein Gewicht" in response.content.decode()
    anna.refresh_from_db()
    assert anna.weighed_kg is None
    assert not TournamentLog.objects.filter(action="competitor_weighed").exists()


@pytest.mark.parametrize("raw", ["0", "-3", "500", ""])
def test_weigh_out_of_range(scale_client, tournament, anna, raw) -> None:
    assert _post(scale_client, tournament, anna, kg=raw).status_code == 200
    anna.refresh_from_db()
    assert anna.weighed_kg is None


def test_weigh_by_head_logs_user(client, head, tournament, anna) -> None:
    client.force_login(head)
    _post(client, tournament, anna, kg="36")
    assert TournamentLog.objects.get(action="competitor_weighed").actor_name == head.display_name


def test_absent_button(scale_client, tournament, anna) -> None:
    _post(scale_client, tournament, anna, absent="1")
    anna.refresh_from_db()
    assert anna.status == CompetitorStatus.ABSENT
    assert TournamentLog.objects.get(action="competitor_status").actor_name == "Waage"


def test_weigh_makes_absent_present(tournament, anna, head) -> None:
    competitors.set_status(anna, CompetitorStatus.ABSENT, head)
    competitors.weigh(anna, Decimal("34.8"), head)
    anna.refresh_from_db()
    assert anna.status == CompetitorStatus.PRESENT


def test_cannot_weigh_other_tournament(scale_client, head, anna) -> None:
    other = services.create_for_occurrence(make_occurrence().pk, head)
    foreign = Competitor.objects.create(tournament=other, first_name="X", last_name="Y")
    assert _post(scale_client, other, foreign, kg="30").status_code == 403
    assert (
        scale_client.post(
            reverse("tournament_weigh_competitor", args=[anna.tournament_id, foreign.pk]), {"kg": "30"}
        ).status_code
        == 404
    )


def test_weigh_page_lists_competitors(scale_client, tournament, anna) -> None:
    body = scale_client.get(reverse("tournament_weigh", args=[tournament.pk])).content.decode()
    assert "Anna Muster" in body and "2014" in body and "TSV Test" in body and "35" in body
    assert "tournament-weigh.js" in body


def test_weigh_requires_post(scale_client, tournament, anna) -> None:
    url = reverse("tournament_weigh_competitor", args=[tournament.pk, anna.pk])
    assert scale_client.get(url).status_code == 405


def test_weigh_message_keeps_final_period(scale_client, tournament, anna) -> None:
    response = _post(scale_client, tournament, anna, kg="34.8")
    texts = [m.message for m in get_messages(response.wsgi_request)]
    assert texts == ["Anna Muster: 34,8 kg eingetragen."]
