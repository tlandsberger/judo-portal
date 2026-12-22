from __future__ import annotations

import pytest
from django.urls import reverse

from portal.events.tests.conftest import make_occurrence
from portal.tournament import schedule, services
from portal.tournament.models import AgeClass, Competitor, Group, Match, MatchStatus, Tournament


@pytest.fixture
def tournament(head) -> Tournament:
    return services.create_for_occurrence(make_occurrence().pk, head)


def pool_group(t: Tournament, name: str, n: int, **extra) -> tuple[Group, list[Competitor]]:
    g = Group.objects.create(tournament=t, name=name, order=t.groups.count() + 1, number=t.groups.count() + 1, **extra)
    people = [
        Competitor.objects.create(tournament=t, first_name=f"{name}{i}", last_name="M.", group=g) for i in range(n)
    ]
    return g, people


def bouts(g: Group, people: list[Competitor], count: int) -> list[Match]:
    out = []
    pairs = [(a, b) for i, a in enumerate(people) for b in people[i + 1 :]]
    for k in range(count):
        a, b = pairs[k % len(pairs)] if people else (None, None)
        out.append(
            Match.objects.create(group=g, bracket="pool", round=k + 1, white=a, blue=b, status=MatchStatus.READY)
        )
    return out


def test_mats_balanced(tournament) -> None:
    tournament.mats = 2
    tournament.save()
    counts = [6, 6, 3, 3, 10, 10]
    for i, n in enumerate(counts):
        g, people = pool_group(tournament, f"G{i}", 4)
        bouts(g, people, n)
    schedule.assign_mats(tournament)
    sums = {1: 0, 2: 0}
    for g in tournament.groups.all():
        assert g.mat in (1, 2)
        sums[g.mat] += g.matches.count()
        assert set(g.matches.values_list("mat", flat=True)) == {g.mat}
    assert abs(sums[1] - sums[2]) <= max(counts)
    assert sums[1] + sums[2] == sum(counts)


def test_assign_mats_keeps_existing_and_uses_fight_time(tournament) -> None:
    tournament.mats = 2
    tournament.save()
    long = AgeClass.objects.create(tournament=tournament, name="Lang", fight_seconds=600)
    g1, p1 = pool_group(tournament, "Fest", 4, mat=2)
    bouts(g1, p1, 2)
    g2, p2 = pool_group(tournament, "Lang", 4, age_class=long)
    bouts(g2, p2, 2)
    g3, p3 = pool_group(tournament, "Kurz", 4)
    bouts(g3, p3, 2)
    schedule.assign_mats(tournament)
    for g in (g1, g2, g3):
        g.refresh_from_db()
    assert g1.mat == 2
    assert g2.mat == 1  # Matte 1 ist leer
    assert g3.mat == 2  # Matte 2 (2 x 3 min) ist leichter als Matte 1 (2 x 11 min)
    assert schedule.match_seconds(g2) == 660 and schedule.match_seconds(g1) == 240


def test_min_rest_respected(tournament) -> None:
    tournament.mats = 1
    tournament.settings = {**tournament.settings, "min_rest": 2}
    tournament.save()
    from portal.tournament import systems

    for name in "ABC":
        g, people = pool_group(tournament, name, 4)
        systems.build(g, people)
    schedule.assign_mats(tournament)
    schedule.order(tournament)
    queue = schedule.queue(tournament, 1)
    assert [m.order for m in queue] == list(range(1, 19))
    for i, m in enumerate(queue):
        for later in queue[i + 1 : i + 3]:
            assert not {m.white_id, m.blue_id} & {later.white_id, later.blue_id}


def test_order_idempotent_skips_done_and_planned(tournament) -> None:
    g, people = pool_group(tournament, "G", 4, mat=1)
    ms = bouts(g, people, 3)
    ms[0].status = MatchStatus.DONE
    ms[0].order = 1
    ms[0].mat = 1
    ms[0].save()
    planned = Match.objects.create(group=g, bracket="final", round=1, status=MatchStatus.PLANNED)
    schedule.order(tournament)
    first = {m.pk: (m.mat, m.order) for m in Match.objects.all()}
    schedule.order(tournament)
    assert first == {m.pk: (m.mat, m.order) for m in Match.objects.all()}
    assert first[ms[0].pk] == (1, 1)
    assert first[planned.pk][1] is None
    assert sorted(first[m.pk][1] for m in ms[1:]) == [2, 3]


def test_longest_rest_when_nobody_rested(tournament) -> None:
    tournament.settings = {**tournament.settings, "min_rest": 5}
    tournament.save()
    g, people = pool_group(tournament, "G", 3, mat=1)
    bouts(g, people, 3)  # nur drei Kämpfer: Ruhe unmöglich
    schedule.order(tournament)
    assert sorted(g.matches.values_list("order", flat=True)) == [1, 2, 3]


