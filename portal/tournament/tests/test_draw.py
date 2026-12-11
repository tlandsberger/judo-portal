from __future__ import annotations

import pytest
from django.urls import reverse

from portal.events.tests.conftest import make_occurrence
from portal.tournament import draw, results, services, systems
from portal.tournament.models import Competitor, CompetitorStatus, Group, MatchStatus, Tournament, TournamentLog


@pytest.fixture
def tournament(head) -> Tournament:
    return services.create_for_occurrence(make_occurrence().pk, head)


def make_group(t: Tournament, n: int, clubs: list[str] | None = None, **extra) -> tuple[Group, list[Competitor]]:
    group = Group.objects.create(tournament=t, name="Gruppe 1", **extra)
    people = [
        Competitor.objects.create(
            tournament=t, first_name=f"K{i:02d}", last_name="M.", club=clubs[i] if clubs else "", group=group
        )
        for i in range(n)
    ]
    return group, people


def test_draw_random_reproducible(tournament) -> None:
    _, people = make_group(tournament, 10)
    first = draw.order(people, "random", 42)
    assert first == draw.order(people, "random", 42)
    assert sorted(c.pk for c in first) == sorted(c.pk for c in people)
    assert any(draw.order(people, "random", seed) != first for seed in range(1, 6))


def test_draw_clubs_separates(tournament) -> None:
    clubs = ["Wedel"] * 4 + ["Pinneberg"] * 4
    for seed in range(1, 21):
        group, people = make_group(tournament, 8, clubs, system="double_ko")
        order = draw.order(people, "clubs", seed)
        systems.build(group, order)
        first = group.matches.filter(bracket="main", round=1).order_by("slot")
        assert all(m.white.club != m.blue.club for m in first), seed
        upper = [c for m in first[:2] for c in (m.white, m.blue)]
        assert sorted(c.club for c in upper) == ["Pinneberg", "Pinneberg", "Wedel", "Wedel"]
        # vorgepoolt (Standard bei 8): je Pool zwei aus jedem Verein
        assert sorted(c.club for c in order[0::2]) == sorted(c.club for c in order[1::2])
        group.delete()


def test_draw_clubs_without_club_and_uneven(tournament) -> None:
    clubs = ["A"] * 5 + ["B"] * 3 + [""] * 4
    group, people = make_group(tournament, 12, clubs, system="double_ko")
    for seed in range(1, 11):
        group.matches.all().delete()
        systems.build(group, draw.order(people, "clubs", seed))
        for m in group.matches.filter(bracket="main", round=1).exclude(white=None).exclude(blue=None):
            assert not (m.white.club and m.white.club == m.blue.club)


def test_draw_group_logs_seed_and_redraws(tournament, head) -> None:
    group, _ = make_group(tournament, 4)
    services.draw_group(group, head, seed=7)
    group.refresh_from_db()
    assert group.draw_seed == 7 and group.has_matches and group.matches.count() == 6
    entry = TournamentLog.objects.get(action="group_drawn")
    assert entry.changes["seed"] == 7 and "Seed 7" in entry.summary
    first = [(m.white_id, m.blue_id) for m in group.matches.order_by("pk")]
    services.draw_group(group, head, seed=7)
    assert [(m.white_id, m.blue_id) for m in group.matches.order_by("pk")] == first  # gleicher Seed, gleiche Kämpfe
    assert group.matches.count() == 6
    services.undo_draw(group, head)
    group.refresh_from_db()
    assert not group.has_matches and group.draw_seed is None
    assert TournamentLog.objects.filter(action="draw_undone").exists()


def test_draw_skips_absent_and_needs_two(tournament, head) -> None:
    group, people = make_group(tournament, 3)
    people[2].status = CompetitorStatus.ABSENT
    people[2].save()
    services.draw_group(group, head, seed=1)
    assert group.matches.count() == 3  # zwei Kämpfer: drei Kämpfe
    assert not group.matches.filter(white=people[2]).exists() and not group.matches.filter(blue=people[2]).exists()
    solo, _ = make_group(tournament, 1)
    with pytest.raises(ValueError, match="mindestens zwei"):
        services.draw_group(solo, head)


