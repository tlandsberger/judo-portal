from __future__ import annotations

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from portal.events.models import Guest, Participation, ParticipationStatus
from portal.events.tests.conftest import make_member, make_occurrence, role
from portal.tournament import classes, competitors, services
from portal.tournament.forms import SettingsForm
from portal.tournament.models import AgeClass, Competitor, CompetitorStatus, TournamentLog


def _tournament(head):
    occurrence = make_occurrence()
    return occurrence, services.create_for_occurrence(occurrence.pk, head)


def _sign_up(occurrence, person, status=ParticipationStatus.REGISTERED, role_name="Teilnehmer", **extra):
    key = "guest" if isinstance(person, Guest) else "member"
    return Participation.objects.create(
        occurrence=occurrence, role=role(role_name), status=status, **{key: person}, **extra
    )


def _guest(occurrence, **extra) -> Guest:
    values = {
        "first_name": "Gast",
        "last_name": "Extern",
        "birth_year": 2012,
        "gender": "m",
        "email": "g@example.org",
        "phone": "1",
        "consent_at": timezone.now(),
        "club": "TSV Anderswo",
        "token": "tok",
        "weight": Decimal("38.5"),
    }
    values.update(extra)
    return Guest.objects.create(event=occurrence.event, **values)


def test_template_loads_classes(head) -> None:
    _, t = _tournament(head)
    classes.load_template(t)
    names = list(t.age_classes.values_list("name", flat=True))
    assert {"U9", "U11", "U13", "U15", "U18", "U21", "Erwachsene"} <= set(names)
    u13 = t.age_classes.get(name="U13")
    assert u13.weight_classes.filter(gender="m").exists() and u13.weight_classes.filter(gender="w").exists()
    assert u13.weight_classes.filter(upper_kg__isnull=True).count() == 2
    u15 = t.age_classes.get(name="U15")
    wc = classes.weight_class_for(u15, "m", Decimal("41.2"))
    assert wc is not None and wc.upper_kg == Decimal("42")
    assert classes.weight_class_for(u15, "m", Decimal("120")).upper_kg is None
    assert classes.weight_class_for(u15, "m", None) is None
    assert classes.weight_class_for(u15, "", Decimal("40")) is None
    assert classes.age_class_for(t, 14) == u15
    assert classes.age_class_for(t, 30).name == "Erwachsene"
    # erneutes Laden ersetzt, statt zu verdoppeln
    classes.load_template(t)
    assert t.age_classes.filter(name="U15").count() == 1


def test_sync_takes_registered_participants_once(head) -> None:
    occurrence, t = _tournament(head)
    member = make_member("Mia", age=10, gender="w", grade="kyu5", weight=Decimal("31.0"))
    _sign_up(occurrence, member)
    _sign_up(occurrence, _guest(occurrence))
    _sign_up(occurrence, make_member("Wanda", age=9), ParticipationStatus.WAITLIST)
    _sign_up(occurrence, make_member("Tom", last_name="Trainer", age=40), role_name="Trainer")
    first = competitors.sync(t, head)
    assert (first.added, first.unchanged) == (2, 0)
    assert t.competitors.count() == 2
    second = competitors.sync(t, head)
    assert (second.added, second.unchanged) == (0, 2)
    _sign_up(occurrence, make_member("Neu", age=11))
    third = competitors.sync(t, head)
    assert (third.added, third.unchanged) == (1, 2)
    assert t.competitors.count() == 3


def test_member_data_lands_unchanged(head) -> None:
    occurrence, t = _tournament(head)
    member = make_member("Mia", age=10, gender="w", grade="kyu5", weight=Decimal("31.0"))
    _sign_up(occurrence, member, weight=Decimal("30.4"))
    guest = _guest(occurrence, grade="")
    _sign_up(occurrence, guest)
    competitors.sync(t, head)
    c = t.competitors.get(member_id=member.pk)
    assert (c.grade, c.gender, c.club) == ("kyu5", "w", "Wedeler TSV Judo")
    assert c.birth_year == member.birth_date.year and c.reported_kg == Decimal("30.4")
    g = t.competitors.get(guest_id=guest.pk)
    assert (g.club, g.reported_kg, g.gender, g.grade) == ("TSV Anderswo", Decimal("38.5"), "m", "")


