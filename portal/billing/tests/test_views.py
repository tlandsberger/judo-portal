"""Seiten der Abrechnung: Rechte, Einreichen, Freigeben, PDF, CSV, Stundensätze."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from portal.billing import services
from portal.billing.models import Claim, ClaimStatus, Rate
from portal.events import services as events
from portal.members.tests.conftest import PASSWORD

from .conftest import make_shift, month_ago, role, set_rate

pytestmark = pytest.mark.django_db


def login(client, user):
    assert client.login(email=user.email, password=PASSWORD)


def month_url(name, month):
    return reverse(name, args=[month.year, month.month])


def test_rights(client, trainer, parent, head):
    login(client, parent)
    assert client.get(reverse("billing_index")).status_code == 403
    assert client.get(reverse("claim_list")).status_code == 403
    assert client.get(reverse("rate_list")).status_code == 403
    login(client, trainer)
    assert client.get(reverse("billing_index")).status_code == 200
    assert client.get(reverse("claim_list")).status_code == 403
    login(client, head)
    assert client.get(reverse("billing_index")).url == reverse("claim_list")


def test_trainer_submits_month(client, trainer):
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    login(client, trainer)
    page = client.get(month_url("billing_month", month_ago()))
    assert "22,50 €" in page.content.decode() and "einreichen" in page.content.decode()
    response = client.post(month_url("billing_submit", month_ago()), follow=True)
    assert "ist eingereicht" in response.content.decode()
    assert Claim.objects.get().status == ClaimStatus.SUBMITTED


def test_correct_minutes_until_submitted(client, trainer):
    set_rate(trainer)
    shift = make_shift(trainer, month_ago() + timedelta(days=2))
    login(client, trainer)
    url = reverse("hours_confirm", args=[shift.occurrence_id])
    client.post(url, {"minutes": "60"})
    shift.refresh_from_db()
    assert shift.minutes == 60
    services.submit(events.own_member(trainer), month_ago(), trainer)
    response = client.post(url, {"minutes": "120"}, follow=True)
    assert "schon zur Abrechnung eingereicht" in response.content.decode()
    shift.refresh_from_db()
    assert shift.minutes == 60


def test_head_approves_and_downloads(client, trainer, other_trainer, head):
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    claim = services.submit(events.own_member(trainer), month_ago(), trainer)
    login(client, other_trainer)
    assert client.get(reverse("claim_detail", args=[claim.pk])).status_code == 403
    login(client, trainer)
    assert client.get(reverse("claim_detail", args=[claim.pk])).status_code == 200
    assert client.post(reverse("claim_approve", args=[claim.pk])).status_code == 403
    assert client.get(reverse("claim_pdf", args=[claim.pk])).status_code == 404  # noch nicht freigegeben
    login(client, head)
    assert "Zu prüfen" in client.get(reverse("claim_list")).content.decode()
    client.post(reverse("claim_approve", args=[claim.pk]))
    claim.refresh_from_db()
    assert claim.status == ClaimStatus.APPROVED
    pdf = client.get(reverse("claim_pdf", args=[claim.pk]))
    assert pdf["Content-Type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    csv = client.get(month_url("claim_csv", month_ago())).content.decode("utf-8-sig")
    assert csv.splitlines()[1].split(";")[1:3] == ["Trainer", "Anna"]
    assert csv.splitlines()[1].split(";")[4:6] == ["1,50", "22,50"]
    assert csv.splitlines()[1].split(";")[7:] == ["nein", "nein", ""]
    login(client, trainer)
    assert client.get(reverse("claim_pdf", args=[claim.pk])).status_code == 200


def test_send_back_needs_feedback(client, trainer, head):
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    claim = services.submit(events.own_member(trainer), month_ago(), trainer)
    login(client, head)
    client.post(reverse("claim_send_back", args=[claim.pk]), {"feedback": ""})
    assert Claim.objects.get().status == ClaimStatus.SUBMITTED
    client.post(reverse("claim_send_back", args=[claim.pk]), {"feedback": "Bitte prüfen"})
    assert Claim.objects.get().status == ClaimStatus.RETURNED


def test_rates_pages(client, trainer, head):
    member = events.own_member(trainer)
    login(client, head)
    assert "kein Satz" in client.get(reverse("rate_list")).content.decode()
    url = reverse("rate_member", args=[member.pk])
    data = {"role": role("Trainer").pk, "hourly_rate": "15.00", "valid_from": "2026-01-01"}
    client.post(url, data)
    assert Rate.objects.get().hourly_rate == Decimal("15.00")
    response = client.post(url, data)
    assert "schon einen Satz" in response.content.decode()
    response = client.post(url, {**data, "role": role("Prüfer").pk})  # nicht abrechnungsrelevant
    assert Rate.objects.count() == 1
    client.post(reverse("rate_delete", args=[Rate.objects.get().pk]))
    assert not Rate.objects.exists()


def test_start_page_shows_pending_claims_for_head(client, trainer, head):
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    services.submit(events.own_member(trainer), month_ago(), trainer)
    login(client, head)
    assert "1 Abrechnung zu prüfen" in client.get(reverse("home")).content.decode()
    login(client, trainer)
    assert "zu prüfen" not in client.get(reverse("home")).content.decode()


def test_own_billing_has_no_link_to_claim_list(client, trainer):
    """„Meine Abrechnung“ und die Verwaltung „Abrechnungen“ sind getrennt – auch für Übungsleiter mit Leitungsrolle."""
    from portal.accounts.models import Role

    trainer.set_roles([Role.TRAINER, Role.DEPARTMENT_HEAD])
    trainer.save()
    login(client, trainer)
    main = client.get(reverse("billing_index")).content.decode().split("<aside", 1)[0]
    assert f'href="{reverse("claim_list")}"' not in main
    claims = client.get(reverse("claim_list")).content.decode().split("<aside", 1)[0]
    assert f'href="{reverse("billing_index")}"' not in claims
    assert reverse("rate_list") in claims


def pdf_text(content: bytes) -> str:
    """Text aus den (komprimierten) Inhalts-Streams des PDFs."""
    import re
    import zlib

    streams = re.findall(rb"stream\r?\n(.*?)\r?\nendstream", content, re.S)
    text = b""
    for stream in streams:
        try:
            text += zlib.decompress(stream)
        except zlib.error:
            text += stream
    return text.decode("cp1252", "replace")


def test_head_reopens_approved_claim_after_confirmation(client, trainer, head):
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    member = events.own_member(trainer)
    claim = services.submit(member, month_ago(), trainer)
    services.approve(claim, head)
    login(client, head)
    page = client.get(reverse("claim_detail", args=[claim.pk])).content.decode()
    assert "Reklamieren" in page and 'data-confirm-dialog="reklamieren-bestaetigen"' in page
    assert "korrigierte" not in pdf_text(client.get(reverse("claim_pdf", args=[claim.pk])).content)
    # Ohne Bestätigung zeigt der Server den Dialog und ändert nichts
    url = reverse("claim_send_back", args=[claim.pk])
    page = client.post(url, {"feedback": "Datum falsch"}).content.decode()
    assert '<dialog id="reklamieren-bestaetigen" class="modal" aria-labelledby="reklamieren-titel" open>' in page
    assert "Datum falsch" in page
    assert Claim.objects.get().status == ClaimStatus.APPROVED
    response = client.post(url, {"feedback": "Datum falsch", "confirmed": "1"}, follow=True)
    assert "Die Freigabe ist zurückgenommen" in response.content.decode()
    assert Claim.objects.get().status == ClaimStatus.RETURNED
    # Erneut eingereicht und freigegeben: PDF und Liste zeigen „korrigiert“
    services.approve(services.submit(member, month_ago(), trainer), head)
    text = pdf_text(client.get(reverse("claim_pdf", args=[claim.pk])).content)
    assert "korrigiert" in text and "Korrigierte Abrechnung: ersetzt die am" in text
    assert "korrigiert</span>" in client.get(reverse("claim_list")).content.decode()
    csv = client.get(month_url("claim_csv", month_ago())).content.decode("utf-8-sig").splitlines()
    assert csv[0].split(";")[8:] == ["Korrigiert", "Ersetzt Freigabe vom"]
    claim.refresh_from_db()
    assert csv[1].split(";")[8:] == ["ja", f"{timezone.localtime(claim.corrected_from):%d.%m.%Y}"]


def test_only_heads_may_reopen(client, trainer, head):
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    claim = services.submit(events.own_member(trainer), month_ago(), trainer)
    services.approve(claim, head)
    login(client, trainer)
    assert "Reklamieren" not in client.get(reverse("claim_detail", args=[claim.pk])).content.decode()
    response = client.post(reverse("claim_send_back", args=[claim.pk]), {"feedback": "x", "confirmed": "1"})
    assert response.status_code == 403
    assert Claim.objects.get().status == ClaimStatus.APPROVED


def test_review_groups_hours_of_all_trainers_by_occurrence(client, trainer, other_trainer, head):
    """Prüfansicht: Stunden aller Übungsleiter je Termin; auffällig sind abgesagte Termine und zu viele Minuten."""
    from portal.events.models import Participation

    set_rate(trainer)
    set_rate(other_trainer, "Co-Trainer")
    day = month_ago() + timedelta(days=2)
    anna = make_shift(trainer, day)
    occurrence = anna.occurrence
    ben = events.set_team(occurrence, events.own_member(other_trainer), role("Co-Trainer"))
    events.confirm(ben, occurrence.minutes + 30)  # mehr als der Termin
    later = make_shift(trainer, day + timedelta(days=3))
    services.submit(events.own_member(trainer), month_ago(), trainer)
    claim_ben = services.submit(events.own_member(other_trainer), month_ago(), other_trainer)
    services.approve(claim_ben, head)
    login(client, head)
    response = client.get(reverse("claim_review"))
    groups = response.context["groups"]
    assert [group.occurrence for group in groups] == [occurrence, later.occurrence]
    assert {row.line.participation for row in groups[0].lines} == {anna, ben}
    assert [row.too_long for row in groups[0].lines if row.line.participation == ben] == [True]
    assert groups[0].has_issue and not groups[1].has_issue
    page = response.content.decode()
    assert "länger als der Termin" in page and "1 auffällig" in page
    # Nur zu prüfen: Bens freigegebene Abrechnung fehlt
    pending = client.get(reverse("claim_review"), {"pending": "1"}).context["groups"]
    assert all(row.line.participation != ben for group in pending for row in group.lines)
    assert Participation.objects.filter(pk=ben.pk).exists()


def test_review_only_for_deciders(client, trainer, head):
    login(client, trainer)
    assert client.get(reverse("claim_review")).status_code == 403
    login(client, head)
    page = client.get(reverse("claim_review")).content.decode()
    assert "Für diesen Monat sind keine Stunden eingereicht." in page
    assert reverse("claim_review") in client.get(reverse("claim_list")).content.decode()


def test_submit_notice_hook_called(client, trainer, monkeypatch):
    monkeypatch.setattr(services, "_submit_notices", [])
    seen = []

    def check(member, month):
        seen.append(month)
        return f"Hinweis {month.year}"

    services.register_submit_notice(check)
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    login(client, trainer)
    response = client.post(month_url("billing_submit", month_ago()), follow=True)
    assert "Hinweis" in response.content.decode()
    assert seen == [month_ago()]


def test_year_total_counts_submitted_and_approved_only(trainer):
    member = events.own_member(trainer)
    year = timezone.localdate().year
    for number, status, amount in [
        (1, ClaimStatus.SUBMITTED, "10"),
        (2, ClaimStatus.APPROVED, "20"),
        (3, ClaimStatus.RETURNED, "40"),
    ]:
        Claim.objects.create(
            member=member,
            month=timezone.localdate().replace(year=year, month=number, day=1),
            status=status,
            submitted_at=timezone.now(),
            total_amount=Decimal(amount),
        )
    Claim.objects.create(
        member=member,
        month=timezone.localdate().replace(year=year - 1, month=1, day=1),
        submitted_at=timezone.now(),
        total_amount=Decimal("80"),
    )
    assert services.year_total(member, year) == Decimal("30")
    assert services.year_total(member, year + 5) == Decimal("0")


def approve_both(trainer, other_trainer, head):
    for user in (trainer, other_trainer):
        set_rate(user)
        make_shift(user, month_ago() + timedelta(days=2))
        services.approve(services.submit(events.own_member(user), month_ago(), user), head)


def test_zip_contains_pdfs_and_csv(client, trainer, other_trainer, head):
    import io
    import zipfile

    from portal.billing import export

    approve_both(trainer, other_trainer, head)
    login(client, head)
    assert "ZIP" in client.get(reverse("claim_list")).content.decode()
    response = client.get(month_url("claim_zip", month_ago()))
    assert response["Content-Type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    month = f"{month_ago():%Y-%m}"
    # beide heißen Trainer mit Nachnamen: der zweite Name bekommt eine Nummer
    assert sorted(archive.namelist()) == [
        f"abrechnung-{month}-trainer-2.pdf",
        f"abrechnung-{month}-trainer.pdf",
        f"abrechnung-{month}.csv",
    ]
    assert archive.read(f"abrechnung-{month}.csv").decode("utf-8") == export.month_csv(month_ago())
    assert archive.read(f"abrechnung-{month}-trainer.pdf").startswith(b"%PDF")


def test_zip_rights_and_empty_month(client, trainer, head):
    set_rate(trainer)
    make_shift(trainer, month_ago() + timedelta(days=2))
    claim = services.submit(events.own_member(trainer), month_ago(), trainer)
    login(client, trainer)
    assert client.get(month_url("claim_zip", month_ago())).status_code == 403
    login(client, head)
    assert client.get(month_url("claim_zip", month_ago())).status_code == 404  # nur eingereicht
    services.approve(claim, head)
    assert client.get(month_url("claim_zip", month_ago())).status_code == 200
