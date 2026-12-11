from __future__ import annotations

import pytest
from django.db.models import Q
from django.urls import reverse

from portal.events.tests.conftest import make_occurrence
from portal.tournament import competitors, devices, results, services, systems
from portal.tournament.models import (
    Competitor,
    CompetitorStatus,
    Group,
    Match,
    MatchBracket,
    MatchStatus,
    Tournament,
    TournamentLog,
)


@pytest.fixture
def tournament(head) -> Tournament:
    return services.create_for_occurrence(make_occurrence().pk, head)


def make_group(t: Tournament, n: int, system: str = "") -> tuple[Group, list[Competitor]]:
    group = Group.objects.create(tournament=t, name=f"Gruppe {t.groups.count() + 1}", system=system)
    people = [
        Competitor.objects.create(tournament=t, first_name=f"K{i:02d}", last_name="M.", club=f"Verein {i}", group=group)
        for i in range(n)
    ]
    systems.build(group, people)
    return group, people


def bout(group: Group, a: Competitor, b: Competitor) -> Match:
    return group.matches.get(Q(white=a, blue=b) | Q(white=b, blue=a), friendly=False)


def run(group: Group, people: list[Competitor], by) -> None:
    """Alle bereiten Kämpfe entscheiden (niedrigerer Index gewinnt mit Ippon), bis keiner mehr bereit ist."""
    rank = {p.pk: i for i, p in enumerate(people)}
    while (m := group.matches.filter(status=MatchStatus.READY, friendly=False).order_by("pk").first()) is not None:
        winner = m.white if rank[m.white_id] < rank[m.blue_id] else m.blue
        results.record(m, winner, "ippon", by)


def places(group: Group) -> list[tuple[int, int]]:
    return [(p.place, p.competitor.pk) for p in results.placements(group)]


def test_record_writes_points_and_logs(tournament, head) -> None:
    group, (a, b, _c) = make_group(tournament, 3)
    m = bout(group, a, b)
    results.record(m, b, "wazaari", head)
    m.refresh_from_db()
    assert m.status == MatchStatus.DONE and m.winner_id == b.pk and m.result == "wazaari"
    assert m.decided_at is not None
    winner_points = m.white_points if m.white_id == b.pk else m.blue_points
    loser_points = m.blue_points if m.white_id == b.pk else m.white_points
    assert (winner_points, loser_points) == (1, 0)
    assert TournamentLog.objects.filter(tournament=tournament, action="match_result").exists()
    assert [results.POINTS[r] for r in ("ippon", "hansoku", "fusen", "kiken", "wazaari", "yuko_decision")] == [
        10,
        10,
        10,
        10,
        1,
        0,
    ]


def test_record_validates(tournament, head) -> None:
    group, (a, b, c) = make_group(tournament, 3)
    m = bout(group, a, b)
    with pytest.raises(ValueError):
        results.record(m, c, "ippon", head)  # nicht im Kampf
    with pytest.raises(ValueError):
        results.record(m, a, "draw", head)  # Unentschieden nur im Freundschaftskampf
    with pytest.raises(ValueError):
        results.record(m, a, "", head)
    results.record(m, a, "ippon", head)
    with pytest.raises(ValueError):
        results.record(m, a, "ippon", head)  # schon entschieden: korrigieren


def test_pool_ranking_wins_then_points_then_direct(tournament, head) -> None:
    group, (a, b, c, d) = make_group(tournament, 4)
    for x in (b, c, d):
        results.record(bout(group, a, x), a, "ippon", head)
    results.record(bout(group, b, c), b, "wazaari", head)
    results.record(bout(group, c, d), c, "wazaari", head)
    results.record(bout(group, d, b), d, "ippon", head)
    placed = results.placements(group)
    assert [(p.place, p.competitor, p.wins, p.points) for p in placed] == [
        (1, a, 3, 30),
        (2, d, 1, 10),  # gleiche Siege, mehr Punkte
        (3, b, 1, 1),  # gleiche Siege und Punkte: direkter Vergleich gegen c
        (4, c, 1, 1),
    ]
    assert not any(p.playoff for p in placed)