def test_schedule_page_and_actions(tournament, client, head) -> None:
    client.force_login(head)
    tournament.mats = 2
    tournament.save()
    g, people = pool_group(tournament, "Gruppe X", 3)
    bouts(g, people, 3)
    url = reverse("tournament_schedule", args=[tournament.pk])
    client.post(url, {"action": "assign"})
    g.refresh_from_db()
    assert g.mat in (1, 2)
    page = client.get(url).content.decode()
    assert "Gruppe X" in page and "Matte 1" in page and "Matte 2" in page
    other = 2 if g.mat == 1 else 1
    client.post(url, {"action": "set_mat", "group": g.pk, "mat": other})
    g.refresh_from_db()
    assert g.mat == other
    assert set(g.matches.values_list("mat", flat=True)) == {other}
    client.post(url, {"action": "set_mat", "group": g.pk, "mat": 9})
    g.refresh_from_db()
    assert g.mat == other
    assert client.post(url, {"action": "order"}).status_code == 302
    assert client.post(url, {"action": "bogus"}).status_code == 400


def test_schedule_badges(tournament, client, head) -> None:
    client.force_login(head)
    g, people = pool_group(tournament, "G", 2, mat=1)
    other = Competitor.objects.create(tournament=tournament, first_name="Fremd", last_name="M.")
    services.add_friendly(g, people[0], other, head)
    Match.objects.create(group=g, bracket="final", round=1, status=MatchStatus.PLANNED, mat=1)
    schedule.order(tournament)
    page = client.get(reverse("tournament_schedule", args=[tournament.pk])).content.decode()
    assert "Freundschaftskampf" in page and "offen" in page


def test_planned_matches_get_group_mat(tournament) -> None:
    from portal.tournament import draw, systems

    g, people = pool_group(tournament, "K", 4, mat=1, system="double_ko")
    systems.build(g, draw.order(people, "random", 1))
    Match.objects.filter(group=g).update(mat=None)
    schedule.order(tournament)
    open_matches = g.matches.filter(status__in=("planned", "ready"))
    assert open_matches.filter(status="planned").exists()
    assert set(schedule.queue(tournament, 1)) == set(open_matches)


def test_reorder_respects_decided_matches(tournament) -> None:
    tournament.settings = {**tournament.settings, "min_rest": 1}
    tournament.save()
    g, people = pool_group(tournament, "G", 4, mat=1)
    a, b, c, d = people
    done = Match.objects.create(group=g, bracket="pool", white=a, blue=b, status=MatchStatus.DONE, mat=1, order=1)
    Match.objects.create(group=g, bracket="pool", round=2, white=a, blue=c, status=MatchStatus.READY)
    other = Match.objects.create(group=g, bracket="pool", round=3, white=c, blue=d, status=MatchStatus.READY)
    schedule.order(tournament)
    assert done.order == 1
    assert schedule.queue(tournament, 1)[0] == other


def test_history_sorted_by_decided_at(tournament) -> None:
    """Die Pause zählt nach dem Zeitpunkt der Entscheidung, nicht nach der Reihenfolge im Plan."""
    from datetime import timedelta

    from django.utils import timezone

    tournament.settings = {**tournament.settings, "min_rest": 1}
    tournament.save()
    g, people = pool_group(tournament, "H", 6, mat=1)
    a, b, c, d, e, f = people
    now = timezone.now()
    Match.objects.create(
        group=g, bracket="pool", white=a, blue=b, status=MatchStatus.DONE, mat=1, order=2, decided_at=now
    )
    Match.objects.create(
        group=g,
        bracket="pool",
        round=2,
        white=c,
        blue=d,
        status=MatchStatus.DONE,
        mat=1,
        order=1,
        decided_at=now + timedelta(minutes=5),
    )
    Match.objects.create(group=g, bracket="pool", round=3, white=c, blue=e, status=MatchStatus.READY)
    rested = Match.objects.create(group=g, bracket="pool", round=4, white=a, blue=f, status=MatchStatus.READY)
    schedule.order(tournament)
    # zuletzt entschieden ist c–d (obwohl Reihenfolge 1): a hat länger Pause als c
    assert schedule.queue(tournament, 1)[0] == rested


def test_history_ignores_fusen_and_kiken(tournament) -> None:
    from django.utils import timezone

    tournament.settings = {**tournament.settings, "min_rest": 1}
    tournament.save()
    g, people = pool_group(tournament, "F", 4, mat=1)
    a, b, c, d = people
    Match.objects.create(
        group=g,
        bracket="pool",
        white=a,
        blue=b,
        status=MatchStatus.DONE,
        result="fusen",
        winner=a,
        mat=1,
        order=1,
        decided_at=timezone.now(),
    )
    first = Match.objects.create(group=g, bracket="pool", round=2, white=a, blue=c, status=MatchStatus.READY)
    Match.objects.create(group=g, bracket="pool", round=3, white=b, blue=d, status=MatchStatus.READY)
    schedule.order(tournament)
    # a hat nicht gekämpft: sein Kampf darf gleich als nächster kommen
    assert schedule.queue(tournament, 1)[0] == first
