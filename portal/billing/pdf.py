"""PDF einer freigegebenen Abrechnung nach der Vereinsvorlage „Tätigkeitsnachweis für Trainer & Übungsleiter“.

Eine Seite je Rolle, weil der Verein je Rolle einen eigenen Nachweis braucht (fpdf2, Kernschrift mit cp1252; ADR 0014).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.utils import formats, timezone
from fpdf import FPDF

from portal.events.models import ParticipantRole

from .models import Claim, ClaimLine

DEPARTMENT = "Judo / 05"
COURSE = "Judo"
PLACE = "Wedel"
CONTACT = "trainer@wedeler-tsv.de"

MARGIN = 18
# Spaltenbreiten wie in der Vorlage: Stammdaten links, dann Datum, Wochentag, Ort, Beginn, Ende, Stunden
WIDTHS = (87.0, 19.5, 28.5, 61.5, 18.5, 18.5, 27.5)
LEFT_ROWS = 20  # Zeilen des Stammdaten-Blocks unter den Spaltenköpfen
GREY = 191


@dataclass
class Sheet:
    """Eine Seite: alle Zeilen einer Rolle."""

    role: str
    lines: list[ClaimLine] = field(default_factory=list)

    @property
    def minutes(self) -> int:
        return sum(line.minutes for line in self.lines)

    @property
    def amount(self) -> Decimal:
        return sum((line.amount for line in self.lines), Decimal("0"))

    @property
    def rates(self) -> str:
        rates = sorted({line.hourly_rate for line in self.lines})
        return " / ".join(_euro(rate) for rate in rates)


def sheets(claim: Claim) -> list[Sheet]:
    """Zeilen nach Rolle getrennt, in der Reihenfolge der Rollen."""
    by_role: dict[str, Sheet] = {}
    lines = claim.lines.select_related("participation__occurrence__event")
    for line in lines:
        by_role.setdefault(line.role_name, Sheet(line.role_name)).lines.append(line)
    order = dict(ParticipantRole.objects.filter(name__in=by_role).values_list("name", "order"))
    return sorted(by_role.values(), key=lambda sheet: (order.get(sheet.role, 999), sheet.role))


def _euro(value: Decimal) -> str:
    return f"{formats.number_format(value, 2, force_grouping=True)} €"


def _hours(minutes: int) -> str:
    """Stunden wie in der Vorlage: 1,5 und 6 statt 1,50 und 6,00."""
    value = (Decimal(minutes) / 60).quantize(Decimal("0.01")).normalize()
    return formats.number_format(value, use_l10n=True)


def _when(moment: object, pattern: str = "d.m.Y H:i") -> str:
    return formats.date_format(timezone.localtime(moment), pattern) if moment else "–"  # type: ignore[arg-type]


class Form:
    """Zeichnet den Tätigkeitsnachweis einer Rolle auf eine Seite."""

    def __init__(self, pdf: FPDF, claim: Claim) -> None:
        self.pdf = pdf
        self.claim = claim

    def font(self, style: str = "", size: float = 10) -> None:
        self.pdf.set_font("Helvetica", style, size)

    def cell(self, x: float, y: float, w: float, h: float, text: str = "", style: str = "", align: str = "L") -> None:
        pdf = self.pdf
        self.font(style)
        while text and pdf.get_string_width(text) > w - 2:
            text = text[:-2] + "…"
        pdf.set_xy(x, y)
        pdf.cell(w, h, text, border=1, align=align)

    def grey(self, x: float, y: float, w: float, h: float) -> None:
        self.pdf.set_fill_color(GREY)
        self.pdf.rect(x, y, w, h, style="DF")

    def notes(self) -> list[str]:
        claim = self.claim
        notes = []
        if claim.is_corrected:
            notes.append(
                f"Korrigierte Abrechnung: ersetzt die am {_when(claim.corrected_from)} Uhr freigegebene Fassung."
            )
        if claim.is_late:
            notes.append("Nach der Frist eingereicht, als Ausnahme freigegeben.")
        return notes

    def draw(self, sheet: Sheet) -> None:
        pdf, claim = self.pdf, self.claim
        pdf.add_page()
        pdf.set_line_width(0.2)
        pdf.set_draw_color(0)
        self.font("B", 13)
        pdf.set_xy(MARGIN, 22)
        title = "Tätigkeitsnachweis für Trainer & Übungsleiter" + (" – korrigiert" if claim.is_corrected else "")
        pdf.cell(0, 7, title, new_x="LMARGIN", new_y="NEXT")
        pdf.cell(0, 7, "Wedeler TSV", new_x="LMARGIN", new_y="NEXT")
        notes = self.notes()
        if notes:
            self.font("B", 9)
            pdf.set_xy(MARGIN + sum(WIDTHS[:2]), 22)
            pdf.multi_cell(sum(WIDTHS[2:]), 5, "\n".join(notes), border=1, padding=2)

        rows = max(LEFT_ROWS, len(sheet.lines))
        top = 42
        height = min(5.5, (pdf.h - top - 14 - 16) / (rows + 2))
        x = [MARGIN + sum(WIDTHS[:i]) for i in range(len(WIDTHS) + 1)]
        w = WIDTHS

        # Kopf: Kurs, Zeitraum, Monat; darunter Rolle und Spaltenköpfe
        self.cell(x[0], top, w[0], height, "Name des Kurses/der Einheit:", "B")
        self.cell(x[1], top, w[1] + w[2], height, "Zeitraum:", "B")
        self.cell(x[3], top, x[7] - x[3], height, claim.month_label, "B")
        y = top + height
        self.cell(x[0], y, w[0], height, f"{COURSE} ({sheet.role})", "B")
        for i, title in enumerate(("Datum", "Wochentag", "Ort", "Beginn", "Ende", "Stunden"), start=1):
            self.cell(x[i], y, w[i], height, title, "B")

        # Termine rechts
        first = y + height
        for row in range(rows):
            y = first + row * height
            line = sheet.lines[row] if row < len(sheet.lines) else None
            values = self.values(line) if line else ("",) * 6
            for i, value in enumerate(values, start=1):
                self.cell(x[i], y, w[i], height, value, align="C")

        # Stammdaten links, wie in der Vorlage
        self.left(sheet, x[0], first, w[0], height, rows)

        # Rahmen kräftig wie in der Vorlage
        bottom = first + rows * height
        pdf.set_line_width(0.5)
        pdf.rect(x[0], top, x[7] - x[0], bottom - top)
        pdf.rect(x[0], top, w[0], bottom - top)
        pdf.set_line_width(0.2)

        # Summen
        y = bottom + 2
        for label, value in (("Gesamtstunden", _hours(sheet.minutes)), ("Vergütung", _euro(sheet.amount))):
            pdf.set_line_width(0.5)
            self.font("B", 11)
            pdf.set_xy(x[4], y)
            pdf.cell(w[4] + w[5], 7.5, label, border=1, align="C")
            pdf.cell(w[6], 7.5, value, border=1, align="C")
            y += 7.5
        pdf.set_line_width(0.2)

    def values(self, line: ClaimLine) -> tuple[str, ...]:
        occurrence = line.participation.occurrence
        start = timezone.localtime(occurrence.starts_at)
        end = start + timedelta(minutes=line.minutes)
        return (
            f"{line.day:%d.%m.}",
            formats.date_format(line.day, "l"),
            occurrence.place,
            f"{start:%H:%M}",
            f"{end:%H:%M}",
            _hours(line.minutes),
        )

    def left(self, sheet: Sheet, x: float, y: float, w: float, h: float, rows: int) -> None:
        claim, member = self.claim, self.claim.member
        label = 32.0
        submitter = claim.submitted_by.display_name if claim.submitted_by else "–"
        submitted = [f"Elektronisch eingereicht am {_when(claim.submitted_at)} Uhr", f"von {submitter}"]
        approved = [f"Elektronisch freigegeben am {_when(claim.decided_at)} Uhr", f"von {claim.decided_by_name or '–'}"]
        # (Zeilen, Inhalt): None = graue Trennzeile; Tupel = Bezeichnung und Wert; Liste = mehrere Zeilen in einer Zelle
        layout: list[tuple[int, object, str]] = [
            (1, ("Name:", member.display_name), ""),
            (1, ("Geburtsdatum:", f"{member.birth_date:%d.%m.%Y}"), ""),
            (1, None, ""),
            (1, "Abteilung/Einheit:", "I"),
            (1, DEPARTMENT, "B"),
            (1, None, ""),
            (1, "Vergütung", ""),
            (1, f"{sheet.rates}  pro Stunde", "BC"),
            (1, None, ""),
            (1, "Adressänderung und Änderung der", "B"),
            (1, "Bankverbindung bitte schriftlich an", "B"),
            (1, CONTACT, "B"),
            (1, None, ""),
            (1, f"Ort, Datum: {PLACE}, {_when(claim.submitted_at, 'd.m.Y')}", ""),
            (2, submitted, "I"),
            (1, "Unterschrift - Trainer/in", ""),
            (2, approved, "I"),
            (1, "Unterschrift - Abt.-Leitung", ""),
        ]
        pdf = self.pdf
        for span, content, style in layout:
            height = span * h
            if content is None:
                self.grey(x, y, w, height)
            elif isinstance(content, tuple):
                self.cell(x, y, w, height)
                self.font()
                pdf.set_xy(x, y)
                pdf.cell(label, height, content[0])
                pdf.cell(w - label, height, content[1])
            elif isinstance(content, list):
                self.cell(x, y, w, height)
                self.font(style)
                for i, text in enumerate(content):
                    pdf.set_xy(x, y + i * h)
                    pdf.cell(w, h, text)
            else:
                self.cell(x, y, w, height, str(content), style.replace("C", ""), "C" if "C" in style else "L")
            y += height
        # Mehr Termine als Zeilen im Block: links leer weiter
        used = sum(span for span, _, _ in layout)
        for _ in range(rows - used):
            self.cell(x, y, w, h)
            y += h


def render(claim: Claim) -> bytes:
    pdf = FPDF(orientation="landscape", format="A4")
    pdf.core_fonts_encoding = "windows-1252"  # Umlaute, € und Gedankenstrich mit der eingebauten Helvetica
    pdf.set_title(f"Tätigkeitsnachweis {claim.month_label} – {claim.member.display_name}")
    pdf.set_author("Wedeler TSV Judo")
    pdf.set_margins(MARGIN, MARGIN, MARGIN)
    pdf.set_auto_page_break(False)
    form = Form(pdf, claim)
    for sheet in sheets(claim) or [Sheet("Trainer")]:
        form.draw(sheet)
    return bytes(pdf.output())