def test_unknown_values_are_normalised(head) -> None:
    from portal.tournament import source

    occurrence, _ = _tournament(head)
    member = make_member("Mia", age=10)
    member.gender, member.grade = "x", "dan99"
    member.save()
    _sign_up(occurrence, member)
    (data,) = source.participants(occurrence.pk)
    assert (data.gender, data.grade) == ("", "")


def test_late_registration_and_correction(head) -> None:
    _, t = _tournament(head)
    data = {"first_name": "Lena", "last_name": "Spaet", "club": "JC Nord", "birth_year": 2011, "gender": "w"}
    c = competitors.add_late(t, data, head)
    assert c.member_id is None and c.guest_id is None and c.late
    competitors.update(c, {"first_name": "Lenia", "reported_kg": Decimal("35.0")}, head)
    c.refresh_from_db()
    assert c.first_name == "Lenia"
    entry = TournamentLog.objects.filter(tournament=t, action="competitor_updated").get()
    assert entry.changes["first_name"] == ["Lena", "Lenia"]
    assert entry.changes["reported_kg"] == [None, "35.0"]
    competitors.update(c, {"first_name": "Lenia"}, head)
    assert TournamentLog.objects.filter(action="competitor_updated").count() == 1
    competitors.set_status(c, CompetitorStatus.ABSENT, head)
    c.refresh_from_db()
    assert c.status == "absent"
    assert TournamentLog.objects.filter(tournament=t, action="competitor_status").exists()
    assert TournamentLog.objects.filter(tournament=t, action="competitor_added").exists()


def test_weighing_sets_time(head) -> None:
    _, t = _tournament(head)
    c = competitors.add_late(t, {"first_name": "A", "last_name": "B"}, head)
    assert c.weighed_at is None
    competitors.update(c, {"weighed_kg": Decimal("40.2")}, head)
    c.refresh_from_db()
    assert c.weighed_kg == Decimal("40.2") and c.weighed_at is not None and c.weight == Decimal("40.2")


def test_deleting_member_keeps_competitor(head) -> None:
    occurrence, t = _tournament(head)
    member = make_member("Mia", age=10)
    _sign_up(occurrence, member)
    competitors.sync(t, head)
    member.delete()
    c = Competitor.objects.get()
    assert c.first_name == "Mia" and c.member_id is not None
    assert competitors.sync(t, head).added == 0


def test_settings_form_validation(head) -> None:
    _, t = _tournament(head)
    current = services.settings_of(t)
    form = SettingsForm({"group_size": 0}, settings=current)
    assert not form.is_valid() and "group_size" in form.errors
    form = SettingsForm({"pool_max": 9, "prepool_max": 6}, settings=current)
    assert not form.is_valid()
    assert "Jeder gegen jeden" in str(form.errors)
    assert SettingsForm({"pool_max": 5, "prepool_max": 8}, settings=current).is_valid()


