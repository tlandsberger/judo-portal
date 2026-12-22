from __future__ import annotations

from decimal import Decimal

import pytest
from django.urls import reverse

from portal.events.tests.conftest import make_occurrence
from portal.tournament import classes, competitors, services
from portal.tournament.models import AgeClass, Competitor, CompetitorStatus, Group, Tournament, TournamentLog


@pytest.fixture
def tournament(head) -> Tournament:
    return services.create_for_occurrence(make_occurrence().pk, head)


def make(t: Tournament, first: str, year: int, kg: str | None, gender: str = "m", **extra) -> Competitor:
    return Competitor.objects.create(
        tournament=t,
        first_name=first,
        last_name="M.",
        birth_year=year,
        gender=gender,
        reported_kg=None if kg is None else Decimal(kg),
        **extra,
    )


def members(group: Group) -> set[str]:
    return set(group.members.values_list("first_name", flat=True))


def test_apply_proposal_keeps_fixed_groups(tournament, head) -> None:
    a = make(tournament, "A", 2015, "30")
    for n in "BCD":
        make(tournament, n, 2015, "30")
    make(tournament, "X", 2015, "31")
    make(tournament, "Y", 2015, "32")
    services.apply_proposal(tournament, head)
    keep = Group.objects.get(members=a)
    keep_members = members(keep)
    services.set_fixed(keep, True, head)
    # Neue Wettkämpfer kommen dazu; die festgehaltene Gruppe bleibt, wie sie ist
    z = make(tournament, "Z", 2015, "30")
    services.apply_proposal(tournament, head)
    keep.refresh_from_db()
    assert members(keep) == keep_members and keep.fixed
    z.refresh_from_db()
    assert z.group is not None and z.group_id != keep.pk
    assert sorted(tournament.groups.values_list("number", flat=True)) == list(range(1, tournament.groups.count() + 1))
    assert not Competitor.objects.filter(tournament=tournament, group__isnull=True, status="present").exists()


def test_groups_with_matches_untouched(tournament, head, monkeypatch) -> None:
    for n in "ABCD":
        make(tournament, n, 2015, "30")
    services.apply_proposal(tournament, head)
    locked = tournament.groups.get()
    before = members(locked)
    monkeypatch.setattr(Group, "_has_matches", lambda self: self.pk == locked.pk)
    make(tournament, "E", 2015, "30")
    services.apply_proposal(tournament, head)
    assert not locked.fixed
    assert Group.objects.filter(pk=locked.pk).exists() and members(locked) == before
    assert tournament.groups.count() == 2


def test_move_split_merge_logged(tournament, head) -> None:
    ben = make(tournament, "Ben", 2015, "30")
    for n in "CDE":
        make(tournament, n, 2015, "31")
    for n in "FGH":
        make(tournament, n, 2012, "50")
    services.apply_proposal(tournament, head)
    g1, g2 = Group.objects.get(members=ben), Group.objects.exclude(members=ben).get()
    services.move(ben, g2, head)
    assert g2.members.count() == 4 and g1.members.count() == 3
    assert TournamentLog.objects.filter(action="competitor_moved", summary="Ben M. → " + g2.name).exists()
    new = services.split(g2, [ben.pk], head)
    assert members(new) == {"Ben"} and g2.members.count() == 3
    assert new.number == tournament.groups.count()
    merged = services.merge(g1, new, head)
    assert merged.members.count() == 4 and not Group.objects.filter(pk=new.pk).exists()
    assert TournamentLog.objects.filter(action__in=["group_split", "group_merged"]).count() == 2
    services.move(ben, None, head)
    assert ben.group is None


def test_split_needs_a_proper_subset(tournament, head) -> None:
    for n in "ABC":
        make(tournament, n, 2015, "30")
    services.apply_proposal(tournament, head)
    group = tournament.groups.get()
    with pytest.raises(ValueError):
        services.split(group, [], head)
    with pytest.raises(ValueError):
        services.split(group, list(group.members.values_list("pk", flat=True)), head)


def test_absent_and_withdrawn_stay_out(tournament, head) -> None:
    make(tournament, "A", 2015, "30")
    gone = make(tournament, "B", 2015, "30", status=CompetitorStatus.ABSENT)
    services.apply_proposal(tournament, head)
    gone.refresh_from_db()
    assert gone.group is None


def test_official_classes_named_by_class(tournament, head) -> None:
    classes.load_template(tournament)
    tournament.age_classes.update(mode="official")
    year = tournament.day.year - 12  # U13
    make(tournament, "A", year, "30.0")
    make(tournament, "B", year, "60.0", gender="w")
    make(tournament, "C", year, None)
    services.apply_proposal(tournament, head)
    names = set(tournament.groups.values_list("name", flat=True))
    assert any(n.startswith("Jungen U13 −") for n in names)
    assert any(n.startswith("Mädchen U13 ") for n in names)
    assert any(n.startswith("Offen U13") or n.startswith("Jungen U13 ohne") for n in names)
    assert AgeClass.objects.filter(tournament=tournament).exists()


