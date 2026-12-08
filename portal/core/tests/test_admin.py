"""Technische Verwaltung (ADR 0035): jedes Modell erreichbar, Änderungen protokolliert, Geheimnisse verborgen."""

from __future__ import annotations

from datetime import date

import pytest
from django import forms
from django.apps import apps
from django.contrib import admin
from django.urls import reverse
from django.utils import timezone

from portal.accounts.models import Role
from portal.core.admin import PortalAdmin
from portal.core.models import AuditEntry
from portal.events.models import CalendarFeed, Event, Guest
from portal.members.models import LinkKind, Member, MemberLink
from portal.members.tests.conftest import make_member, make_user

# Modelle, die bewusst nicht in der technischen Verwaltung stehen (mit Grund)
NOT_IN_ADMIN: dict[str, str] = {}


def portal_models() -> list[type]:
    return [m for m in apps.get_models() if m.__module__.startswith("portal.")]


def test_every_model_reachable_and_audited() -> None:
    inline_models = {inline.model for model_admin in admin.site._registry.values() for inline in model_admin.inlines}
    missing = [
        m._meta.label
        for m in portal_models()
        if m not in admin.site._registry and m not in inline_models and m._meta.label not in NOT_IN_ADMIN
    ]
    assert not missing, f"In der technischen Verwaltung fehlen: {missing} (registrieren oder NOT_IN_ADMIN)"
    unaudited = [
        m._meta.label
        for m, model_admin in admin.site._registry.items()
        if m in portal_models() and m is not AuditEntry and not isinstance(model_admin, PortalAdmin)
    ]
    assert not unaudited, f"Nicht von PortalAdmin abgeleitet, Änderungen würden nicht protokolliert: {unaudited}"


@pytest.fixture
def tech(client, db):
    user = make_user("technik@example.org", Role.ADMIN)
    client.force_login(user)
    return user


def sample_data(user) -> None:
    """Mindestens ein Datensatz für die meisten Modelle, damit auch die Änderungsseiten geöffnet werden."""
    from portal.assistant.models import Conversation, Message
    from portal.events import guests, quicklinks, services
    from portal.events.models import Closure, ClosurePeriod, EventFollow
    from portal.events.tests.conftest import make_occurrence
    from portal.events.tests.test_calendar import take_part
    from portal.events.tests.test_guests import DATA

    member = make_member()
    MemberLink.objects.create(user=user, member=member, kind=LinkKind.SELF)
    event = Event.objects.create(title="Randori", guests_welcome=True)
    guests.enable_link(event)
    occurrence = make_occurrence(event, in_days=3)
    take_part(occurrence, member)
    guests.register(event, DATA, [occurrence])
    quicklinks.code_for(occurrence)
    services.set_follow(member, event, True)
    assert EventFollow.objects.exists()
    CalendarFeed.objects.create(user=user, member=member)
    closure = Closure.objects.create(name="Herbstferien")
    ClosurePeriod.objects.create(
        closure=closure, name="Herbst", first=occurrence.starts_at.date(), last=occurrence.starts_at.date()
    )
    conversation = Conversation.objects.create(user=user)
    Message.objects.create(conversation=conversation, role="user", content="Wann ist Training?")


def test_all_pages_open(client, tech) -> None:
    sample_data(tech)
    for model, model_admin in admin.site._registry.items():
        if model not in portal_models():
            continue
        info = model._meta.app_label, model._meta.model_name
        assert client.get(reverse("admin:{}_{}_changelist".format(*info))).status_code == 200, model
        if model_admin.has_add_permission(type("R", (), {"user": tech})()):
            assert client.get(reverse("admin:{}_{}_add".format(*info))).status_code == 200, model
        if (obj := model._default_manager.first()) is not None:
            assert client.get(reverse("admin:{}_{}_change".format(*info), args=[obj.pk])).status_code == 200, model


def form_values(form) -> dict:
    data = {}
    for name, field in form.fields.items():
        value = form.initial.get(name, field.initial)
        if hasattr(value, "pk"):
            value = value.pk
        if isinstance(field, forms.SplitDateTimeField) and value:
            value = timezone.localtime(value)
            data[form.add_prefix(f"{name}_0")], data[form.add_prefix(f"{name}_1")] = value.date(), value.time()
        elif value is not None:
            data[form.add_prefix(name)] = value
    return data


