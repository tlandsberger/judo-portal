# Abrechnung: PDF per Mail und ZIP je Monat – Umsetzungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Freigegebene Abrechnungen gehen als PDF-Anhang an den Übungsleiter; die Abteilungsleitung lädt je Monat
eine ZIP mit allen PDFs und der CSV.

**Architecture:** Neues Modul `portal/billing/export.py` bündelt Dateinamen, CSV und ZIP (View und ZIP nutzen
dieselbe CSV). `notifications.services.send_mail` bekommt optionale Anhänge; `billing.notices.decided` schickt bei
Freigabe die Mail mit PDF direkt und die Benachrichtigung nur noch an Benutzer mit Push-Benachrichtigungen.

**Tech Stack:** Django, fpdf2 (vorhanden), `zipfile`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-abrechnung-pdf-mail-zip-design.md`

## Global Constraints

- Texte deutsch, Du-Form; Betreff „Freigegeben: Abrechnung <Monat Jahr>“.
- Abwärtskompatibel: CSV-Spalten, URL `claim_csv` und PDF-Dateinamen bleiben gleich.
- Keine Migration, keine neue Umgebungsvariable.
- Versand nach dem Commit; ein Fehler beim Versand macht die Freigabe nicht rückgängig.

## Review Focus

- Mail-Versand scheitert (SMTP weg): Freigabe bleibt, Fehler wird geloggt, die Seite antwortet normal.
- Übungsleiter ohne eigenen Benutzer: keine Mail, kein Fehler.
- Benutzer mit Push-Benachrichtigungen: genau eine Mail (mit PDF) plus Push-Benachrichtigung.
- Monat ohne freigegebene Abrechnung: ZIP-URL liefert 404, kein leeres Archiv.
- Zwei Übungsleiter mit gleichem Nachnamen: Dateinamen in der ZIP kollidieren nicht.

---

### Task 1: Export-Modul und ZIP-Download

**Files:**
- Create: `portal/billing/export.py`
- Modify: `portal/billing/views.py` (`claim_pdf`, `claim_csv`, neu `claim_zip`), `portal/billing/urls.py`,
  `portal/billing/templates/billing/claim_list.html`
- Test: `portal/billing/tests/test_views.py`

**Interfaces:**
- Produces: `pdf_name(claim: Claim) -> str` (wie bisher `abrechnung-YYYY-MM-<nachname>.pdf`),
  `month_csv(month: date) -> str` (mit BOM, `;`, CRLF), `month_zip(month: date) -> bytes`
  (`abrechnung-YYYY-MM.csv` + PDFs; doppelte Namen bekommen `-2`, `-3` …).
- URL `abrechnung/export/<year>/<month>/zip/` Name `claim_zip`, nur `can_decide`, 404 ohne Freigaben.

- [ ] Tests: `test_zip_contains_pdfs_and_csv` (Namen, CSV gleich `month_csv`), `test_zip_only_for_deciders`
  (Übungsleiter 403), `test_zip_404_without_approved`, `test_zip_unique_names`.
- [ ] Umsetzen, Knopf „ZIP“ neben CSV (`bi-file-earmark-zip`), Text der Karte anpassen.
- [ ] Tests grün.

### Task 2: Mail mit PDF bei Freigabe

**Files:**
- Modify: `portal/notifications/services.py` (`send_mail(..., attachments=())`), `portal/billing/notices.py`
- Test: `portal/billing/tests/test_billing.py`

**Interfaces:**
- Consumes: `export.pdf_name`, `pdf.render`.
- `send_mail(user, title, body, url, attachments: Iterable[tuple[str, bytes, str]] = ())`.

- [ ] Tests: `test_approval_mails_pdf` (eine Mail, Anhang `application/pdf` mit `pdf_name`, Betreff),
  `test_approval_mail_failure_keeps_approval`, `test_approval_with_push_sends_push_and_one_mail`,
  bestehender `test_notices_on_submit_and_decide` angepasst.
- [ ] Umsetzen; Fehler beim Versand mit `logger.exception` abfangen.
- [ ] Tests grün.

### Task 3: Doku

- [ ] Hilfe-Kapitel Abrechnung (Mail mit PDF, ZIP), ADR 0038, ADR-README.
- [ ] ruff, mypy, pytest; E2E (Seite „Abrechnungen“ geändert).
