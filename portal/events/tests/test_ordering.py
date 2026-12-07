"""Reihenfolge von Katalogwerten per Pfeil in der Liste."""

from __future__ import annotations

import pytest
from django.urls import reverse

from portal.events.models import EventType, ParticipantRole
from portal.members.models import Interest

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db


def names(model) -> list[str]:
    return list(model.objects.values_list("name", flat=True))


def login(client, user):
    assert client.login(email=user.email, password=PASSWORD)
    return client


def test_arrows_move_one_step_and_stop_at_the_edge(client, head):
    login(client, head)
    first, second, *_ = ParticipantRole.objects.all()
    response = client.post(reverse("role_reorder"), {"down": first.pk}, follow=True)
    assert response.redirect_chain[-1][0].endswith(f"#sort-{first.pk}")
    assert f"„{first.name}“ nach unten verschoben." in response.content.decode()
    assert names(ParticipantRole)[:2] == [second.name, first.name]
    client.post(reverse("role_reorder"), {"up": second.pk})
    response = client.post(reverse("role_reorder"), {"up": second.pk}, follow=True)
    assert "verschoben" not in response.content.decode()
    assert names(ParticipantRole)[0] == second.name


def test_list_shows_arrows_form_has_no_order_field(client, head):
    login(client, head)
    page = client.get(reverse("role_list")).content.decode()
    assert 'form="reihenfolge"' in page and "nach oben" in page
    assert 'name="order"' not in client.get(reverse("role_create")).content.decode()
    assert 'name="order"' not in client.get(reverse("event_type_create")).content.decode()


def test_new_entries_go_to_the_end(client, head):
    login(client, head)
    client.post(reverse("event_type_create"), {"name": "Ausflug", "is_active": "on"})
    assert names(EventType)[-1] == "Ausflug"
    Interest.objects.create(name="Kata")
    Interest.objects.create(name="Breitensport")
    assert names(Interest) == ["Kata", "Breitensport"]


def test_only_heads_may_sort(client, parent, trainer):
    first = EventType.objects.first()
    for user in (parent, trainer):
        login(client, user)
        assert client.post(reverse("event_type_reorder"), {"down": first.pk}).status_code == 403
        client.logout()
    assert client.post(reverse("interest_reorder"), {"down": 1}).status_code == 302
    assert EventType.objects.first() == first


def test_interests_can_be_sorted(client, head):
    login(client, head)
    Interest.objects.create(name="Kata")
    wettkampf = Interest.objects.create(name="Wettkampf")
    assert "nach unten" in client.get(reverse("interest_list")).content.decode()
    client.post(reverse("interest_reorder"), {"up": wettkampf.pk})
    assert names(Interest) == ["Wettkampf", "Kata"]
    response = client.post(reverse("interest_list"), {"name": "Randori"}, follow=True)
    assert response.status_code == 200 and names(Interest)[-1] == "Randori"


def test_event_type_list_shows_saved_order(client, head):
    """Die Liste zählt Veranstaltungen (GROUP BY); Meta.ordering gilt dort nicht, die View sortiert selbst."""
    login(client, head)
    training, wettkampf = EventType.objects.get(name="Training"), EventType.objects.get(name="Wettkampf")
    client.post(reverse("event_type_reorder"), {"up": wettkampf.pk})
    page = client.get(reverse("event_type_list")).content.decode()
    assert page.index(f"sort-{wettkampf.pk}") < page.index(f"sort-{training.pk}")


# Sortieren ohne Neuladen: komplette Reihenfolge per POST


def test_set_order_numbers_all_and_ignores_unknown_and_double_ids():
    from portal.core import ordering

    types = list(EventType.objects.all())
    wanted = [types[2].pk, 99999, types[0].pk, types[2].pk]
    ordering.set_order(EventType, "order", wanted)
    result = list(EventType.objects.values_list("pk", "order"))
    # genannte zuerst, fehlende in bisheriger Reihenfolge hinten, lückenlos 1 … n
    assert [pk for pk, _ in result][:2] == [types[2].pk, types[0].pk]
    assert [pk for pk, _ in result][2:] == [t.pk for t in types if t.pk not in (types[2].pk, types[0].pk)]
    assert [order for _, order in result] == list(range(1, len(types) + 1))


def test_set_order_is_idempotent():
    from portal.core import ordering

    pks = [t.pk for t in reversed(list(EventType.objects.all()))]
    ordering.set_order(EventType, "order", pks)
    ordering.set_order(EventType, "order", pks)
    assert list(EventType.objects.values_list("pk", flat=True)) == pks


@pytest.mark.parametrize("url_name", ["event_type_reorder", "role_reorder", "interest_reorder"])
def test_post_with_order_saves_and_answers_204(client, head, url_name):
    model = {"event_type_reorder": EventType, "role_reorder": ParticipantRole, "interest_reorder": Interest}[url_name]
    if model is Interest:
        for name in ("Kata", "Wettkampf", "Breitensport"):
            Interest.objects.create(name=name)
    login(client, head)
    pks = [obj.pk for obj in reversed(list(model.objects.all()))]
    response = client.post(reverse(url_name), {"order": pks})
    assert response.status_code == 204
    assert list(model.objects.values_list("pk", flat=True)) == pks


def test_post_with_order_needs_the_right_role(client, parent, trainer):
    first = EventType.objects.first()
    for user in (parent, trainer):
        login(client, user)
        assert client.post(reverse("event_type_reorder"), {"order": [first.pk]}).status_code == 403
        client.logout()
    assert client.post(reverse("event_type_reorder"), {"order": [first.pk]}).status_code == 302  # nicht angemeldet


def test_lists_have_handle_status_and_sortable_url(client, head):
    login(client, head)
    for list_url, reorder in (
        ("event_type_list", "event_type_reorder"),
        ("role_list", "role_reorder"),
        ("interest_list", "interest_reorder"),
    ):
        Interest.objects.get_or_create(name="Kata")
        page = client.get(reverse(list_url)).content.decode()
        assert f'data-sortable-url="{reverse(reorder)}"' in page
        assert "sort-handle" in page and 'id="sort-status"' in page and "sortable-list.js" in page


@pytest.mark.django_db
def test_interest_list_keeps_order_with_usage_counts():
    """Die Zählungen gruppieren die Abfrage; die Liste muss trotzdem nach Reihenfolge, nicht nach Name sortieren."""
    from portal.members import services as members
    from portal.members.models import Interest

    for name in ["Zeta", "Alpha", "Mitte"]:
        Interest.objects.create(name=name)
    assert [row.name for row in members.interests_with_usage()] == ["Zeta", "Alpha", "Mitte"]