def change_data(client, url: str) -> dict:
    """Formulardaten der Änderungsseite samt Unterlisten, wie der Browser sie schicken würde."""
    context = client.get(url).context
    data = form_values(context["adminform"].form)
    for inline in context["inline_admin_formsets"]:
        formset = inline.formset
        data.update(form_values(formset.management_form))
        data[f"{formset.prefix}-TOTAL_FORMS"] = len(formset.initial_forms)
        for form in formset.initial_forms:
            data.update(form_values(form))
    return data


def test_change_add_delete_logged_with_member_reference(client, tech) -> None:
    member = make_member(phone="0410 1")
    url = reverse("admin:members_member_change", args=[member.pk])
    data = change_data(client, url)
    data["phone"] = "0410 2"
    response = client.post(url, data)
    assert response.status_code == 302, response.context["adminform"].form.errors if response.context else ""
    entry = AuditEntry.objects.get(action="admin_change")
    assert entry.area == "admin" and entry.member_id == member.pk and entry.actor_id == tech.pk
    assert entry.changes == {"Telefon": ["0410 1", "0410 2"]}

    # Löschen geht über den Datenschutz-Dienst: Einträge zum Mitglied verschwinden, es bleibt der Löscheintrag
    client.post(reverse("admin:members_member_delete", args=[member.pk]), {"post": "yes"})
    assert not Member.objects.exists()
    assert not AuditEntry.objects.filter(member_id=member.pk).exists()
    assert AuditEntry.objects.filter(action="member_deleted", actor=tech).exists()

    entry = AuditEntry.objects.first()
    assert client.post(reverse("admin:core_auditentry_delete", args=[entry.pk]), {"post": "yes"}).status_code == 403


def test_inline_changes_logged(client, tech) -> None:
    member = make_member()
    user = make_user("mama@example.org")
    url = reverse("admin:members_member_change", args=[member.pk])
    data = change_data(client, url)
    data.update({"links-TOTAL_FORMS": 1, "links-0-user": user.pk, "links-0-kind": LinkKind.GUARDIAN})
    assert client.post(url, data).status_code == 302
    added = AuditEntry.objects.get(action="admin_add")
    assert added.member_id == member.pk and added.user_id == user.pk
    assert "Erziehungsberechtigt" in str(added.changes)
    assert not AuditEntry.objects.filter(action="admin_change").exists()  # Mitglied selbst unverändert

    data = change_data(client, url)
    data["links-0-DELETE"] = "on"
    assert client.post(url, data).status_code == 302
    assert not MemberLink.objects.exists()
    assert AuditEntry.objects.filter(action="admin_delete", user_id=user.pk, member_id=member.pk).exists()


def test_secrets_hidden(client, tech) -> None:
    token = "geheim-" + "x" * 30
    event = Event.objects.create(title="Randori", guests_welcome=True, guest_token=token)
    feed = CalendarFeed.objects.create(user=tech, member=make_member())
    page = client.get(reverse("admin:events_event_change", args=[event.pk])).content.decode()
    assert token not in page and "gehe…" in page
    data = change_data(client, reverse("admin:events_event_change", args=[event.pk]))
    data["title"] = "Randori-Lehrgang"
    assert client.post(reverse("admin:events_event_change", args=[event.pk]), data).status_code == 302
    event.refresh_from_db()
    assert event.guest_token == token  # bleibt beim Speichern erhalten
    assert token not in str(list(AuditEntry.objects.values_list("changes", "summary")))
    page = client.get(reverse("admin:events_calendarfeed_change", args=[feed.pk])).content.decode()
    assert feed.token not in page
    assert client.get(reverse("admin:events_guest_add")).status_code == 403
    assert not Guest.objects.exists()


def test_inline_without_own_reference_gets_parent_reference(client, tech) -> None:
    from portal.billing.models import Claim, ClaimLine
    from portal.events.tests.conftest import make_occurrence
    from portal.events.tests.test_calendar import take_part

    member = make_member()
    participation = take_part(make_occurrence(in_days=-3), member)
    claim = Claim.objects.create(member=member, month=date(2026, 11, 1), submitted_at=timezone.now(), submitted_by=tech)
    ClaimLine.objects.create(
        claim=claim,
        participation=participation,
        day=date(2026, 11, 3),
        event_title="Training",
        role_name="Trainer",
        minutes=90,
        hourly_rate=10,
        amount=15,
    )
    url = reverse("admin:billing_claim_change", args=[claim.pk])
    data = change_data(client, url)
    data[next(k for k in data if k.endswith("-0-id")).replace("-id", "-DELETE")] = "on"
    response = client.post(url, data)
    assert response.status_code == 302, response.context["errors"] if response.context else ""
    assert not ClaimLine.objects.exists()
    assert AuditEntry.objects.get(action="admin_delete").member_id == member.pk
