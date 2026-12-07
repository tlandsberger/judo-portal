"""Löschen je Zeile in den Katalog-Listen (Interessen, Arten, Rollen): nur, wenn nichts mehr darauf zeigt."""

from __future__ import annotations

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from portal.events import services
from portal.events.models import Event, EventType, ParticipantRole, TargetGroup, TargetGroupTemplate
from portal.members.models import Interest

from .conftest import PASSWORD, make_member, make_occurrence, role

pytestmark = pytest.mark.django_db


def login(client, user):
    assert client.login(email=user.email, password=PASSWORD)
    return client


def errors(response) -> list[str]:
    return [str(m) for m in get_messages(response.wsgi_request) if m.level_tag == "error"]


# Interessen


def test_interest_with_member_cannot_be_deleted(client, head):
    interest = Interest.objects.create(name="Kata")
    make_member().interests.add(interest)
    login(client, head)
    response = client.post(reverse("interest_delete", args=[interest.pk]), {"from_list": "1", "confirmed": "1"})
    assert Interest.objects.filter(pk=interest.pk).exists()
    assert response.status_code == 302 and response.url == reverse("interest_list")
    assert errors(response) == ["„Kata“ wird noch verwendet: 1 Mitglied. Du kannst es deaktivieren."]


def test_interest_in_target_groups_cannot_be_deleted(client, head):
    interest = Interest.objects.create(name="Wettkampf")
    event = Event.objects.create(title="Training")
    group = TargetGroup.objects.create(event=event, name="U15")
    group.interests.add(interest)
    template = TargetGroupTemplate.objects.create(name="Vorlage")
    template.interests.add(interest)
    login(client, head)
    response = client.post(reverse("interest_delete", args=[interest.pk]))  # aus dem Bearbeiten-Bereich
    assert Interest.objects.filter(pk=interest.pk).exists()
    assert response.url == reverse("interest_edit", args=[interest.pk])
    assert errors(response) == ["„Wettkampf“ wird noch verwendet: 2 Zielgruppen. Du kannst es deaktivieren."]


def test_unused_interest_can_be_deleted_after_confirmation(client, head):
    interest = Interest.objects.create(name="Kata")
    login(client, head)
    url = reverse("interest_delete", args=[interest.pk])
    # ohne JavaScript fragt der Server zuerst nach
    asked = client.post(url, {"from_list": "1"})
    assert asked.url == f"{reverse('interest_list')}?loeschen={interest.pk}"
    assert Interest.objects.filter(pk=interest.pk).exists()
    page = client.get(asked.url).content.decode()
    assert "<dialog" in page and " open>" in page
    client.post(url, {"from_list": "1", "confirmed": "1"})
    assert not Interest.objects.filter(pk=interest.pk).exists()


def test_interest_list_disables_trash_when_used_and_shows_reason(client, head):
    used = Interest.objects.create(name="Kata")
    make_member().interests.add(used)
    group = TargetGroupTemplate.objects.create(name="Vorlage")
    group.interests.add(used)
    free = Interest.objects.create(name="Judo-Fit")
    login(client, head)
    page = client.get(reverse("interest_list")).content.decode()
    assert reverse("interest_delete", args=[free.pk]) in page
    assert reverse("interest_delete", args=[used.pk]) not in page
    assert "Wird noch verwendet: 1 Mitglied, 1 Zielgruppe. Du kannst es deaktivieren." in page
    assert "„Kata“ löschen (nicht möglich)" in page and "disabled" in page


def test_interest_list_marks_inactive(client, head):
    Interest.objects.create(name="Kata", is_active=False)
    login(client, head)
    assert "· inaktiv" in client.get(reverse("interest_list")).content.decode()


def test_only_active_interests_are_offered_but_chosen_ones_stay(client, head):
    from portal.members.forms import MemberForm, SelfServiceForm

    active = Interest.objects.create(name="Kata")
    old = Interest.objects.create(name="Alt", is_active=False)
    other = Interest.objects.create(name="Weg", is_active=False)
    member = make_member()
    member.interests.add(old)
    for form in (MemberForm(instance=member), SelfServiceForm(instance=member)):
        offered = set(form.fields["interests"].queryset)
        assert offered == {active, old}
    assert other not in MemberForm().fields["interests"].queryset
    # Speichern ohne Änderung behält das inaktive Interesse
    form = SelfServiceForm({"interests": [old.pk, active.pk]}, instance=member)
    assert form.is_valid(), form.errors
    form.save()
    assert set(member.interests.all()) == {old, active}


