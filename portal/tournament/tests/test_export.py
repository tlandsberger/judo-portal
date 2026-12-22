from __future__ import annotations

from datetime import date
from io import BytesIO

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from portal.core.models import AuditEntry
from portal.events import services as events_services
from portal.events.models import Occurrence
from portal.events.tests.conftest import make_occurrence, make_trainer, role
from portal.members.tests.conftest import make_member
from portal.tournament import export, results, services
from portal.tournament.models import Competitor, Group, Tournament, TournamentLog
from portal.tournament.tests.test_results import bout, make_group


@pytest.fixture
def tournament(head) -> Tournament:
    t = services.create_for_occurrence(make_occurrence().pk, head)
    t.title, t.day = "Kreisturnier", date(2026, 3, 14)
    t.save()
    return t


def decided_group(t: Tournament, head) -> tuple[Group, list[Competitor]]:
    group, people = make_group(t, 3)
    for i, c in enumerate(people):
        c.birth_year = 2015 + i
        c.save()
    a, b, c = people
    results.record(bout(group, a, b), a, "ippon", head)
    results.record(bout(group, a, c), a, "wazaari", head)
    results.record(bout(group, b, c), b, "ippon", head)
    return group, people


def test_workbook_sheets_and_rows(tournament, head):
    group, _people = decided_group(tournament, head)
    book = load_workbook(BytesIO(export.workbook(tournament)))
    assert book.sheetnames == ["Platzierungen", "Kämpfe"]
    rows = list(book["Platzierungen"].values)
    assert rows[0] == ("Gruppe", "Platz", "Nachname", "Vorname", "Verein", "Jahrgang")
    assert rows[1] == (group.name, 1, "M.", "K00", "Verein 0", 2015)
    assert [r[1] for r in rows[1:]] == [1, 2, 3]
    fights = list(book["Kämpfe"].values)
    assert fights[0] == ("Matte", "Nr.", "Gruppe", "Weiß", "Blau", "Sieger", "Wertung", "Freundschaftskampf")
    assert len(fights) == 4
    assert {r[6] for r in fights[1:]} == {"Ippon", "Waza-ari"}
    assert {r[7] for r in fights[1:]} == {"nein"}


def test_export_view_downloads_and_logs(client, head, tournament):
    decided_group(tournament, head)
    client.force_login(head)
    response = client.get(reverse("tournament_results_export", args=[tournament.pk]))
    assert response.status_code == 200
    assert response["Content-Disposition"] == 'attachment; filename="turnier-2026-03-14-kreisturnier.xlsx"'
    assert TournamentLog.objects.filter(action="export", summary="Ergebnisse exportiert").exists()


def test_results_visibility(client, head, trainer, parent, tournament):
    decided_group(tournament, head)
    other_trainer = make_trainer("bernd@example.org", "Bernd")
    events_services.set_team(
        Occurrence.objects.get(pk=tournament.occurrence_id), events_services.own_member(trainer), role("Trainer")
    )
    for url in ("tournament_results", "tournament_results_export"):
        client.force_login(parent)
        assert client.get(reverse(url, args=[tournament.pk])).status_code == 403
        client.force_login(other_trainer)  # Übungsleiter, aber nicht an diesem Termin
        assert client.get(reverse(url, args=[tournament.pk])).status_code == 403
        client.force_login(trainer)  # Übungsleiter dieses Termins
        assert client.get(reverse(url, args=[tournament.pk])).status_code == 200
        client.force_login(head)
        assert client.get(reverse(url, args=[tournament.pk])).status_code == 200
        client.logout()
        assert client.get(reverse(url, args=[tournament.pk])).status_code == 302


def test_export_writes_audit(client, head, tournament):
    decided_group(tournament, head)
    client.force_login(head)
    client.get(reverse("tournament_results_export", args=[tournament.pk]))
    entry = AuditEntry.objects.get(action="export", area="events")
    assert entry.summary == "Turnierergebnisse Kreisturnier am 14.03.2026 exportiert"


def test_single_group_is_place_one(client, head, tournament):
    group = Group.objects.create(tournament=tournament, name="Gruppe 9")
    c = Competitor.objects.create(tournament=tournament, first_name="Solo", last_name="S.", group=group, member_id=77)
    assert results.has_results(group) and results.is_finished(group)
    assert [(p.place, p.competitor.pk) for p in results.placements(group)] == [(1, c.pk)]
    assert [(p.place, p.group) for p in services.placements_for_member(77)] == [(1, "Gruppe 9")]
    client.force_login(head)
    html = client.get(reverse("tournament_results", args=[tournament.pk])).content.decode()
    assert "Gruppe 9" in html and "Solo" in html and "läuft noch" not in html
    book = load_workbook(BytesIO(export.workbook(tournament)))
    assert list(book["Platzierungen"].values)[1][:3] == ("Gruppe 9", 1, "S.")
    # mit einem Gegner im Freundschaftskampf bleibt es eine Einzelgruppe
    other = Competitor.objects.create(tournament=tournament, first_name="Anna", last_name="A.")
    services.add_friendly(group, c, other, head)
    assert results.is_single(group)


def test_member_page_shows_place(client, head, parent, child, tournament):
    group, people = decided_group(tournament, head)
    people[1].member_id = child.pk  # Mia wird Zweite
    people[1].save()
    group.name = "Gruppe 7"
    group.save()
    other = make_member("Ben", last_name="Fremd", age=10)
    people[2].member_id = other.pk
    people[2].save()
    client.force_login(parent)
    page = client.get(reverse("my_member", args=[child.pk])).content.decode()
    assert "Platz 2 · Kreisturnier · 14.03.2026 · Gruppe 7" in page
    assert client.get(reverse("my_member", args=[other.pk])).status_code in (403, 404)
    client.force_login(head)
    assert "Platz 3" in client.get(reverse("member_detail", args=[other.pk])).content.decode()


def test_member_without_tournament_has_no_section(client, parent, child):
    client.force_login(parent)
    assert "Turniere" not in client.get(reverse("my_member", args=[child.pk])).content.decode()


def test_placements_for_member_only_finished_groups(head, tournament):
    group, people = make_group(tournament, 4)
    people[0].member_id = 99
    people[0].save()
    assert services.placements_for_member(99) == []
    a, b, c, d = people
    results.record(bout(group, a, b), a, "ippon", head)
    assert services.placements_for_member(99) == []  # Pool läuft noch
    for x, y in [(a, c), (a, d), (b, c), (b, d), (c, d)]:
        results.record(bout(group, x, y), x, "ippon", head)
    placed = services.placements_for_member(99)
    assert [(p.place, p.title, p.group) for p in placed] == [(1, tournament.title, group.name)]


def test_undecided_group_has_no_placements_in_page_and_export(client, head, tournament):
    make_group(tournament, 3)
    client.force_login(head)
    html = client.get(reverse("tournament_results", args=[tournament.pk])).content.decode()
    assert "Noch keine Ergebnisse." in html
    assert "Platz</th>" not in html
    book = load_workbook(BytesIO(export.workbook(tournament)))
    assert len(list(book["Platzierungen"].values)) == 1


def test_single_group_place_only_from_tournament_day(head, tournament):
    _group, people = make_group(tournament, 1)
    people[0].member_id = 98
    people[0].save()
    assert [p.place for p in services.placements_for_member(98)] == [1]
    tournament.day = date(2099, 1, 1)  # Gruppen am Vorabend gebildet: noch kein Platz
    tournament.save()
    assert services.placements_for_member(98) == []
