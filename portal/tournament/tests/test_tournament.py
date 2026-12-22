from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils import timezone

from portal.events.tests.conftest import make_occurrence
from portal.tournament import services
from portal.tournament.models import Tournament, TournamentLog


def test_create_from_occurrence(client, head) -> None:
    occurrence = make_occurrence()
    client.force_login(head)
    response = client.post(reverse("tournament_create", args=[occurrence.pk]))
    tournament = Tournament.objects.get()
    assert response.status_code == 302
    assert response.url == reverse("tournament_overview", args=[tournament.pk])
    assert tournament.title == occurrence.event.title
    assert tournament.day == timezone.localdate(occurrence.starts_at)
    assert tournament.occurrence_id == occurrence.pk
    assert TournamentLog.objects.get(tournament=tournament).summary == "Turnier angelegt"
    again = client.post(reverse("tournament_create", args=[occurrence.pk]))
    assert again.url == response.url
    assert Tournament.objects.count() == 1 and TournamentLog.objects.count() == 1
    assert client.get(response.url).status_code == 200


def test_create_unknown_occurrence(client, head) -> None:
    client.force_login(head)
    assert client.post(reverse("tournament_create", args=[999])).status_code == 404


def test_create_refused_for_cancelled_occurrence(client, head) -> None:
    occurrence = make_occurrence()
    occurrence.cancelled_at = timezone.now()
    occurrence.save()
    client.force_login(head)
    assert client.post(reverse("tournament_create", args=[occurrence.pk])).status_code == 404
    assert not Tournament.objects.exists()


def test_menu_entry_on_occurrence(client, head) -> None:
    occurrence = make_occurrence()
    client.force_login(head)
    page = client.get(reverse("occurrence_detail", args=[occurrence.pk])).content.decode()
    assert "Turnier anlegen" in page
    tournament = services.create_for_occurrence(occurrence.pk, head)
    page = client.get(reverse("occurrence_detail", args=[occurrence.pk])).content.decode()
    assert "Turnier öffnen" in page and reverse("tournament_overview", args=[tournament.pk]) in page


@pytest.mark.parametrize("who", ["trainer", "parent"])
def test_only_managers(client, head, request, who) -> None:
    occurrence = make_occurrence()
    tournament = services.create_for_occurrence(occurrence.pk, head)
    client.force_login(request.getfixturevalue(who))
    assert client.post(reverse("tournament_create", args=[occurrence.pk])).status_code == 403
    assert client.get(reverse("tournament_overview", args=[tournament.pk])).status_code == 403
    assert client.get(reverse("tournament_settings", args=[tournament.pk])).status_code == 403
    assert client.post(reverse("tournament_settings", args=[tournament.pk]), {}).status_code == 403
    assert "Turnier" not in client.get(reverse("occurrence_detail", args=[occurrence.pk])).content.decode()


def test_settings_roundtrip(client, head) -> None:
    tournament = services.create_for_occurrence(make_occurrence().pk, head)
    assert services.settings_of(tournament) == services.Settings()
    client.force_login(head)
    url = reverse("tournament_settings", args=[tournament.pk])
    assert client.get(url).status_code == 200
    data = {
        "group_size": 5,
        "weight_spread_pct": 10,
        "age_years": 1,
        "grade_steps": 2,
        "weight_factor": 2.5,
        "age_factor": 1.5,
        "grade_factor": 1.0,
        "gender_penalty": 10,
        "pool_max": 4,
        "prepool_max": 7,
        "draw_mode": "clubs",
        "min_rest": 3,
        "pair_bouts": 5,
    }
    assert client.post(url, data).status_code == 302
    tournament.refresh_from_db()
    assert services.settings_of(tournament) == services.Settings(
        group_size=5,
        weight_spread_pct=10,
        age_years=1,
        grade_steps=2,
        weight_factor=2.5,
        age_factor=1.5,
        grade_factor=1.0,
        gender_penalty=10.0,
        pool_max=4,
        prepool_max=7,
        draw_mode="clubs",
        min_rest=3,
        pair_bouts=5,
    )
    assert TournamentLog.objects.filter(tournament=tournament, action="settings").count() == 1
    # leere Werte -> Voreinstellung
    assert client.post(url, {k: "" for k in data}).status_code == 302
    tournament.refresh_from_db()
    assert services.settings_of(tournament) == services.Settings()


def test_settings_tolerates_unknown_or_broken_values(db) -> None:
    tournament = Tournament(
        occurrence_id=1, title="x", day=timezone.localdate(), settings={"group_size": "x", "foo": 1}
    )
    assert services.settings_of(tournament) == services.Settings()


def test_only_source_knows_portal_apps() -> None:
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for path in root.rglob("*.py"):
        relative = path.relative_to(root)
        if relative.parts[0] in ("tests", "migrations") or relative.name == "source.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(n.startswith(("portal.events", "portal.members")) for n in names):
                offenders.append(f"{relative}: {names}")
    assert not offenders


def test_occurrence_page_for_team_and_cancelled(client, head, trainer, parent) -> None:
    from portal.events import services as events_services
    from portal.events.tests.conftest import role

    occurrence = make_occurrence()
    url = reverse("occurrence_detail", args=[occurrence.pk])
    tournament = services.create_for_occurrence(occurrence.pk, head)
    results_url = reverse("tournament_results", args=[tournament.pk])
    client.force_login(trainer)
    assert results_url not in client.get(url).content.decode()  # nicht im Team
    events_services.set_team(occurrence, events_services.own_member(trainer), role("Trainer"))
    page = client.get(url).content.decode()
    assert results_url in page and "Turnier anlegen" not in page
    assert f'href="{reverse("tournament_overview", args=[tournament.pk])}"' not in page
    client.force_login(head)
    assert "Turnier öffnen" in client.get(url).content.decode()
    # abgesagter Termin: kein „Turnier anlegen“
    cancelled = make_occurrence()
    events_services.cancel(cancelled, head, notify=False)
    assert "Turnier anlegen" not in client.get(reverse("occurrence_detail", args=[cancelled.pk])).content.decode()
    assert "Turnier anlegen" in client.get(reverse("occurrence_detail", args=[make_occurrence().pk])).content.decode()
