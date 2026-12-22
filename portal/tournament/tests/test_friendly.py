from __future__ import annotations

from decimal import Decimal

import pytest
from django.urls import reverse

from portal.events.tests.conftest import make_occurrence
from portal.tournament import schedule, services
from portal.tournament.models import Competitor, Group, Match, MatchStatus, Tournament


@pytest.fixture
def tournament(head) -> Tournament:
    return services.create_for_occurrence(make_occurrence().pk, head)


def person(t: Tournament, name: str, kg: str, group: Group | None = None, year: int = 2015) -> Competitor:
    return Competitor.objects.create(
        tournament=t,
        first_name=name,
        last_name="M.",
        birth_year=year,
        gender="m",
        reported_kg=Decimal(kg),
        group=group,
    )


def test_add_friendly_across_groups(tournament, head) -> None:
    a = Group.objects.create(tournament=tournament, name="A", mat=1)
    b = Group.objects.create(tournament=tournament, name="B", mat=2)
    finn = person(tournament, "Finn", "30", a)
    ole = person(tournament, "Ole", "31", b)
    match = services.add_friendly(a, finn, ole, head)
    assert (match.friendly, match.bracket, match.status, match.round) == (True, "friendly", MatchStatus.READY, 0)
    assert match.group == a and match.mat == 1
    schedule.order(tournament)
    match.refresh_from_db()
    assert match.order == 1
    assert match in schedule.queue(tournament, 1)


def test_add_friendly_rejects_same_or_absent(tournament, head) -> None:
    a = Group.objects.create(tournament=tournament, name="A")
    finn = person(tournament, "Finn", "30", a)
    ole = person(tournament, "Ole", "31")
    with pytest.raises(ValueError):
        services.add_friendly(a, finn, finn, head)
    ole.status = "absent"
    ole.save()
    with pytest.raises(ValueError):
        services.add_friendly(a, finn, ole, head)


def test_single_group_suggestions(tournament) -> None:
    solo = Group.objects.create(tournament=tournament, name="Solo")
    finn = person(tournament, "Finn", "30", solo)
    near = Group.objects.create(tournament=tournament, name="N")
    for name, kg in [("Nah", "31"), ("Mittel", "33"), ("Fern", "36"), ("Weit", "45")]:
        person(tournament, name, kg, near)
    result = services.suggest_friendlies(finn, services.settings_of(tournament))
    assert [c.first_name for c in result] == ["Nah", "Mittel", "Fern"]


def test_suggestions_prefer_fewer_bouts(tournament, head) -> None:
    solo = Group.objects.create(tournament=tournament, name="Solo")
    finn = person(tournament, "Finn", "30", solo)
    other = Group.objects.create(tournament=tournament, name="O")
    busy = person(tournament, "Busy", "30", other)
    idle = person(tournament, "Idle", "30", other)
    third = person(tournament, "Dritter", "30", other)
    Match.objects.create(group=other, bracket="pool", white=busy, blue=third, status=MatchStatus.READY)
    result = services.suggest_friendlies(finn, services.settings_of(tournament), limit=1)
    assert result == [idle]


def test_friendly_views(tournament, client, head) -> None:
    client.force_login(head)
    solo = Group.objects.create(tournament=tournament, name="Solo")
    finn = person(tournament, "Finn", "30", solo)
    ole = person(tournament, "Ole", "31")
    url = reverse("tournament_friendlies", args=[tournament.pk, solo.pk])
    assert "übernehmen" in client.get(url).content.decode()
    client.post(url, {"action": "add", "white": finn.pk, "blue": ole.pk})
    match = solo.matches.get()
    assert match.friendly
    client.post(url, {"action": "remove", "match": match.pk})
    assert not solo.matches.exists()
    groups = client.get(reverse("tournament_groups", args=[tournament.pk])).content.decode()
    assert url in groups


def test_friendly_remove_only_without_result(tournament, head) -> None:
    g = Group.objects.create(tournament=tournament, name="G")
    a, b = person(tournament, "A", "30", g), person(tournament, "B", "30")
    match = services.add_friendly(g, a, b, head)
    match.status = MatchStatus.DONE
    match.save()
    with pytest.raises(ValueError):
        services.remove_friendly(match, head)


def test_friendly_views_need_manage_events(tournament, client) -> None:
    g = Group.objects.create(tournament=tournament, name="G")
    for url in (
        reverse("tournament_friendlies", args=[tournament.pk, g.pk]),
        reverse("tournament_schedule", args=[tournament.pk]),
    ):
        assert client.get(url).status_code in (302, 403)


def test_add_friendly_rejects_duplicate_pair(tournament, head) -> None:
    g = Group.objects.create(tournament=tournament, name="G")
    a, b = person(tournament, "A", "30", g), person(tournament, "B", "30")
    first = services.add_friendly(g, a, b, head)
    with pytest.raises(ValueError):
        services.add_friendly(g, a, b, head)
    with pytest.raises(ValueError):
        services.add_friendly(g, b, a, head)
    first.status = MatchStatus.DONE
    first.save()
    assert services.add_friendly(g, a, b, head).slot == first.slot + 1