def test_card_shows_span_and_flags(client, head, tournament) -> None:
    make(tournament, "A", 2015, "31.2")
    make(tournament, "B", 2016, "34.8")
    make(tournament, "Solo", 1990, "80")
    services.apply_proposal(tournament, head)
    client.force_login(head)
    page = client.get(reverse("tournament_groups", args=[tournament.pk])).content.decode()
    assert "2015–2016" in page
    assert "31,2–34,8 kg (11 %)" in page
    assert "Einzelgruppe" in page and "Freundschaftskämpfe vorschlagen" in page
    assert "Ohne Gruppe" in page and "festhalten" in page


def test_weight_change_after_grouping_flagged(client, head, tournament) -> None:
    anna = make(tournament, "Anna", 2015, "30")
    services.apply_proposal(tournament, head)
    competitors.weigh(anna, Decimal("30.0"), head)  # gleiches Gewicht wie gemeldet
    anna.refresh_from_db()
    assert not anna.weight_changed_after_grouping
    competitors.weigh(anna, Decimal("31.5"), head)
    anna.refresh_from_db()
    assert anna.weight_changed_after_grouping and anna.group is not None
    client.force_login(head)
    page = client.get(reverse("tournament_groups", args=[tournament.pk])).content.decode()
    assert "Gewicht nach Einteilung geändert" in page
    competitors.weigh(anna, Decimal("31.5"), head)
    anna.refresh_from_db()
    assert anna.weight_changed_after_grouping  # unverändert, Einteilung bleibt
    services.move(anna, None, head)
    anna.refresh_from_db()
    assert not anna.weight_changed_after_grouping


def test_moving_into_group_with_matches_refused(client, head, tournament, monkeypatch) -> None:
    a = make(tournament, "A", 2015, "30")
    b = make(tournament, "B", 2012, "50")
    services.apply_proposal(tournament, head)
    a.refresh_from_db(), b.refresh_from_db()
    ga, gb = a.group_id, b.group_id
    locked = Group.objects.get(pk=gb)
    monkeypatch.setattr(Group, "_has_matches", lambda self: self.pk == gb)
    with pytest.raises(services.GroupLocked, match="erst Auslosung zurücknehmen"):
        services.move(a, locked, head)
    client.force_login(head)
    url = reverse("tournament_move", args=[tournament.pk])
    response = client.post(url, {"competitor": a.pk, "group": gb}, follow=True)
    assert "Gruppe hat schon Kämpfe – erst Auslosung zurücknehmen" in response.content.decode()
    # auch heraus aus der Gruppe mit Kämpfen
    response = client.post(url, {"competitor": b.pk, "group": ga}, headers={"X-Requested-With": "fetch"})
    assert response.status_code == 409
    a.refresh_from_db(), b.refresh_from_db()
    assert (a.group_id, b.group_id) == (ga, gb)


def test_move_view_returns_both_cards(client, head, tournament) -> None:
    a = make(tournament, "A", 2015, "30")
    make(tournament, "B", 2012, "50")
    services.apply_proposal(tournament, head)
    a.refresh_from_db()
    target = Group.objects.exclude(pk=a.group_id).get()
    source = a.group_id
    client.force_login(head)
    response = client.post(
        reverse("tournament_move", args=[tournament.pk]),
        {"competitor": a.pk, "group": target.pk},
        headers={"X-Requested-With": "fetch"},
    )
    body = response.content.decode()
    assert response.status_code == 200 and f'id="group-{target.pk}"' in body and f'id="group-{source}"' in body
    a.refresh_from_db()
    assert a.group_id == target.pk


def test_group_actions_view(client, head, tournament) -> None:
    for n in "ABC":
        make(tournament, n, 2015, "30")
    services.apply_proposal(tournament, head)
    group = tournament.groups.get()
    client.force_login(head)
    url = reverse("tournament_group_action", args=[tournament.pk, group.pk])
    client.post(url, {"action": "fix"})
    group.refresh_from_db()
    assert group.fixed
    ids = list(group.members.values_list("pk", flat=True))[:1]
    client.post(url, {"action": "split", "competitor": ids})
    assert tournament.groups.count() == 2


def test_groups_page_only_for_event_managers(client, trainer, tournament) -> None:
    url = reverse("tournament_groups", args=[tournament.pk])
    assert client.get(url).status_code == 302
    client.force_login(trainer)
    assert client.get(url).status_code == 403
    assert client.post(url).status_code == 403


def test_merge_message_uses_renamed_group(client, tournament, head) -> None:
    groups = [Group.objects.create(tournament=tournament, number=n, order=n, name=f"Gruppe {n}") for n in (1, 2, 3)]
    for g in groups:
        make(tournament, f"K{g.number}", 2015, "30", group=g)
    client.force_login(head)
    response = client.post(
        reverse("tournament_group_action", args=[tournament.pk, groups[2].pk]),
        {"action": "merge", "other": groups[0].pk},
        follow=True,
    )
    assert "Gruppe 1 in Gruppe 2 zusammengelegt." in response.content.decode()
