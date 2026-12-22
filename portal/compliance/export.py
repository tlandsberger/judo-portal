"""Excel-Übersicht der Erklärungen und Nachweise (ADR 0037, Stil wie ``events.export``)."""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from portal.accounts.models import User
from portal.members.models import Member

from .models import Template
from .services import Requirement

CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FILENAME = "erklaerungen-und-nachweise.xlsx"

STATE_WORDS = {
    "missing": "fehlt",
    "ok": "in Ordnung",
    "expiring": "läuft bald ab",
    "expired": "abgelaufen",
    "pending": "wird geprüft",
    "rejected": "abgelehnt",
    "announced": "angekündigt",
}


def state_date(row: Requirement) -> str:
    """Datum zum Stand: Abgabe einer Erklärung, sonst Ablaufdatum bzw. Ausstellung des Nachweises."""
    if row.statement is not None:
        return f"{row.statement.given_at:%d.%m.%Y}"
    if row.proof is not None:
        shown = row.proof.valid_until or row.proof.issued_on
        return f"{shown:%d.%m.%Y}" if shown else ""
    return ""


def _label(template: Template, row: Requirement) -> str:
    return f"{template.name} {row.year}" if row.year else template.name


def _cell(row: Requirement) -> str:
    word = "bald fällig" if row.state == "expiring" and row.year else STATE_WORDS.get(row.state, row.state)
    date_text = state_date(row)
    return f"{word}, {date_text}" if date_text else word


def overview_xlsx(rows: list[tuple[Member, User | None, list[Requirement]]]) -> bytes:
    """Eine Zeile je Mitglied, eine Spalte je Vorlage (und Jahr) mit Statuswort und Datum."""
    columns: list[str] = []
    for _member, _user, requirements in rows:
        for requirement in requirements:
            label = _label(requirement.template, requirement)
            if label not in columns:
                columns.append(label)
    workbook = Workbook()
    sheet: Worksheet = workbook.active
    sheet.title = "Übersicht"
    sheet.append(["Nachname", "Vorname", "Benutzer", *columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    for member, user, requirements in rows:
        by_label = {_label(r.template, r): _cell(r) for r in requirements}
        sheet.append(
            [member.last_name, member.first_name, "verknüpft" if user else "kein Benutzer verknüpft"]
            + [by_label.get(column, "") for column in columns]
        )
    for index, column in enumerate(sheet.iter_cols(), start=1):
        width = max((len(str(cell.value)) for cell in column if cell.value is not None), default=4)
        sheet.column_dimensions[get_column_letter(index)].width = min(max(width + 2, 6), 50)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