def test_redraw_only_without_results(tournament, head) -> None:
    group, _ = make_group(tournament, 12, system="double_ko")
    services.draw_group(group, head, seed=3)
    assert not results.has_decided_bout(group)  # Freilose zählen nicht als Ergebnis
    services.draw_group(group, head, seed=4)
    m = group.matches.filter(status=MatchStatus.READY).first()
    m.winner, m.status, m.result = m.white, MatchStatus.DONE, "ippon"
    m.save()
    systems.advance(m)
    with pytest.raises(services.DrawLocked):
        services.draw_group(group, head)
    with pytest.raises(services.DrawLocked):
        services.undo_draw(group, head)
    with pytest.raises(services.DrawLocked):
        services.set_draw_options(group, "pool", "", head)
    group.refresh_from_db()
    assert group.draw_seed == 4


def test_draw_locks_group_editing(tournament, head) -> None:
    group, people = make_group(tournament, 4)
    other = Group.objects.create(tournament=tournament, name="Gruppe 2")
    services.draw_group(group, head, seed=1)
    with pytest.raises(services.GroupLocked):
        services.move(people[0], other, head)


def test_set_draw_options_validates(tournament, head) -> None:
    group, _ = make_group(tournament, 6)
    services.set_draw_options(group, "double_ko", "clubs", head)
    group.refresh_from_db()
    assert (group.system, group.draw_mode) == ("double_ko", "clubs")
    with pytest.raises(ValueError):
        services.set_draw_options(group, "swiss", "", head)
    services.draw_group(group, head, seed=2)
    assert group.matches.filter(bracket="main").exists()
    assert TournamentLog.objects.get(action="group_drawn").changes["draw_mode"] == "clubs"


def test_group_card_draw_actions(client, head, tournament) -> None:
    group, _ = make_group(tournament, 4)
    client.force_login(head)
    url = reverse("tournament_group_action", args=[tournament.pk, group.pk])
    response = client.post(url, {"action": "draw", "system": "", "draw_mode": "random"}, follow=True)
    page = response.content.decode()
    assert response.status_code == 200 and group.matches.count() == 6
    assert "Auslosung zurücknehmen" in page and "Runde 1" in page
    group.refresh_from_db()
    assert group.draw_mode == "random"
    client.post(url, {"action": "undo_draw"})
    assert not group.matches.exists()


def test_group_draw_needs_manage_events(client, tournament, trainer) -> None:
    group, _ = make_group(tournament, 4)
    client.force_login(trainer)
    response = client.post(reverse("tournament_group_action", args=[tournament.pk, group.pk]), {"action": "draw"})
    assert response.status_code == 403 and not group.matches.exists()


def test_failed_draw_keeps_options(client, head, tournament) -> None:
    group, _ = make_group(tournament, 1)
    client.force_login(head)
    url = reverse("tournament_group_action", args=[tournament.pk, group.pk])
    response = client.post(url, {"action": "draw", "system": "double_ko", "draw_mode": "clubs"}, follow=True)
    assert "mindestens zwei Wettkämpfer" in response.content.decode()
    group.refresh_from_db()
    assert (group.system, group.draw_mode) == ("", "")
    assert not TournamentLog.objects.filter(action="group_options").exists()


def test_draw_group_with_mat_puts_fights_in_queue(tournament, head) -> None:
    from portal.tournament import schedule

    group, _people = make_group(tournament, 3)
    group.mat = 2
    group.save()
    services.draw_group(group, head, seed=5)
    assert {m.group_id for m in schedule.queue(tournament, 2)} == {group.pk}
    assert len(schedule.queue(tournament, 2)) == 3 and all(m.order for m in schedule.queue(tournament, 2))
    services.undo_draw(group, head)
    assert schedule.queue(tournament, 2) == []
    services.draw_group(group, head, seed=6)
    assert len(schedule.queue(tournament, 2)) == 3
