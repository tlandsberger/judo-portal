"""PDF nach der Vereinsvorlage: eine Seite je Rolle."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest
from django.utils import timezone

from portal.billing import pdf, services
from portal.events import services as events
from portal.events.models import Event

from .conftest import make_shift, month_ago, set_rate
from .test_views import pdf_text

pytestmark = pytest.mark.django_db


def pages(content: bytes) -> int:
    return content.count(b"/Type /Page\n") or content.count(b"/Type /Page ")


def test_one_page_per_role(trainer, head):
    set_rate(trainer, "Trainer", "13.00")
    set_rate(trainer, "Co-Trainer", "20.00")
    first = month_ago()
    for days in (6, 13, 20, 27):
        make_shift(trainer, first + timedelta(days=days))
    make_shift(trainer, first + timedelta(days=15), role_name="Co-Trainer", hours=2)
    Event.objects.filter(title__startswith="Training").update(location="Rud.-Breitschd.-Str. - Dojo")
    claim = services.submit(events.own_member(trainer), first, trainer)
    services.approve(claim, head)

    assert [sheet.role for sheet in pdf.sheets(claim)] == ["Trainer", "Co-Trainer"]
    content = pdf.render(claim)
    if path := os.environ.get("PORTAL_PDF_SAMPLE"):
        with open(path, "wb") as file:
            file.write(content)
    assert pages(content) == 2
    text = pdf_text(content)
    assert "Tätigkeitsnachweis für Trainer & Übungsleiter" in text
    assert r"Judo \(Trainer\)" in text and r"Judo \(Co-Trainer\)" in text
    assert "13,00 €  pro Stunde" in text and "78,00 €" in text  # 4 × 1,5 Stunden
    assert "20,00 €  pro Stunde" in text and "40,00 €" in text
    assert "Rud.-Breitschd.-Str. - Dojo" in text and "18:00" in text and "19:30" in text
    assert "Judo / 05" in text
    claim.refresh_from_db()
    assert f"Elektronisch eingereicht am {timezone.localtime(claim.submitted_at):%d.%m.%Y %H:%M} Uhr" in text
    assert f"von {trainer.display_name}" in text
    assert f"Elektronisch freigegeben am {timezone.localtime(claim.decided_at):%d.%m.%Y %H:%M} Uhr" in text
    assert f"von {head.display_name}" in text


def test_hours_without_trailing_zeros():
    assert pdf._hours(90) == "1,5"
    assert pdf._hours(360) == "6"
    assert pdf._hours(50) == "0,83"
