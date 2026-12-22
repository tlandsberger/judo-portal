from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from portal.events.tests.conftest import make_occurrence
from portal.tournament import devices, services
from portal.tournament.models import Device, TournamentLog

COOKIE = "tournament_device"


@pytest.fixture
def tournament(head):
    return services.create_for_occurrence(make_occurrence().pk, head)


@pytest.fixture
def scale(tournament, head) -> Device:
    return devices.create(tournament, "scale", by=head)


def _display_code(device: Device) -> str:
    return f"{device.code[:3]}-{device.code[3:]}".lower() + " "


def test_create_scale(tournament, head) -> None:
    first = devices.create(tournament, "scale", by=head)
    second = devices.create(tournament, "scale", by=head)
    assert first.label == "Waage" and second.label == "Waage 2"
    assert len(first.token) == 48 and len(first.code) == 6
    assert set(first.code) <= set(devices.ALPHABET)
    assert first.code_expires_at - timezone.now() <= timedelta(minutes=10)
    assert first.valid_until > timezone.now()
    assert first.access == "" and first.paired_at is None
    assert TournamentLog.objects.filter(tournament=tournament, action="device_created").count() == 2


def test_pair_by_code_once(client, scale) -> None:
    response = client.post(reverse("tournament_pair"), {"code": _display_code(scale)})
    assert response.status_code == 302
    assert response.url == reverse("tournament_weigh", args=[scale.tournament_id])
    scale.refresh_from_db()
    assert scale.paired_at is not None and len(scale.access) == 64
    cookie = response.cookies[COOKIE]
    assert cookie.value == scale.access and cookie["httponly"] and cookie["samesite"] == "Lax"
    again = client.post(reverse("tournament_pair"), {"code": scale.code})
    assert again.status_code == 200
    assert "Code ungültig oder abgelaufen" in again.content.decode()


def test_pair_by_code_expired(client, scale) -> None:
    Device.objects.filter(pk=scale.pk).update(code_expires_at=timezone.now() - timedelta(minutes=1))
    assert devices.pair_by_code(scale.code) is None
    response = client.post(reverse("tournament_pair"), {"code": scale.code})
    assert "Code ungültig oder abgelaufen" in response.content.decode()
    assert COOKIE not in response.cookies


def test_pair_by_code_after_eleven_minutes(scale, monkeypatch) -> None:
    later = timezone.now() + timedelta(minutes=11)
    monkeypatch.setattr(devices.timezone, "now", lambda: later)
    assert devices.pair_by_code(scale.code) is None


def test_pair_by_qr_token_once(client, scale) -> None:
    url = reverse("tournament_pair_token", args=[scale.token])
    preview = client.get(url)
    assert preview.status_code == 200 and COOKIE not in preview.cookies
    assert "koppeln" in preview.content.decode()
    scale.refresh_from_db()
    assert scale.paired_at is None
    response = client.post(url)
    assert response.status_code == 302
    assert response.url == reverse("tournament_weigh", args=[scale.tournament_id])
    assert response.cookies[COOKIE].value
    again = client.post(url)
    assert again.status_code == 200
    assert "Code ungültig oder abgelaufen" in again.content.decode()
    assert "Code ungültig oder abgelaufen" in client.get(url).content.decode()


def test_pair_by_token_expired(scale) -> None:
    Device.objects.filter(pk=scale.pk).update(code_expires_at=timezone.now() - timedelta(seconds=1))
    assert devices.pair_by_token(scale.token) is None


def test_revoked_cannot_pair(scale, head) -> None:
    devices.revoke(scale, head)
    assert devices.pair_by_code(scale.code) is None


def test_codes_unique_among_valid(tournament, head) -> None:
    codes = {devices.create(tournament, "scale", by=head).code for _ in range(20)}
    assert len(codes) == 20


def test_device_limited_to_task_and_tournament(client, scale, head) -> None:
    other = services.create_for_occurrence(make_occurrence().pk, head)
    client.post(reverse("tournament_pair_token", args=[scale.token]))
    weigh = reverse("tournament_weigh", args=[scale.tournament_id])
    assert client.get(weigh).status_code == 200
    assert client.get(reverse("tournament_competitors", args=[scale.tournament_id])).status_code == 403
    assert client.get(reverse("tournament_weigh", args=[other.pk])).status_code == 403
    devices.revoke(scale, head)
    assert client.get(weigh).status_code == 403


def test_device_expired_valid_until(client, scale) -> None:
    client.post(reverse("tournament_pair_token", args=[scale.token]))
    weigh = reverse("tournament_weigh", args=[scale.tournament_id])
    assert client.get(weigh).status_code == 200
    Device.objects.filter(pk=scale.pk).update(valid_until=timezone.now() - timedelta(minutes=1))
    assert client.get(weigh).status_code == 403


def test_anonymous_goes_to_login(client, tournament) -> None:
    response = client.get(reverse("tournament_weigh", args=[tournament.pk]))
    assert response.status_code == 302 and "login" in response.url


def test_user_without_role_forbidden(client, trainer, tournament) -> None:
    client.force_login(trainer)
    assert client.get(reverse("tournament_weigh", args=[tournament.pk])).status_code == 403


def test_head_may_weigh(client, head, tournament) -> None:
    client.force_login(head)
    assert client.get(reverse("tournament_weigh", args=[tournament.pk])).status_code == 200


def test_devices_page(client, head, tournament) -> None:
    client.force_login(head)
    url = reverse("tournament_devices", args=[tournament.pk])
    assert client.get(url).status_code == 200
    response = client.post(url, {"action": "create", "task": "scale"}, follow=True)
    device = Device.objects.get()
    body = response.content.decode()
    assert f"{device.code[:3]}-{device.code[3:]}" in body
    qr = client.get(reverse("tournament_device_qr", args=[tournament.pk, device.pk, "svg"]))
    assert qr.status_code == 200 and qr["Content-Type"] == "image/svg+xml"
    png = client.get(reverse("tournament_device_qr", args=[tournament.pk, device.pk, "png"]))
    assert png["Content-Type"] == "image/png"
    # nur Waage anlegbar
    client.post(url, {"action": "create", "task": "mat"})
    assert Device.objects.count() == 1
    client.post(url, {"action": "revoke", "device": device.pk})
    device.refresh_from_db()
    assert device.revoked_at is not None
    assert TournamentLog.objects.filter(action="device_revoked").exists()


def test_devices_page_needs_manage(client, scale, trainer) -> None:
    url = reverse("tournament_devices", args=[scale.tournament_id])
    client.force_login(trainer)
    assert client.get(url).status_code == 403


def test_device_cannot_open_devices_page(client, scale) -> None:
    client.post(reverse("tournament_pair_token", args=[scale.token]))
    assert client.get(reverse("tournament_devices", args=[scale.tournament_id])).status_code == 403