def test_three_way_tie_flagged(tournament, head, client) -> None:
    group, (a, b, c) = make_group(tournament, 3)
    results.record(bout(group, a, b), a, "ippon", head)
    results.record(bout(group, b, c), b, "ippon", head)
    # noch nicht fertig: kein Hinweis
    assert not any(p.playoff for p in results.placements(group))
    results.record(bout(group, c, a), c, "ippon", head)
    placed = results.placements(group)
    assert [p.place for p in placed] == [1, 1, 1]
    assert all(p.playoff for p in placed)
    client.force_login(head)
    body = client.get(reverse("tournament_results", args=[tournament.pk])).content.decode()
    assert systems.PLAYOFF_NEEDED in body


def test_friendly_not_in_ranking(tournament, head) -> None:
    group, (a, b, c) = make_group(tournament, 3)
    friendly = services.add_friendly(group, b, c, head)
    results.record(friendly, b, "ippon", head)
    other = services.add_friendly(group, a, b, head)
    results.record(other, None, "draw", head)
    other.refresh_from_db()
    assert other.status == MatchStatus.DONE and other.winner_id is None and other.result == "draw"
    assert {p.competitor.pk: p.wins for p in results.placements(group)} == {a.pk: 0, b.pk: 0, c.pk: 0}
    results.record(bout(group, a, b), a, "ippon", head)
    results.record(bout(group, a, c), a, "ippon", head)
    results.record(bout(group, b, c), c, "ippon", head)
    assert places(group) == [(1, a.pk), (2, c.pk), (3, b.pk)]


def test_ko_placements_from_bracket(tournament, head) -> None:
    group, people = make_group(tournament, 8, system="prepool")
    run(group, people, head)
    # A1 = 0, A2 = 2, B1 = 1, B2 = 3; Finale 0 gegen 1
    assert places(group) == [(1, people[0].pk), (2, people[1].pk), (3, people[2].pk), (3, people[3].pk)]
    placed = results.placements(group)
    assert placed[0].wins == 5 and placed[0].points == 50  # 3 Pool-Siege, Halbfinale, Finale

    group2, people2 = make_group(tournament, 12, system="double_ko")
    run(group2, people2, head)
    got = places(group2)
    assert [p for p, _ in got] == [1, 2, 3, 3, 5, 5, 7, 7]
    assert got[0] == (1, people2[0].pk) and got[1] == (2, people2[1].pk)
    assert all(p.competitor.status == CompetitorStatus.PRESENT for p in results.placements(group2))


def test_pair_placements(tournament, head) -> None:
    group, (a, b) = make_group(tournament, 2)
    first, second, third = systems.sorted_matches(group.matches.all())
    results.record(first, a, "ippon", head)
    results.record(second, b, "wazaari", head)
    third.refresh_from_db()
    assert third.status == MatchStatus.READY  # bei 1:1 der dritte Kampf
    results.record(third, b, "yuko_decision", head)
    assert places(group) == [(1, b.pk), (2, a.pk)]


def _r1(group: Group) -> list[Match]:
    return list(group.matches.filter(bracket=MatchBracket.MAIN, round=1).order_by("slot"))