def test_target_group_form_offers_only_active_interests():
    from portal.events.forms import TargetGroupTemplateForm

    Interest.objects.create(name="Kata")
    Interest.objects.create(name="Alt", is_active=False)
    assert [i.name for i in TargetGroupTemplateForm().fields["interests"].queryset] == ["Kata"]
    kept = Interest.objects.get(name="Alt")
    template = TargetGroupTemplate.objects.create(name="V")
    template.interests.add(kept)
    names = {i.name for i in TargetGroupTemplateForm(instance=template).fields["interests"].queryset}
    assert names == {"Kata", "Alt"}


def test_interest_form_has_active_field(client, head):
    login(client, head)
    page = client.get(reverse("interest_list")).content.decode()
    assert 'name="is_active"' in page
    client.post(reverse("interest_list"), {"name": "Neu"})
    assert Interest.objects.get(name="Neu").is_active is False  # Häkchen nicht gesetzt


# Veranstaltungsarten


def test_event_type_with_event_cannot_be_deleted(client, head):
    event_type = EventType.objects.create(name="Ausflug")
    Event.objects.create(title="Sommerfest", event_type=event_type)
    login(client, head)
    response = client.post(reverse("event_type_delete", args=[event_type.pk]), {"from_list": "1", "confirmed": "1"})
    assert EventType.objects.filter(pk=event_type.pk).exists()
    assert errors(response) == ["„Ausflug“ wird noch verwendet: 1 Veranstaltung. Du kannst sie deaktivieren."]
    page = client.get(reverse("event_type_list")).content.decode()
    assert reverse("event_type_delete", args=[event_type.pk]) not in page
    assert "Wird noch verwendet: 1 Veranstaltung." in page


def test_unused_event_type_can_be_deleted(client, head):
    event_type = EventType.objects.create(name="Ausflug")
    login(client, head)
    page = client.get(reverse("event_type_list")).content.decode()
    assert reverse("event_type_delete", args=[event_type.pk]) in page
    client.post(reverse("event_type_delete", args=[event_type.pk]), {"from_list": "1", "confirmed": "1"})
    assert not EventType.objects.filter(pk=event_type.pk).exists()


# Rollen


def test_role_in_use_cannot_be_deleted(client, head, trainer):
    services.set_team(make_occurrence(), services.own_member(trainer), role("Trainer"))
    login(client, head)
    response = client.post(reverse("role_delete", args=[role("Trainer").pk]), {"from_list": "1", "confirmed": "1"})
    assert ParticipantRole.objects.filter(name="Trainer").exists()
    assert errors(response) == ["„Trainer“ wird noch verwendet: 1 Teilnahme. Du kannst sie deaktivieren."]


def test_default_role_cannot_be_deleted(client, head):
    default = ParticipantRole.objects.get(is_default=True)
    login(client, head)
    response = client.post(reverse("role_delete", args=[default.pk]))
    assert ParticipantRole.objects.filter(pk=default.pk).exists()
    assert "Rolle bei Anmeldung" in errors(response)[0]


def test_unused_role_can_be_deleted(client, head):
    unused = ParticipantRole.objects.create(name="Helfer")
    login(client, head)
    page = client.get(reverse("role_list")).content.decode()
    assert reverse("role_delete", args=[unused.pk]) in page
    client.post(reverse("role_delete", args=[unused.pk]), {"from_list": "1", "confirmed": "1"})
    assert not ParticipantRole.objects.filter(pk=unused.pk).exists()


def test_only_heads_may_delete(client, parent, trainer):
    unused = ParticipantRole.objects.create(name="Helfer")
    for user in (parent, trainer):
        login(client, user)
        assert client.post(reverse("role_delete", args=[unused.pk])).status_code == 403
        client.logout()
    assert ParticipantRole.objects.filter(pk=unused.pk).exists()
