"""Geräte eines Turniers koppeln: QR-Code oder Einmalcode, dann ein Cookie im Browser des Geräts (Spec Stufe 1)."""

from __future__ import annotations

import io
import re
import secrets
from datetime import datetime, time, timedelta
from typing import Any

import segno
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Device, DeviceTask, Tournament

COOKIE = "tournament_device"
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # ohne 0/O, 1/I/L – leicht abzutippen
CODE_LENGTH = 6
CODE_MINUTES = 10
MIN_VALID = timedelta(hours=6)  # Wer erst nach Mitternacht koppelt, soll das Gerät trotzdem benutzen können


def normalize(code: str) -> str:
    return re.sub(r"[\s-]", "", code or "").upper()


def display_code(code: str) -> str:
    return f"{code[:3]}-{code[3:]}"


def _new_code() -> str:
    """Zufälliger Code, der unter allen noch einlösbaren Geräten nicht vorkommt."""
    for _ in range(50):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        if not _redeemable().filter(code=code).exists():
            return code
    raise RuntimeError("Kein freier Code gefunden.")


def _redeemable() -> Any:
    """Geräte, die noch per Code oder QR-Code gekoppelt werden können."""
    return Device.objects.filter(
        paired_at__isnull=True, revoked_at__isnull=True, code_expires_at__gt=timezone.now()
    ).select_related("tournament")


def _label(tournament: Tournament, task: str, mat: int | None) -> str:
    if task == DeviceTask.MAT and mat:
        return f"Matte {mat}"
    base = DeviceTask(task).label
    count = tournament.devices.filter(task=task, mat=mat).count()
    return base if count == 0 else f"{base} {count + 1}"


def _end_of_day(tournament: Tournament) -> datetime:
    midnight = datetime.combine(tournament.day + timedelta(days=1), time.min)
    return max(timezone.make_aware(midnight), timezone.now() + MIN_VALID)


def create(tournament: Tournament, task: str, mat: int | None = None, *, by: Any) -> Device:
    if task not in DeviceTask.values:
        raise ValueError(task)
    now = timezone.now()
    device = Device.objects.create(
        tournament=tournament,
        task=task,
        mat=mat,
        label=_label(tournament, task, mat),
        token=secrets.token_urlsafe(36),
        code=_new_code(),
        code_expires_at=now + timedelta(minutes=CODE_MINUTES),
        valid_until=_end_of_day(tournament),
    )
    services.log(tournament, by, "device_created", f"Gerät angelegt: {device.label}", {"device": device.pk})
    return device


def _pair(device: Device | None) -> Device | None:
    if device is None:
        return None
    access = secrets.token_hex(32)
    # bedingtes Update: Wer zuerst kommt, koppelt; ein zweiter Versuch geht ins Leere
    now = timezone.now()
    claimed = Device.objects.filter(
        pk=device.pk, paired_at__isnull=True, revoked_at__isnull=True, code_expires_at__gt=now
    ).update(access=access, paired_at=now)
    if not claimed:
        return None
    device.refresh_from_db()
    services.log(device.tournament, device, "device_paired", f"Gerät gekoppelt: {device.label}", {"device": device.pk})
    return device


def pair_by_code(code: str) -> Device | None:
    code = normalize(code)
    if not code:
        return None
    return _pair(_redeemable().filter(code=code).first())


def peek_token(token: str) -> Device | None:
    """Noch einlösbares Gerät zum QR-Token, ohne es zu verbrauchen (für die Rückfrage)."""
    return _redeemable().filter(token=token).first() if token else None


def pair_by_token(token: str) -> Device | None:
    if not token:
        return None
    return _pair(_redeemable().filter(token=token).first())


def revoke(device: Device, by: Any) -> None:
    if device.revoked_at is not None:
        return
    device.revoked_at = timezone.now()
    device.save(update_fields=["revoked_at"])
    services.log(device.tournament, by, "device_revoked", f"Gerät entzogen: {device.label}", {"device": device.pk})


def is_valid(device: Device) -> bool:
    return device.paired_at is not None and device.revoked_at is None and device.valid_until > timezone.now()


def current(request: HttpRequest, tournament: Tournament | None = None) -> Device | None:
    """Das mit diesem Browser gekoppelte, gültige Gerät (bei ``tournament`` nur eines dieses Turniers)."""
    access = request.COOKIES.get(COOKIE, "")
    if not access:
        return None
    device = Device.objects.select_related("tournament").filter(access=access).first()
    if device is None or not is_valid(device):
        return None
    if tournament is not None and device.tournament_id != tournament.pk:
        return None
    return device


def set_cookie(request: HttpRequest, response: HttpResponse, device: Device) -> None:
    max_age = max(int((device.valid_until - timezone.now()).total_seconds()), 0)
    response.set_cookie(
        COOKIE,
        device.access,
        max_age=max_age,
        secure=request.is_secure(),
        httponly=True,
        samesite="Lax",
    )


def start_url(device: Device) -> str:
    """Startseite des Geräts nach dem Koppeln."""
    return reverse("tournament_weigh", args=[device.tournament_id])


def pair_url(device: Device) -> str:
    return f"{settings.BASE_URL}{reverse('tournament_pair_token', args=[device.token])}"


def qr(device: Device, kind: str) -> bytes:
    """QR-Code der Koppel-Adresse als SVG oder PNG (schwarz auf weiß, auch im Dunkeln lesbar)."""
    buffer = io.BytesIO()
    image = segno.make(pair_url(device), error="m")
    if kind == "svg":
        image.save(
            buffer,
            kind="svg",
            scale=8,
            border=2,
            dark="black",
            light="white",
            xmldecl=False,
            svgclass=None,
            lineclass=None,
        )
    else:
        image.save(buffer, kind="png", scale=12, border=2, dark="black", light="white")
    return buffer.getvalue()