def test_withdrawal_gives_fusen_and_advances(tournament, head) -> None:
    """Review Focus 4: Doppel-K.-o. mit 8, Setzliste i -> Position bitrev(i): Runde 1 (0,4), (2,6), (1,5), (3,7);
    Trostrunde B aus den Verlierern von (0,4) und (2,6)."""
    group, p = make_group(tournament, 8, system="double_ko")
    m0, m1, _, _ = _r1(group)
    assert {m0.white_id, m0.blue_id} == {p[0].pk, p[4].pk} and {m1.white_id, m1.blue_id} == {p[2].pk, p[6].pk}
    results.record(m0, p[0], "ippon", head)
    competitors.set_status(p[2], CompetitorStatus.ABSENT, head)
    m1.refresh_from_db()
    assert m1.status == MatchStatus.DONE and m1.winner_id == p[6].pk and m1.result == "fusen"
    assert (m1.white_points if m1.white_id == p[6].pk else m1.blue_points) == 10
    semi = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    assert semi.status == MatchStatus.READY and {semi.white_id, semi.blue_id} == {p[0].pk, p[6].pk}
    # der Ausgefallene kommt nicht als Kämpfer in die Trostrunde: der Kampf ist sofort für den Gegner entschieden
    rep = group.matches.get(bracket=MatchBracket.REP_B, round=1)
    assert rep.status == MatchStatus.DONE and rep.winner_id == p[4].pk and rep.result == "fusen"
    assert {rep.white_id, rep.blue_id} == {p[2].pk, p[4].pk}
    assert TournamentLog.objects.filter(tournament=tournament, action="match_withdrawal").count() == 2


def test_withdrawal_after_bout_gives_kiken(tournament, head) -> None:
    group, p = make_group(tournament, 8, system="double_ko")
    m0, m1, _, _ = _r1(group)
    results.record(m0, p[0], "ippon", head)
    results.record(m1, p[6], "ippon", head)
    competitors.set_status(p[0], CompetitorStatus.WITHDRAWN, head)
    semi = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    assert semi.status == MatchStatus.DONE and semi.winner_id == p[6].pk and semi.result == "kiken"
    final = group.matches.get(bracket=MatchBracket.FINAL)
    assert final.white_id == p[6].pk
    # der Verlierer des Halbfinales (ausgefallen) wird im Kampf um Platz 3 sofort entschieden, sobald er feststeht
    run(group, p, head)
    bronze = group.matches.get(bracket=MatchBracket.BRONZE, blue_id=p[0].pk)
    assert bronze.status == MatchStatus.DONE and bronze.result == "kiken" and bronze.winner_id == bronze.white_id


def test_withdrawal_in_pool_decides_remaining(tournament, head) -> None:
    group, (a, b, c, d) = make_group(tournament, 4)
    results.record(bout(group, a, b), a, "wazaari", head)
    friendly = services.add_friendly(group, a, c, head)
    competitors.set_status(a, CompetitorStatus.WITHDRAWN, head)
    played = bout(group, a, b)
    assert played.winner_id == a.pk and played.result == "wazaari"  # Entschiedenes bleibt
    for other in (c, d):
        m = bout(group, a, other)
        assert m.status == MatchStatus.DONE and m.winner_id == other.pk and m.result == "kiken"
    friendly.refresh_from_db()
    assert friendly.status == MatchStatus.VOID
    assert bout(group, b, c).status == MatchStatus.READY
    # zurück auf „dabei“ nach der Auslosung geht nicht und ändert keine Ergebnisse
    with pytest.raises(ValueError, match="nicht zurücknehmen"):
        competitors.set_status(a, CompetitorStatus.PRESENT, head)
    assert bout(group, a, c).winner_id == c.pk


def test_correction_blocked_after_next_bout(tournament, head) -> None:
    group, p = make_group(tournament, 8, system="double_ko")
    m0, m1, _, _ = _r1(group)
    results.record(m0, p[0], "ippon", head)
    results.record(m1, p[6], "ippon", head)
    # Folgekämpfe ohne Ergebnis: Korrektur geht, Halbfinale und Trostrunde werden neu besetzt
    results.correct(m0, p[4], "wazaari", head)
    m0.refresh_from_db()
    assert m0.winner_id == p[4].pk and m0.result == "wazaari"
    assert (m0.white_points if m0.white_id == p[4].pk else m0.blue_points) == 1
    assert (m0.blue_points if m0.white_id == p[4].pk else m0.white_points) == 0
    semi = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    assert {semi.white_id, semi.blue_id} == {p[4].pk, p[6].pk}
    rep = group.matches.get(bracket=MatchBracket.REP_B, round=1)
    assert {rep.white_id, rep.blue_id} == {p[0].pk, p[2].pk}
    assert TournamentLog.objects.filter(tournament=tournament, action="match_corrected").exists()
    results.record(semi, p[6], "ippon", head)
    with pytest.raises(results.CorrectionBlocked):
        results.correct(m0, p[0], "ippon", head)
    m0.refresh_from_db()
    assert m0.winner_id == p[4].pk


