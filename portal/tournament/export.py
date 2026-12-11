"""Excel-Export der Turnierergebnisse (Platzierungen und Kämpfe). Enthält personenbezogene Daten; die View
protokolliert jeden Export."""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from . import results, services
from .models import MatchStatus, Tournament

CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

PLACEMENT_COLUMNS = ["Gruppe", "Platz", "Nachname", "Vorname", "Verein", "Jahrgang"]
MATCH_COLUMNS = ["Matte", "Nr.", "Gruppe", "Weiß", "Blau", "Sieger", "Wertung", "Freundschaftskampf"]


def _sheet(workbook: Workbook, title: str, header: list[str], first: bool = False) -> Worksheet:
    sheet: Worksheet = workbook.active if first else workbook.create_sheet()
    sheet.title = title
    sheet.append(header)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    return sheet


def _fit(sheet: Worksheet) -> None:
    for index, column in enumerate(sheet.iter_cols(), start=1):
        width = max((len(str(cell.value)) for cell in column if cell.value is not None), default=4)
        sheet.column_dimensions[get_column_letter(index)].width = min(max(width + 2, 6), 50)


def workbook(t: Tournament) -> bytes:
    book = Workbook()
    placements = _sheet(book, "Platzierungen", PLACEMENT_COLUMNS, first=True)
    fights = _sheet(book, "Kämpfe", MATCH_COLUMNS)
    for group in t.groups.all():
        for p in results.placements(group) if results.has_results(group) else []:
            c = p.competitor
            placements.append([group.name, p.place, c.last_name, c.first_name, c.club, c.birth_year])
        for m in services.group_matches(group):
            if m.status == MatchStatus.VOID or m.is_bye:
                continue
            fights.append(
                [
                    m.mat or group.mat,
                    m.order,
                    group.name,
                    str(m.white) if m.white else "",
                    str(m.blue) if m.blue else "",
                    str(m.winner) if m.winner else "",
                    results.RESULT_LABELS.get(m.result, "") if m.status == MatchStatus.DONE else "",
                    "ja" if m.friendly else "nein",
                ]
            )
    _fit(placements)
    _fit(fights)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
