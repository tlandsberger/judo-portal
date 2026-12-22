"""Dateien für Übungsleiter und Geschäftsstelle: PDF-Dateiname, CSV und ZIP je Monat (ADR 0014, 0038)."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date

from django.utils import formats, timezone
from django.utils.text import slugify

from . import pdf, services
from .models import Claim

CSV_HEADER = [
    "Monat",
    "Nachname",
    "Vorname",
    "Mitgliedsnummer",
    "Stunden",
    "Betrag (€)",
    "Freigegeben am",
    "Verspätet",
    "Korrigiert",  # neue Spalten hinten, damit bestehende Auswertungen weiter passen
    "Ersetzt Freigabe vom",
]


def pdf_name(claim: Claim) -> str:
    """Nachname als Slug: kein Leerzeichen, Umlaut oder Schrägstrich in Header, Mailanhang und ZIP."""
    return f"abrechnung-{claim.month:%Y-%m}-{slugify(claim.member.last_name) or claim.member_id}.pdf"


def csv_name(month: date) -> str:
    return f"abrechnung-{month:%Y-%m}.csv"


def _day(moment: object) -> str:
    return formats.date_format(timezone.localtime(moment), "d.m.Y") if moment else ""  # type: ignore[arg-type]


def month_csv(month: date) -> str:
    """Alle freigegebenen Abrechnungen eines Monats, eine Zeile je Übungsleiter (Semikolon, mit BOM für Excel)."""
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for claim in services.approved_for_month(month):
        writer.writerow(
            [
                f"{month:%m/%Y}",
                claim.member.last_name,
                claim.member.first_name,
                claim.member.member_number or "",
                formats.number_format(claim.hours, 2),
                formats.number_format(claim.total_amount, 2),
                _day(claim.decided_at),
                "ja" if claim.is_late else "nein",
                "ja" if claim.is_corrected else "nein",
                _day(claim.corrected_from),
            ]
        )
    return out.getvalue()


def _unique(name: str, taken: set[str]) -> str:
    stem, dot, ext = name.rpartition(".")
    candidate, number = name, 1
    while candidate in taken:
        number += 1
        candidate = f"{stem}-{number}{dot}{ext}"
    taken.add(candidate)
    return candidate


def month_zip(month: date) -> bytes | None:
    """ZIP mit der CSV und den PDFs aller freigegebenen Abrechnungen des Monats; ``None`` ohne Freigaben."""
    claims = list(services.approved_for_month(month))
    if not claims:
        return None
    buffer = io.BytesIO()
    taken: set[str] = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_unique(csv_name(month), taken), month_csv(month).encode("utf-8"))
        for claim in claims:
            archive.writestr(_unique(pdf_name(claim), taken), pdf.render(claim))
    return buffer.getvalue()