def test_correct_pair_revives_third_bout(tournament, head) -> None:
    group, (a, b) = make_group(tournament, 2)
    first, second, third = systems.sorted_matches(group.matches.all())
    results.record(first, a, "ippon", head)
    results.record(second, a, "ippon", head)
    third.refresh_from_db()
    assert third.status == MatchStatus.VOID
    results.correct(second, b, "ippon", head)
    third.refresh_from_db()
    assert third.status == MatchStatus.READY


def test_correct_prepool_blocked_after_semi(tournament, head) -> None:
    group, p = make_group(tournament, 6, system="prepool")  # Pools à 3: A = 0, 2, 4; B = 1, 3, 5
    run(group, p, head)
    # Halbfinale entschieden -> Pool-Korrektur gesperrt
    with pytest.raises(results.CorrectionBlocked):
        results.correct(bout(group, p[0], p[2]), p[2], "ippon", head)


def test_scale_device_cannot_record(client, tournament, head) -> None:
    group, (a, b, _c) = make_group(tournament, 3)
    m = bout(group, a, b)
    device = devices.create(tournament, "scale", by=head)
    client.post(reverse("tournament_pair_token", args=[device.token]))
    url = reverse("tournament_result", args=[tournament.pk, m.pk])
    assert client.get(url).status_code == 403
    assert client.post(url, {"winner": "white", "result": "ippon"}).status_code == 403
    m.refresh_from_db()
    assert m.status == MatchStatus.READY


def test_result_view_records(client, tournament, head) -> None:
    group, (a, b, _c) = make_group(tournament, 3)
    m = bout(group, a, b)
    client.force_login(head)
    url = reverse("tournament_result", args=[tournament.pk, m.pk])
    body = client.get(url).content.decode()
    assert str(m.white) in body and m.white.club in body and "Fusen-gachi" in body
    assert "Unentschieden" not in body
    response = client.post(url, {"winner": "blue", "result": "hansoku"})
    assert response.status_code == 302
    m.refresh_from_db()
    assert m.winner_id == m.blue_id and m.result == "hansoku" and m.blue_points == 10
    # zweites Absenden korrigiert
    client.post(url, {"winner": "white", "result": "ippon"})
    m.refresh_from_db()
    assert m.winner_id == m.white_id and m.blue_points == 0 and m.white_points == 10
    # ohne Sieger kein Ergebnis
    response = client.post(url, {"result": "ippon"})
    assert response.status_code == 200


def test_result_view_draw_only_friendly(client, tournament, head) -> None:
    group, (a, b, c) = make_group(tournament, 3)
    friendly = services.add_friendly(group, a, b, head)
    client.force_login(head)
    url = reverse("tournament_result", args=[tournament.pk, friendly.pk])
    assert "Unentschieden" in client.get(url).content.decode()
    assert client.post(url, {"result": "draw"}).status_code == 302
    friendly.refresh_from_db()
    assert friendly.result == "draw" and friendly.winner_id is None
    m = bout(group, a, c)
    assert client.post(reverse("tournament_result", args=[tournament.pk, m.pk]), {"result": "draw"}).status_code == 200


def test_result_view_rights(client, tournament, trainer, parent, head) -> None:
    group, (a, b, _c) = make_group(tournament, 3)
    m = bout(group, a, b)
    client.force_login(trainer)
    assert client.get(reverse("tournament_result", args=[tournament.pk, m.pk])).status_code == 403
    assert client.get(reverse("tournament_results", args=[tournament.pk])).status_code == 403  # nicht im Team
    client.force_login(parent)
    assert client.get(reverse("tournament_results", args=[tournament.pk])).status_code == 403
    client.logout()
    assert client.get(reverse("tournament_results", args=[tournament.pk])).status_code == 302