def test_pages(client, head) -> None:
    occurrence, t = _tournament(head)
    _sign_up(occurrence, make_member("Mia", age=10, gender="w"))
    client.force_login(head)
    overview = client.get(reverse("tournament_overview", args=[t.pk])).content.decode()
    assert reverse("tournament_classes", args=[t.pk]) in overview
    assert reverse("tournament_competitors", args=[t.pk]) in overview
    # Klassen: Vorlage laden und bearbeiten
    url = reverse("tournament_classes", args=[t.pk])
    assert client.get(url).status_code == 200
    assert client.post(url, {"action": "template"}).status_code == 302
    page = client.get(url)
    assert page.status_code == 200 and "U13" in page.content.decode()
    formset = page.context["formset"]
    data = {
        f"{formset.prefix}-TOTAL_FORMS": formset.total_form_count(),
        f"{formset.prefix}-INITIAL_FORMS": formset.initial_form_count(),
        f"{formset.prefix}-MIN_NUM_FORMS": 0,
        f"{formset.prefix}-MAX_NUM_FORMS": 1000,
    }
    for form in formset.forms:
        for name in form.fields:
            value = form[name].value()
            if value is not None:
                data[form.add_prefix(name)] = value
    first = formset.forms[0]
    data[first.add_prefix("name")] = "Mini"
    data[first.add_prefix("weights_m")] = "-20, -25, +25"
    response = client.post(url, data)
    assert response.status_code == 302, response.context["formset"].errors
    mini = AgeClass.objects.get(name="Mini")
    assert [str(w) for w in mini.weight_classes.filter(gender="m").values_list("upper_kg", flat=True)] == [
        "20.0",
        "25.0",
        "None",
    ]
    # Wettkämpfer
    cu = reverse("tournament_competitors", args=[t.pk])
    assert client.post(reverse("tournament_competitors_sync", args=[t.pk])).status_code == 302
    listing = client.get(cu).content.decode()
    assert "Mia" in listing and "weiblich" in listing
    c = t.competitors.get()
    late = client.post(
        reverse("tournament_competitor_add", args=[t.pk]),
        {"first_name": "Lena", "last_name": "Spaet", "gender": "w", "birth_year": 2011},
    )
    assert late.status_code == 302 and t.competitors.filter(late=True).count() == 1
    edit = reverse("tournament_competitor_edit", args=[t.pk, c.pk])
    assert client.get(edit).status_code == 200
    assert client.post(edit, {"first_name": "Mimi", "last_name": c.last_name, "weighed_kg": "30.5"}).status_code == 302
    c.refresh_from_db()
    assert c.first_name == "Mimi" and c.weighed_kg == Decimal("30.5")
    status = reverse("tournament_competitor_status", args=[t.pk, c.pk])
    assert client.post(status, {"status": "absent"}).status_code == 302
    c.refresh_from_db()
    assert c.status == "absent"
    assert client.post(status, {"status": "bogus"}).status_code == 400


@pytest.mark.parametrize("who", ["trainer", "parent"])
def test_pages_only_managers(client, head, request, who) -> None:
    _, t = _tournament(head)
    c = competitors.add_late(t, {"first_name": "A", "last_name": "B"}, head)
    client.force_login(request.getfixturevalue(who))
    for name, args in [
        ("tournament_classes", [t.pk]),
        ("tournament_competitors", [t.pk]),
        ("tournament_competitors_sync", [t.pk]),
        ("tournament_competitor_add", [t.pk]),
        ("tournament_competitor_edit", [t.pk, c.pk]),
        ("tournament_competitor_status", [t.pk, c.pk]),
    ]:
        assert client.get(reverse(name, args=args)).status_code in (403, 405), name
        assert client.post(reverse(name, args=args), {}).status_code == 403, name


def test_sync_twice_and_unique_constraint(head) -> None:
    occurrence, t = _tournament(head)
    member = make_member("Mia", age=10)
    _sign_up(occurrence, member)
    competitors.sync(t, head)
    competitors.sync(t, head)
    assert t.competitors.count() == 1
    with pytest.raises(IntegrityError), transaction.atomic():
        Competitor.objects.create(tournament=t, member_id=member.pk, first_name="Mia", last_name="X")
    competitors.add_late(t, {"first_name": "A", "last_name": "B"}, head)
    competitors.add_late(t, {"first_name": "A", "last_name": "B"}, head)
    assert t.competitors.count() == 3


def test_back_to_present_after_draw_is_blocked(head) -> None:
    from portal.tournament import systems
    from portal.tournament.models import Group

    _occ, t = _tournament(head)
    group = Group.objects.create(tournament=t, name="Gruppe 1")
    people = [
        Competitor.objects.create(tournament=t, first_name=f"K{i}", last_name="M.", group=group) for i in range(3)
    ]
    competitors.set_status(people[0], CompetitorStatus.ABSENT, head)
    competitors.set_status(people[0], CompetitorStatus.PRESENT, head)  # vor der Auslosung geht es
    systems.build(group, people)
    competitors.set_status(people[0], CompetitorStatus.WITHDRAWN, head)
    with pytest.raises(ValueError, match="Ausfall nach der Auslosung"):
        competitors.set_status(people[0], CompetitorStatus.PRESENT, head)
    people[0].refresh_from_db()
    assert people[0].status == CompetitorStatus.WITHDRAWN
