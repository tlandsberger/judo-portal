"""Benutzer löschen: von Hand, als Rückfrage nach Lösen oder Rollenentzug, Aufräumen deaktivierter (ADR 0015)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from portal.accounts.models import Role, User
from portal.core.models import AuditEntry
from portal.members.models import Member, MemberLink
from portal.privacy import services

from .conftest import make_user

pytestmark = pytest.mark.django_db


def test_manual_delete_keeps_members_and_sends_mail(client, head, parent, child, django_capture_on_commit_callbacks):
    client.force_login(head)
    page = client.get(reverse("edit_user", args=[parent.pk])).content.decode()
    assert f'href="{reverse("user_delete", args=[parent.pk])}"' in page
    confirm = client.get(reverse("user_delete", args=[parent.pk])).content.decode()
    assert "Mia Muster" in confirm
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(reverse("user_delete", args=[parent.pk]), {"confirm": "on"})
    assert response.url == reverse("user_list")
    assert not User.objects.filter(pk=parent.pk).exists()
    assert Member.objects.filter(pk=child.pk).exists()
    assert mail.outbox[-1].to == ["eltern@example.org"]
    assert "durch die Vereinsverwaltung" in mail.outbox[-1].body
    assert AuditEntry.objects.filter(action="user_deleted").exists()


def test_delete_needs_confirmation(client, head, parent):
    client.force_login(head)
    client.post(reverse("user_delete", args=[parent.pk]), {})
    assert User.objects.filter(pk=parent.pk).exists()


def test_cannot_delete_self_or_admin_as_department_head(client, head):
    admin = make_user("admin@example.org", Role.ADMIN)
    client.force_login(head)
    for target in (head, admin):
        page = client.get(reverse("user_delete", args=[target.pk])).content.decode()
        assert "alert-error" in page
        client.post(reverse("user_delete", args=[target.pk]), {"confirm": "on"})
        assert User.objects.filter(pk=target.pk).exists()
    assert (
        f'href="{reverse("user_delete", args=[head.pk])}"'
        not in client.get(reverse("edit_user", args=[head.pk])).content.decode()
    )


def test_trainers_cannot_delete_users(client, trainer, parent):
    client.force_login(trainer)
    assert client.post(reverse("user_delete", args=[parent.pk]), {"confirm": "on"}).status_code == 403
    assert User.objects.filter(pk=parent.pk).exists()


def test_unlinking_last_member_asks_to_delete(client, head, parent, child):
    link = MemberLink.objects.get(user=parent, member=child)
    client.force_login(head)
    response = client.post(reverse("member_unlink", args=[child.pk, link.pk]))
    back = reverse("member_detail", args=[child.pk])
    assert response.url == f"{reverse('user_delete', args=[parent.pk])}?weiter={back}"
    page = client.get(response.url).content.decode()
    assert "hat kein Mitglied und keine Rolle mehr" in page and "Behalten" in page
    response = client.post(reverse("user_delete", args=[parent.pk]), {"confirm": "on", "weiter": back})
    assert response.url == back


def test_unlinking_with_other_member_left_does_not_ask(client, head, parent, child):
    other = Member.objects.create(first_name="Ben", last_name="Muster", birth_date=child.birth_date)
    MemberLink.objects.create(user=parent, member=other, kind="guardian")
    link = MemberLink.objects.get(user=parent, member=child)
    client.force_login(head)
    response = client.post(reverse("member_unlink", args=[child.pk, link.pk]))
    assert response.url == reverse("member_detail", args=[child.pk])


def test_foreign_back_url_is_ignored(client, head, parent):
    client.force_login(head)
    page = client.get(reverse("user_delete", args=[parent.pk]), {"weiter": "https://example.com/"}).content.decode()
    assert "example.com" not in page


def test_removing_last_role_asks_to_delete(client, head):
    trainer = make_user("ul@example.org", Role.TRAINER)
    client.force_login(head)
    response = client.post(reverse("edit_user", args=[trainer.pk]), {"first_name": "Ul", "last_name": "", "roles": []})
    assert response.url == f"{reverse('user_delete', args=[trainer.pk])}?weiter={reverse('user_list')}"


def test_removing_role_with_member_left_does_not_ask(client, head, trainer):
    client.force_login(head)
    response = client.post(
        reverse("edit_user", args=[trainer.pk]), {"first_name": "Anna", "last_name": "", "roles": []}
    )
    assert response.url == reverse("user_list")


def _deactivate(client, actor, user):
    client.force_login(actor)
    client.post(reverse("toggle_active", args=[user.pk]))
    user.refresh_from_db()


def test_inactive_user_without_member_is_noticed_then_deleted(client, head, django_capture_on_commit_callbacks):
    user = make_user("weg@example.org")
    _deactivate(client, head, user)
    assert user.deactivated_at is not None
    when = services.inactive_deletion_date(user)
    assert when is not None
    today = timezone.localdate()
    assert services.send_inactive_notices(today) == 0
    assert services.delete_inactive_users(when) == 0  # ohne Hinweis kein Löschen
    notice_day = services._add_months(when, -1)
    assert services.send_inactive_notices(notice_day - timedelta(days=1)) == 0
    assert services.send_inactive_notices(notice_day) == 1
    assert services.send_inactive_notices(notice_day + timedelta(days=1)) == 0  # nur einmal
    assert mail.outbox[-1].to == ["weg@example.org"]
    assert f"{when:%d.%m.%Y}" in mail.outbox[-1].subject
    assert services.delete_inactive_users(when - timedelta(days=1)) == 0
    with django_capture_on_commit_callbacks(execute=True):
        assert services.delete_inactive_users(when) == 1
    assert not User.objects.filter(pk=user.pk).exists()
    assert "deaktiviert und ohne Mitglied" in mail.outbox[-1].body


def test_inactive_user_with_member_or_role_stays(client, head, parent, child):
    trainer = make_user("ul@example.org", Role.TRAINER)
    for user in (parent, trainer):
        _deactivate(client, head, user)
    far = timezone.localdate() + timedelta(days=400)
    assert services.send_inactive_notices(far) == 0
    assert services.delete_inactive_users(far) == 0


def test_reactivation_resets_clock(client, head):
    user = make_user("weg@example.org")
    _deactivate(client, head, user)
    services.send_inactive_notices(services.inactive_deletion_date(user))
    _deactivate(client, head, user)  # wieder aktiv
    assert user.is_active and user.deactivated_at is None and user.deletion_notice_sent_at is None
    assert services.delete_inactive_users(timezone.localdate() + timedelta(days=400)) == 0