def test_schedule_links_result_form(client, tournament, head) -> None:
    group, (_a, _b, _c) = make_group(tournament, 3)
    group.mat = 1
    group.save()
    from portal.tournament import schedule

    schedule.order(tournament)
    client.force_login(head)
    body = client.get(reverse("tournament_schedule", args=[tournament.pk])).content.decode()
    m = group.matches.filter(status=MatchStatus.READY).first()
    assert reverse("tournament_result", args=[tournament.pk, m.pk]) in body


def test_results_page_lists_placements(client, tournament, head) -> None:
    group, (a, b, c) = make_group(tournament, 3)
    results.record(bout(group, a, b), a, "ippon", head)
    results.record(bout(group, a, c), a, "ippon", head)
    results.record(bout(group, b, c), b, "ippon", head)
    client.force_login(head)
    body = client.get(reverse("tournament_results", args=[tournament.pk])).content.decode()
    assert group.name in body and str(a) in body and a.club in body
    assert reverse("tournament_result", args=[tournament.pk, bout(group, a, b).pk]) in body


def _circle(group: Group, x: Competitor, y: Competitor, z: Competitor, by) -> None:
    """Dreier-Gleichstand: x schlägt y, y schlägt z, z schlägt x (alle Ippon)."""
    results.record(bout(group, x, y), x, "ippon", by)
    results.record(bout(group, y, z), y, "ippon", by)
    results.record(bout(group, z, x), z, "ippon", by)


def test_manual_ranking_resolves_pool_tie(tournament, head) -> None:
    group, (a, b, c) = make_group(tournament, 3)
    _circle(group, a, b, c, head)
    assert [(start, {x.pk for x in block}) for start, block in results.tied_blocks(group)] == [(1, {a.pk, b.pk, c.pk})]
    with pytest.raises(ValueError):
        results.set_manual_ranking(group, [a.pk, b.pk], head)  # nicht der ganze Block
    results.set_manual_ranking(group, [c.pk, a.pk, b.pk], head)
    group.refresh_from_db()
    assert group.manual_ranking == [c.pk, a.pk, b.pk]
    assert places(group) == [(1, c.pk), (2, a.pk), (3, b.pk)]
    assert not results.playoff_needed(group)
    assert TournamentLog.objects.filter(tournament=tournament, action="group_manual_ranking").count() == 1
    results.clear_manual_ranking(group, head)
    assert [p.place for p in results.placements(group)] == [1, 1, 1]


def test_manual_ranking_only_within_tied_block(tournament, head) -> None:
    group, (a, b, c, d) = make_group(tournament, 4)
    for x in (b, c, d):
        results.record(bout(group, a, x), a, "ippon", head)
    _circle(group, b, c, d, head)
    with pytest.raises(ValueError):
        results.set_manual_ranking(group, [d.pk, c.pk, b.pk, a.pk], head)
    # eine Reihung, die a nach hinten stellen würde, ändert die klare Reihung nicht
    group.manual_ranking = [d.pk, c.pk, b.pk, a.pk]
    group.save()
    assert places(group) == [(1, a.pk), (2, d.pk), (3, c.pk), (4, b.pk)]


def test_manual_ranking_fills_prepool_semis(client, tournament, head) -> None:
    group, p = make_group(tournament, 6, system="prepool")  # Pool A = 0, 2, 4; Pool B = 1, 3, 5
    _circle(group, p[0], p[2], p[4], head)
    results.record(bout(group, p[1], p[3]), p[1], "ippon", head)
    results.record(bout(group, p[1], p[5]), p[1], "ippon", head)
    results.record(bout(group, p[3], p[5]), p[3], "ippon", head)
    semi_1, semi_2 = group.matches.filter(bracket=MatchBracket.SEMI).order_by("slot")
    assert semi_1.note == systems.PLAYOFF_NEEDED and semi_1.white_id is None
    client.force_login(head)
    body = client.get(reverse("tournament_results", args=[tournament.pk])).content.decode()
    assert results.MANUAL_HINT in body and "Reihung festlegen" in body
    assert results.MANUAL_HINT in client.get(reverse("tournament_groups", args=[tournament.pk])).content.decode()
    url = reverse("tournament_ranking", args=[tournament.pk, group.pk])
    data = {"competitor": [p[0].pk, p[2].pk, p[4].pk], f"place_{p[4].pk}": "1", f"place_{p[0].pk}": "2"}
    data[f"place_{p[2].pk}"] = "2"  # doppelter Platz
    client.post(url, data)
    group.refresh_from_db()
    assert group.manual_ranking == []
    data[f"place_{p[2].pk}"] = "3"
    assert client.post(url, data).status_code == 302
    semi_1.refresh_from_db()
    semi_2.refresh_from_db()
    assert (semi_1.white_id, semi_1.blue_id) == (p[4].pk, p[3].pk)  # A1 – B2
    assert (semi_2.white_id, semi_2.blue_id) == (p[1].pk, p[0].pk)  # B1 – A2
    assert semi_1.note == semi_2.note == "" and semi_1.status == MatchStatus.READY
    results.record(semi_1, p[4], "ippon", head)
    with pytest.raises(results.RankingLocked):
        results.clear_manual_ranking(group, head)


def test_clear_manual_ranking_empties_semi(tournament, head) -> None:
    group, p = make_group(tournament, 6, system="prepool")
    _circle(group, p[0], p[2], p[4], head)
    for x, y in ((p[1], p[3]), (p[1], p[5]), (p[3], p[5])):
        results.record(bout(group, x, y), x, "ippon", head)
    results.set_manual_ranking(group, [p[4].pk, p[0].pk, p[2].pk], head)
    results.clear_manual_ranking(group, head)
    semi_1 = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    assert semi_1.white_id is None and semi_1.note == systems.PLAYOFF_NEEDED
    assert semi_1.status == MatchStatus.PLANNED


def test_ranking_view_needs_manage_events(client, tournament, trainer) -> None:
    group, _ = make_group(tournament, 3)
    client.force_login(trainer)
    assert client.post(reverse("tournament_ranking", args=[tournament.pk, group.pk])).status_code == 403


def test_newly_ready_match_appended_to_mat(tournament, head) -> None:
    from portal.tournament import schedule

    group, p = make_group(tournament, 8, system="double_ko")
    group.mat = 1
    group.save()
    schedule.order(tournament)
    m0, m1, m2, m3 = _r1(group)
    orders = {m.pk: m.order for m in (m0, m1, m2, m3)}
    assert sorted(orders.values()) == [1, 2, 3, 4]
    results.record(m0, p[0], "ippon", head)
    semi = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    assert semi.order is None
    results.record(m1, p[6], "ippon", head)
    semi.refresh_from_db()
    rep = group.matches.get(bracket=MatchBracket.REP_B, round=1)
    assert semi.status == rep.status == MatchStatus.READY
    assert sorted([semi.order, rep.order]) == [5, 6] and semi.mat == rep.mat == 1
    for m in (m2, m3):
        m.refresh_from_db()
        assert m.order == orders[m.pk]  # der übrige Plan bleibt


def _pools_lower_wins(group: Group, people: list[Competitor], by) -> None:
    rank = {p.pk: i for i, p in enumerate(people)}
    for m in group.matches.filter(bracket__in=(MatchBracket.POOL_A, MatchBracket.POOL_B)).order_by("pk"):
        results.record(m, m.white if rank[m.white_id] < rank[m.blue_id] else m.blue, "ippon", by)


def test_correct_prepool_refills_semis(tournament, head) -> None:
    group, p = make_group(tournament, 6, system="prepool")  # Pool A = 0, 2, 4; Pool B = 1, 3, 5
    group.mat = 1
    group.save()
    _pools_lower_wins(group, p, head)
    semi_1, semi_2 = group.matches.filter(bracket=MatchBracket.SEMI).order_by("slot")
    assert (semi_1.white_id, semi_2.blue_id) == (p[0].pk, p[2].pk)
    results.correct(bout(group, p[0], p[2]), p[2], "ippon", head)  # jetzt A1 = 2, A2 = 0
    semi_1.refresh_from_db()
    semi_2.refresh_from_db()
    assert (semi_1.white_id, semi_1.blue_id) == (p[2].pk, p[3].pk)
    assert (semi_2.white_id, semi_2.blue_id) == (p[1].pk, p[0].pk)
    assert semi_1.status == semi_2.status == MatchStatus.READY


def test_ko_correction_same_winner_not_blocked(tournament, head) -> None:
    group, p = make_group(tournament, 8, system="double_ko")
    m0, m1, _, _ = _r1(group)
    results.record(m0, p[0], "wazaari", head)
    results.record(m1, p[6], "ippon", head)
    semi = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    results.record(semi, p[6], "ippon", head)
    results.correct(m0, p[0], "ippon", head)  # nur die Wertung ändert sich
    m0.refresh_from_db()
    semi.refresh_from_db()
    assert m0.result == "ippon" and (m0.white_points if m0.white_id == p[0].pk else m0.blue_points) == 10
    assert semi.status == MatchStatus.DONE and semi.winner_id == p[6].pk
    with pytest.raises(results.CorrectionBlocked):
        results.correct(m0, p[4], "ippon", head)


def test_pool_correction_same_winner_still_locked_in_prepool(tournament, head) -> None:
    group, p = make_group(tournament, 6, system="prepool")
    run(group, p, head)
    with pytest.raises(results.CorrectionBlocked):
        results.correct(bout(group, p[0], p[2]), p[0], "wazaari", head)


def test_kiken_win_is_not_a_fought_bout(tournament, head) -> None:
    group, (a, b, c) = make_group(tournament, 3)
    results.record(bout(group, b, c), b, "ippon", head)
    competitors.set_status(b, CompetitorStatus.WITHDRAWN, head)
    m = bout(group, a, b)
    assert m.winner_id == a.pk and m.result == "kiken"
    competitors.set_status(a, CompetitorStatus.WITHDRAWN, head)
    last = bout(group, a, c)
    assert last.winner_id == c.pk and last.result == "fusen"


def test_manual_ranking_select_shows_absolute_places(client, tournament, head) -> None:
    group, (a, b, c, d) = make_group(tournament, 4)
    for x in (b, c, d):
        results.record(bout(group, a, x), a, "ippon", head)
    _circle(group, b, c, d, head)
    assert [start for start, _ in results.tied_blocks(group)] == [2]
    client.force_login(head)
    body = client.get(reverse("tournament_results", args=[tournament.pk])).content.decode()
    assert '<option value="4"' in body and '<option value="1"' not in body
    url = reverse("tournament_ranking", args=[tournament.pk, group.pk])
    data = {"competitor": [b.pk, c.pk, d.pk], f"place_{d.pk}": "2", f"place_{b.pk}": "3", f"place_{c.pk}": "4"}
    assert client.post(url, data).status_code == 302
    group.refresh_from_db()
    assert places(group) == [(1, a.pk), (2, d.pk), (3, b.pk), (4, c.pk)]


def test_semi_back_to_planned_loses_order(tournament, head) -> None:
    group, p = make_group(tournament, 6, system="prepool")
    group.mat = 1
    group.save()
    _circle(group, p[0], p[2], p[4], head)
    for x, y in ((p[1], p[3]), (p[1], p[5]), (p[3], p[5])):
        results.record(bout(group, x, y), x, "ippon", head)
    results.set_manual_ranking(group, [p[4].pk, p[0].pk, p[2].pk], head)
    semi_1 = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    assert semi_1.status == MatchStatus.READY and semi_1.order is not None
    results.clear_manual_ranking(group, head)
    semi_1.refresh_from_db()
    assert semi_1.status == MatchStatus.PLANNED and semi_1.order is None


def test_ko_correction_reset_loses_order(tournament, head) -> None:
    from portal.tournament import schedule

    group, p = make_group(tournament, 8, system="double_ko")
    group.mat = 1
    group.save()
    schedule.order(tournament)
    m0, m1, _, _ = _r1(group)
    results.record(m0, p[0], "ippon", head)
    results.record(m1, p[6], "ippon", head)
    semi = group.matches.get(bracket=MatchBracket.SEMI, slot=0)
    assert semi.order is not None
    results.correct(m0, p[4], "ippon", head)
    semi.refresh_from_db()
    rep = group.matches.get(bracket=MatchBracket.REP_B, round=1)
    # zurückgesetzt, Nummer abgegeben und gleich wieder bereit: neu hinten an der Matte (nach Runde 1 mit 1–4)
    assert semi.status == rep.status == MatchStatus.READY
    assert sorted([semi.order, rep.order]) == [5, 6]


def test_absent_at_scale_only_before_draw(client, tournament, head) -> None:
    group, (a, b, _c) = make_group(tournament, 3)
    device = devices.create(tournament, "scale", by=head)
    client.post(reverse("tournament_pair_token", args=[device.token]))
    page = client.get(reverse("tournament_weigh", args=[tournament.pk])).content.decode()
    assert "Nicht erschienen" not in page
    response = client.post(reverse("tournament_weigh_competitor", args=[tournament.pk, a.pk]), {"absent": "1"})
    assert response.status_code == 302
    a.refresh_from_db()
    assert a.status == CompetitorStatus.PRESENT
    assert bout(group, a, b).status == MatchStatus.READY
    assert "Nach der Auslosung nur durch die Turnierleitung" in client.get(response.url).content.decode()
    # vor der Auslosung geht es an der Waage
    lone = Competitor.objects.create(tournament=tournament, first_name="Lea", last_name="L.")
    client.post(reverse("tournament_weigh_competitor", args=[tournament.pk, lone.pk]), {"absent": "1"})
    lone.refresh_from_db()
    assert lone.status == CompetitorStatus.ABSENT


def test_weigh_keeps_absent_after_draw(client, tournament, head) -> None:
    _group, (a, _b, _c) = make_group(tournament, 3)
    competitors.set_status(a, CompetitorStatus.ABSENT, head)
    client.force_login(head)
    response = client.post(reverse("tournament_weigh_competitor", args=[tournament.pk, a.pk]), {"kg": "30"})
    a.refresh_from_db()
    assert a.status == CompetitorStatus.ABSENT and a.weighed_kg == 30
    assert "bleibt „nicht erschienen“" in client.get(response.url).content.decode()


def test_status_change_after_draw_needs_confirm(client, tournament, head) -> None:
    group, (a, b, _c) = make_group(tournament, 3)
    client.force_login(head)
    url = reverse("tournament_competitor_status", args=[tournament.pk, a.pk])
    page = client.post(url, {"status": "withdrawn"})
    assert page.status_code == 200 and "Offene Kämpfe gehen an die Gegner" in page.content.decode()
    a.refresh_from_db()
    assert a.status == CompetitorStatus.PRESENT and bout(group, a, b).status == MatchStatus.READY
    assert client.post(url, {"status": "withdrawn", "confirm": "1"}).status_code == 302
    a.refresh_from_db()
    assert a.status == CompetitorStatus.WITHDRAWN and bout(group, a, b).winner_id == b.pk


def test_status_back_to_present_after_draw_shows_message(client, tournament, head) -> None:
    _group, (a, _b, _c) = make_group(tournament, 3)
    competitors.set_status(a, CompetitorStatus.WITHDRAWN, head)
    client.force_login(head)
    response = client.post(
        reverse("tournament_competitor_status", args=[tournament.pk, a.pk]), {"status": "present"}, follow=True
    )
    assert "Ein Ausfall nach der Auslosung lässt sich nicht zurücknehmen." in response.content.decode()
    a.refresh_from_db()
    assert a.status == CompetitorStatus.WITHDRAWN
