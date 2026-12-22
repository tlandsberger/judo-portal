# Erklärungen und Nachweise (Stufe 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Übungsleiter geben Erklärungen ab und reichen Nachweise ein; die Abteilungsleitung pflegt Vorlagen, prüft
(optional im Vier-Augen-Prinzip) und sieht den Stand aller. Einwilligungen folgen in Stufe 2 (eigener Plan).

**Architecture:** Neue App `portal/compliance` (Oberfläche „Erklärungen und Nachweise“). Vorlagen mit Textversionen
für alle Arten; Abgaben als `Statement` (Erklärung, später Einwilligung) und `Proof` (Nachweis mit `ProofReview`).
Alles hängt am Mitglied, der abgebende Benutzer wird vermerkt. `events` und `billing` kennen `compliance` nicht: sie
bieten Hooks an, in die sich `compliance` in `ready()` einträgt.

**Tech Stack:** Django, SQLite, Tailwind/DaisyUI, htmx, openpyxl, pytest, Playwright + axe.

**Spec:** `docs/superpowers/specs/2026-12-20-erklaerungen-nachweise-design.md`

## Global Constraints

- Regeln aus `CLAUDE.md` gelten vollständig (Begriffe, Du-Form, CSP ohne Inline-Skripte/-Styles, DaisyUI-Farbrollen,
  keine gelben Hinweise, `layouts/page.html`, `role_required`, Audit, `PortalAdmin`, Hilfe-Kapitel, axe).
- Oberfläche: „Erklärungen und Nachweise“, „Erklärung“, „Nachweis“, „Vorlage“, „Führungszeugnis“, „Übungsleiter“.
- Merkmale (Code-Konstanten, `Template.marker`): `police_certificate`, `trainer_allowance`, `photo_consent`
  (letzteres nur als Wert vorhanden, Verhalten in Stufe 2). Je Merkmal höchstens eine aktive Vorlage.
- Führungszeugnis (`police_certificate`): Art Nachweis, Anhang immer `forbidden` (nicht umstellbar, auch nicht über
  Admin oder Upload-View), höchstens ein Vermerk je Mitglied, Löschung 3 Monate nach Tätigkeitsende.
- Übungsleiter = Mitglied, dessen aktiver eigener Benutzer die Rolle `Role.TRAINER` hat, ODER mit Team-Teilnahme
  (`ParticipantRole.is_team`) an einem Termin in den letzten 12 Monaten, ODER mit `ScheduleTeam`-Eintrag; ausgetretene
  Mitglieder (`left_on <= heute`) nie.
- Anhänge: PDF/JPG/PNG, höchstens 10 MB, Ablage `MEDIA_ROOT/nachweise/<member_id>/<token>.<ext>`, keine öffentliche URL.
- Erinnerungsvorlauf Standard 8 Wochen; Freibetrag `PORTAL_TRAINER_ALLOWANCE_LIMIT`, Standard `3300`.
- Bestätigung einer Abgabe direkt per Mail (Belegcharakter); Erinnerungen über `notifications.notify`.
- ADR-Nummer **0037** (0036 ist im offenen Turnier-PR vergeben). Audit-Bereich `Area.COMPLIANCE = "compliance",
  "Erklärungen und Nachweise"`.
- Abwärtskompatibel; Migrationen nur additiv.

## Review Focus

1. Zwei Prüfer klicken gleichzeitig „bestätigen“ beim Vier-Augen-Nachweis → genau zwei verschiedene Prüfer, kein
   doppelter Prüfschritt derselben Person (Test in Task 4).
2. Prüfer ist zugleich der Betroffene (eigenes Mitglied) oder hat eingereicht → darf nicht prüfen, auch nicht per
   direktem POST (Test in Task 4 und Task 7).
3. Textversion wird geändert, während jemand die Seite offen hat → die Abgabe speichert die Version, die angezeigt
   wurde (Versions-ID im Formular), nicht die neueste (Test in Task 3).
4. Anhang-URL eines fremden Nachweises wird direkt aufgerufen → 403 für Nicht-Prüfer/Nicht-Einreicher; nach Löschung
   404 (Test in Task 7).
5. Vorlage ohne aktive Textversion oder ausgemustert → erscheint nirgends als „fehlt“, löst keine Erinnerung aus
   (Test in Task 3 und Task 9).

---

## File Structure

- `portal/compliance/models.py` – `Kind`, `Marker`, `Attachment` (Choices), `Template`, `TemplateVersion`,
  `Statement`, `Proof`, `ProofStatus`, `ProofReview`, `TrainerActivity`.
- `portal/compliance/trainers.py` – wer ist Übungsleiter, Tätigkeitsende.
- `portal/compliance/services.py` – Status je Mitglied, Erklärung abgeben, Nachweis einreichen/prüfen/erfassen,
  Vorlagen pflegen, Rechte.
- `portal/compliance/files.py` – Anhang prüfen, speichern, ausliefern, löschen.
- `portal/compliance/notices.py` – Bestätigungsmail, Erinnerungen, Sammelnachricht.
- `portal/compliance/retention.py` – Löschjobs.
- `portal/compliance/hooks.py` – Einträge in die Hooks von `events` und `billing`.
- `portal/compliance/export.py` – Excel-Übersicht.
- `portal/compliance/views.py`, `forms.py`, `urls.py`, `admin.py`, `apps.py`, `context_processors.py`,
  `templates/compliance/…`, `templatetags/compliance.py`, `tests/…`.
- Geändert: `portal/settings.py`, `portal/urls.py`, `portal/core/models.py` (Area), `portal/core/navigation.py`,
  `portal/templates/core/home.html`, `portal/events/services.py` + `views.py` (Hook), `portal/billing/services.py` +
  `views.py` (Hook, Jahressumme), `portal/privacy/services.py`, Hilfe, ADR, `docs/betrieb.md`, `docs/ARCHITECTURE.md`,
  `e2e/pages.spec.ts`.

---

### Task 1: App, Modelle, Admin, Vorlagen-Seeds

**Files:**
- Create: `portal/compliance/{__init__,apps,models,admin}.py`, `portal/compliance/migrations/0001_initial.py`,
  `0002_seed_templates.py`, `portal/compliance/tests/{__init__,conftest,test_models}.py`
- Modify: `portal/settings.py` (INSTALLED_APPS, `TRAINER_ALLOWANCE_LIMIT = Decimal(env("PORTAL_TRAINER_ALLOWANCE_LIMIT", "3300"))`),
  `portal/core/models.py` (`Area.COMPLIANCE`) + Migration in `core`

**Interfaces – Produces:**
- `Kind(TextChoices)`: `DECLARATION="declaration","Erklärung"`, `CONSENT="consent","Einwilligung"`, `PROOF="proof","Nachweis"`
- `Marker(TextChoices)`: `POLICE_CERTIFICATE`, `TRAINER_ALLOWANCE`, `PHOTO_CONSENT` (Labels aus der Spec); Feld blank erlaubt.
- `Cycle(TextChoices)`: `ONCE="once","einmalig"`, `YEARLY="yearly","jährlich"`
- `Attachment(TextChoices)`: `FORBIDDEN`, `ALLOWED`, `REQUIRED`
- `Template`: `kind`, `name` (unique), `description`, `marker`, `is_active` (Default False), `cycle` (nur Erklärung),
  `valid_years: PositiveSmallIntegerField|None` und `valid_until_entered: bool` (Nachweis; beides leer = unbefristet),
  `remind_weeks` (Default 8), `attachment` (Default FORBIDDEN), `delete_attachment_after_confirm` (Default True),
  `reviewer_role` (Choices `Role.DEPARTMENT_HEAD`/`Role.ADMIN`, Default DEPARTMENT_HEAD), `four_eyes` (Default False),
  `position`, `created_at`. `clean()`: Marker passt zur Art; `police_certificate` ⇒ `attachment=FORBIDDEN`; eine
  aktive Vorlage je Merkmal. `save()` erzwingt `attachment=FORBIDDEN` bei `police_certificate`.
  Property `current_version -> TemplateVersion|None` (höchste `number` mit `valid_from <= now`).
- `TemplateVersion`: `template` FK, `number` (unique je Vorlage, fortlaufend), `text`, `valid_from`, `requires_renewal: bool`, `created_by_name`.
- `Statement`: `template` FK PROTECT, `version` FK PROTECT, `member` FK CASCADE, `year: int|None`, `given_by` FK User SET_NULL,
  `given_by_name`, `on_paper_date: date|None`, `given_at`. Unique (`template`,`member`,`year`,`version`).
- `ProofStatus(TextChoices)`: `ANNOUNCED`, `SUBMITTED`, `FIRST_REVIEW`, `CONFIRMED`, `REJECTED` (Labels: angekündigt,
  eingereicht, erste Prüfung erfolgt, bestätigt, abgelehnt).
- `Proof`: `template` FK PROTECT, `member` FK CASCADE, `submitted_by` FK SET_NULL, `submitted_by_name`, `submitted_at`,
  `issued_on: date|None`, `valid_until: date|None`, `file: FileField(blank, upload_to=files.proof_path)`, `filename`,
  `note`, `status`. Property `is_expired` (CONFIRMED und `valid_until < heute`).
- `ProofReview`: `proof` FK CASCADE, `reviewer` FK SET_NULL, `reviewer_name`, `at`, `approved: bool`, `reason`.
  Unique (`proof`, `reviewer`).
- `TrainerActivity`: `member` OneToOne CASCADE, `ended_on: date|None`.
- Admin: alle sechs Modelle über `PortalAdmin`; `Proof.file` read-only in der Admin, kein Upload dort.

- [ ] **Step 1: Failing tests** in `test_models.py`:
  `test_police_certificate_forces_forbidden_attachment` (Template mit Marker und `attachment=ALLOWED` speichern →
  `attachment == "forbidden"`), `test_marker_must_match_kind` (`trainer_allowance` an Nachweis → `ValidationError`),
  `test_one_active_template_per_marker` (zweite aktive → `ValidationError`, inaktive erlaubt),
  `test_current_version_ignores_future` (Version 2 mit `valid_from` morgen → `current_version.number == 1`),
  `test_seed_templates_inactive` (nach Migration 5 Vorlagen, alle `is_active=False`, Namen: „Erklärung zur
  Übungsleiterpauschale“, „Ehrenkodex / Selbstverpflichtung“, „Erweitertes Führungszeugnis“, „Erste-Hilfe-Kurs“,
  „Trainerlizenz“; je eine Version 1 mit Text, der „Platzhalter“ enthält).
- [ ] **Step 2:** `uv run pytest portal/compliance -q` → FAIL (App fehlt).
- [ ] **Step 3:** App, Modelle, Admin, `makemigrations`, Seed-Datenmigration (Pauschale: jährlich, Marker
  `trainer_allowance`; Ehrenkodex: einmalig; Führungszeugnis: `valid_years=5`, Marker `police_certificate`;
  Erste Hilfe: `valid_years=2`, Anhang erlaubt; Trainerlizenz: `valid_until_entered=True`, Anhang erlaubt).
- [ ] **Step 4:** Tests grün; `uv run python manage.py makemigrations --check` ohne Änderungen; Admin-Vollständigkeitstest
  in `portal/core/tests/test_admin.py` grün.
- [ ] **Step 5:** Commit `feat(compliance): Modelle und Vorlagen für Erklärungen und Nachweise`.

### Task 2: Wer ist Übungsleiter, Tätigkeitsende

**Files:** Create `portal/compliance/trainers.py`, `tests/test_trainers.py`

**Interfaces:**
- Consumes: `events.services.member_user`, `Participation`, `ParticipantRole.is_team`, `ScheduleTeam`.
- Produces: `is_trainer(member: Member, today: date | None = None) -> bool`, `trainer_members(today=None) -> list[Member]`
  (sortiert Vorname, Nachname), `update_activity(today=None) -> None` (setzt/entfernt `TrainerActivity.ended_on`:
  gesetzt auf `today`, wenn ein Mitglied mit Statement/Proof kein Übungsleiter mehr ist und noch kein Datum hat;
  zurück auf `None`, wenn es wieder Übungsleiter ist).

- [ ] **Step 1: Failing tests:** `test_trainer_by_role`, `test_trainer_by_team_participation_within_12_months`,
  `test_not_trainer_after_13_months`, `test_trainer_by_schedule_team`, `test_left_member_never_trainer`,
  `test_update_activity_sets_and_clears_end` (Rolle entziehen → `ended_on == today`; Rolle zurück → `None`).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implementieren (Abfragen gebündelt, kein N+1 in `trainer_members`).
- [ ] **Step 4:** Run → PASS. **Step 5:** Commit `feat(compliance): Übungsleiter und Tätigkeitsende bestimmen`.

### Task 3: Status je Mitglied und Erklärung abgeben

**Files:** Create `portal/compliance/services.py` (Teil 1), `portal/compliance/notices.py` (Teil 1),
`templates/compliance/email/statement_confirmation.{txt,html}`, `tests/test_statements.py`

**Interfaces – Produces:**
- `@dataclass Requirement`: `template: Template`, `state: Literal["missing","ok","expiring","expired","pending","rejected","announced"]`,
  `statement: Statement|None`, `proof: Proof|None`, `due: date|None` (Ablauf bzw. Jahresende), `year: int|None`.
- `requirements(member: Member, today: date | None = None) -> list[Requirement]` – nur aktive Vorlagen mit aktueller
  Version, nur wenn `is_trainer(member)`; Erklärungen: einmalig ⇒ ok, wenn Statement zur aktuellen Version oder zu
  einer früheren ohne spätere `requires_renewal`-Version; jährlich ⇒ für das laufende Jahr, ab 1.12. zusätzlich das
  Folgejahr als eigene Zeile (state `missing` für das Folgejahr zählt erst ab 1.1. als offen, vorher `expiring`).
  Nachweise: neuester Proof; `expiring`, wenn `valid_until - remind_weeks` erreicht.
- `open_count(member) -> int` (missing/expired/rejected/expiring).
- `declare(member: Member, version: TemplateVersion, by: User, year: int | None) -> Statement` – prüft: Vorlage aktiv,
  Art Erklärung, `by` ist eigener Benutzer des Mitglieds, `year` gesetzt genau bei jährlich und ∈ {laufendes,
  Folgejahr ab 1.12.}; idempotent (vorhandenes zurückgeben); Audit `statement_given`; `notices.statement_confirmed(statement)`
  schickt Mail direkt (`send_mail`, nicht `notify`) mit Vorlagenname, Versionsnummer, vollem Text, Zeitpunkt.
- `ComplianceError(Exception)` für alle fachlichen Ablehnungen.

- [ ] **Step 1: Failing tests:** `test_requirements_only_for_trainers`, `test_inactive_or_versionless_template_not_required`,
  `test_declare_stores_shown_version` (Version 2 nach Anzeige von Version 1 angelegt → Statement.version == v1),
  `test_once_declaration_survives_minor_version`, `test_once_declaration_renewed_on_requires_renewal`,
  `test_yearly_next_year_offered_from_december` (am 1.12.2027 zwei Zeilen 2027/2028), `test_declare_rejects_foreign_member`,
  `test_declare_sends_confirmation_mail` (`mail.outbox[0]` enthält den Text und „Version 1“), `test_declare_is_audited`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(compliance): Erklärungen abgeben mit Bestätigungsmail`.

### Task 4: Nachweise einreichen, prüfen, direkt erfassen

**Files:** Modify `services.py`, `notices.py`; Create `portal/compliance/files.py`, `tests/test_proofs.py`, `tests/test_files.py`

**Interfaces – Produces:**
- `files.proof_path(instance: Proof, filename: str) -> str`, `files.check(upload: UploadedFile) -> None`
  (Endung und Größe, `ComplianceError`), `files.response(proof: Proof) -> FileResponse`, `files.remove(proof: Proof) -> None`
  (Datei löschen, `file`/`filename` leeren); `post_delete`-Signal entfernt Dateien.
- `can_review(user, proof: Proof) -> bool` – Rolle `template.reviewer_role` (Admin darf immer), nicht `submitted_by`,
  nicht eigener Benutzer des Mitglieds, noch kein eigener Prüfschritt am Proof.
- `can_see_file(user, proof) -> bool` – `can_review`-Rolle oder `submitted_by`.
- `announce(member, template, by) -> Proof` (nur `police_certificate`, Status ANNOUNCED).
- `submit_proof(member, template, by, *, issued_on, valid_until=None, upload=None, note="") -> Proof` –
  `valid_until` berechnet aus `valid_years` bzw. Pflicht bei `valid_until_entered`; Anhang nach `template.attachment`
  (bei `police_certificate` jeder Upload → `ComplianceError`); Status SUBMITTED; Audit; `notices.proof_submitted` an Prüfer.
- `review(proof, by, *, approved: bool, reason="", issued_on=None) -> Proof` – `select_for_update`; ohne Recht
  `ComplianceError`; Ablehnung braucht `reason`; bei Ablehnung REJECTED + Notify an eigenen Benutzer; bei Zustimmung:
  `four_eyes` und noch kein zustimmender Schritt ⇒ FIRST_REVIEW, sonst CONFIRMED; bei CONFIRMED: Anhang löschen, wenn
  `delete_attachment_after_confirm`; bei `police_certificate` `issued_on` Pflicht (Prüfer erfasst es beim Einsehen)
  und ältere Proofs dieser Vorlage für das Mitglied löschen. Audit je Schritt.
- `record_police_certificate(member, by, issued_on) -> Proof` – direkt CONFIRMED mit einem Prüfschritt von `by`
  (Recht wie `can_review`, nicht für sich selbst); löscht ältere.
- `four_eyes_possible(template) -> bool` – mindestens zwei aktive Benutzer mit der Prüferrolle.

- [ ] **Step 1: Failing tests:** `test_submit_computes_valid_until`, `test_police_certificate_rejects_upload`,
  `test_required_attachment_missing_raises`, `test_submitter_cannot_review`, `test_own_member_cannot_review`,
  `test_four_eyes_needs_two_different_reviewers` (gleicher Prüfer zweimal → `ComplianceError`; zweiter Prüfer → CONFIRMED),
  `test_reject_requires_reason_and_notifies`, `test_confirm_deletes_attachment_when_configured`,
  `test_confirmed_police_certificate_replaces_older`, `test_record_police_certificate_directly`,
  `test_file_check_rejects_exe_and_oversize`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(compliance): Nachweise mit Prüfung und Vier-Augen-Prinzip`.

### Task 5: Vorlagen pflegen

**Files:** Modify `services.py`; Create `forms.py` (Teil 1), `tests/test_templates_admin.py`

**Interfaces – Produces:**
- `can_manage(user) -> bool` – `Role.DEPARTMENT_HEAD` oder `Role.ADMIN`.
- `save_template(template: Template, by: User, before: dict | None) -> Template` – `full_clean`, Audit mit `snapshot`/`diff`.
- `add_version(template, text: str, requires_renewal: bool, by: User, valid_from: datetime | None = None) -> TemplateVersion`
  – `number = max+1`; Audit.
- `TemplateForm` (ModelForm; Felder je Art per `kind` ein-/ausgeblendet; `attachment` bei `police_certificate`
  disabled), `VersionForm(text, requires_renewal)`. Beim Einschalten von `four_eyes` ohne `four_eyes_possible` ein
  Hinweis (Formular-Warnung, kein Fehler).

- [ ] **Step 1: Failing tests:** `test_add_version_increments_number`, `test_save_template_audited_with_diff`,
  `test_template_form_cannot_enable_attachment_for_police_certificate`, `test_four_eyes_warning_with_single_reviewer`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS.
- [ ] **Step 5:** Commit `feat(compliance): Vorlagen und Textversionen pflegen`.

### Task 6: Seiten für Übungsleiter, Startseite, Navigation

**Files:** Create `views.py` (Teil 1), `urls.py`, `context_processors.py`, `templatetags/compliance.py`,
`templates/compliance/{mine,declare,proof_submit,_requirements}.html`, `tests/test_views_mine.py`;
Modify `portal/urls.py` (`path("erklaerungen/", include(...))`), `portal/settings.py` (Context-Processor),
`portal/core/navigation.py`, `portal/templates/core/home.html`

**Interfaces – Produces:**
- URLs: `compliance_mine` `erklaerungen/`, `compliance_declare` `erklaerungen/erklaeren/<template_pk>/[<year>/]`,
  `compliance_proof_submit` `erklaerungen/nachweis/<template_pk>/`, `compliance_file` `erklaerungen/datei/<proof_pk>/`.
- Context: `can_compliance_self` (eigenes Mitglied ist Übungsleiter), `can_manage_compliance`.
- Templatetag `{% open_requirements user as open_compliance %}` → `list[Requirement]` (nur offene).
- Navigation: Punkt „Erklärungen und Nachweise“, Icon `bi-patch-check`, sichtbar bei `can_compliance_self`;
  für die Abteilungsleitung zeigt derselbe Punkt auf die Übersicht (Task 7).
- Startseite: Karte „Offene Erklärungen und Nachweise“ (wie die Karte „Stunden bestätigen“), höchstens 5 Zeilen,
  Link „Alle anzeigen“.
- Erklärungsseite zeigt bei `trainer_allowance` „Bisher abgerechnet X € von 3.300 €“ aus `billing.services.year_total` (Task 8).
- `proof_submit` bei `police_certificate`: nur Button „Liegt vor, bitte einsehen“ (`services.announce`), kein Datei-Feld.
- Formular `declare`: Text der Version, Häkchen „Ich gebe diese Erklärung ab.“ (Pflicht), hidden `version` (ID).

- [ ] **Step 1: Failing tests:** `test_mine_lists_requirements`, `test_mine_forbidden_for_non_trainer` (403),
  `test_declare_post_uses_posted_version`, `test_proof_submit_with_upload`, `test_file_forbidden_for_other_trainer`,
  `test_file_404_after_delete`, `test_home_shows_open_card`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS; `npm run css`.
- [ ] **Step 5:** Commit `feat(compliance): Seiten für Übungsleiter und Karte auf der Startseite`.

### Task 7: Übersicht, Prüfliste, Vorlagen-Seiten, Export für die Abteilungsleitung

**Files:** Modify `views.py`, `urls.py`, `forms.py`; Create `export.py`,
`templates/compliance/{overview,review_list,review,templates,template_form,version_form,record_certificate}.html`,
`tests/test_views_manage.py`, `tests/test_export.py`

**Interfaces – Produces:**
- URLs: `compliance_overview` `erklaerungen/uebersicht/` (Filter `?offen=1`), `compliance_export` `…/uebersicht.xlsx`,
  `compliance_reviews` `erklaerungen/pruefen/`, `compliance_review` `erklaerungen/pruefen/<proof_pk>/`,
  `compliance_templates` `erklaerungen/vorlagen/`, `compliance_template_add`/`_edit`/`_version`,
  `compliance_record_certificate` `erklaerungen/fuehrungszeugnis/<member_pk>/`.
- `overview_rows(today=None) -> list[tuple[Member, User|None, list[Requirement]]]` in `services.py` – alle
  `trainer_members()`, Spalten = aktive Vorlagen; `User|None` für „kein Benutzer verknüpft“.
- `export.overview_xlsx(rows) -> bytes` – eine Zeile je Mitglied, eine Spalte je Vorlage mit Statuswort und Datum.
- Alle Views `role_required(Role.DEPARTMENT_HEAD, Role.ADMIN)`; Prüfen zusätzlich `can_review`.

- [ ] **Step 1: Failing tests:** `test_overview_marks_member_without_user`, `test_overview_forbidden_for_trainer`,
  `test_review_post_by_submitter_forbidden`, `test_review_reject_without_reason_shows_error`,
  `test_record_certificate_for_member_without_user`, `test_export_has_header_and_rows`, `test_template_add_and_version`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS.
- [ ] **Step 5:** Commit `feat(compliance): Übersicht, Prüfung und Vorlagen für die Abteilungsleitung`.

### Task 8: Hinweise bei Einteilung und Abrechnung

**Files:** Modify `portal/events/services.py`, `portal/events/views.py`, `portal/billing/services.py`,
`portal/billing/views.py`; Create `portal/compliance/hooks.py`, `tests/test_hooks.py`; Tests in
`portal/events/tests/` und `portal/billing/tests/` für die Hooks ohne `compliance`.

**Interfaces – Produces:**
- `events.services.register_team_notice(check: Callable[[Member], str | None]) -> None` und
  `events.services.team_notices(member: Member) -> list[str]`; `occurrence_team`- und `schedule_team`-View hängen
  jede Meldung nach Erfolg als `messages.warning` an.
- `billing.services.register_submit_notice(check: Callable[[Member, date], str | None]) -> None`,
  `billing.services.submit_notices(member, month) -> list[str]`; `billing_submit`-View zeigt sie als `messages.warning`.
- `billing.services.year_total(member: Member, year: int) -> Decimal` – Summe `total_amount` der Claims mit Status
  eingereicht oder freigegeben und `month.year == year`, alle Rollen.
- `compliance.hooks.missing_police_certificate(member) -> str | None` – Text „Für {Vorname} liegt kein gültiges
  Führungszeugnis vor.“, wenn aktive `police_certificate`-Vorlage existiert und kein CONFIRMED, nicht abgelaufener Proof.
- `compliance.hooks.missing_allowance(member, month) -> str | None` – „Deine Erklärung zur Übungsleiterpauschale für
  {Jahr} fehlt noch.“; registriert in `ComplianceConfig.ready()`.

- [ ] **Step 1: Failing tests:** `test_team_notice_hook_called` (events, mit Dummy-Check), `test_submit_notice_hook_called`
  (billing), `test_year_total_counts_submitted_and_approved_only`, `test_missing_police_certificate_message`,
  `test_no_message_without_active_template`, `test_set_team_view_shows_warning`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS.
- [ ] **Step 5:** Commit `feat(compliance): Hinweise bei Einteilung und Abrechnung`.

### Task 9: Erinnerungen

**Files:** Modify `notices.py`, `apps.py`; Create `tests/test_notices.py`

**Interfaces – Produces:**
- `remind(today: date | None = None) -> int` (täglich über `register_daily`): je Übungsleiter mit Benutzer und je
  Requirement `missing`/`rejected`/`expired` eine Benachrichtigung je Monat (Schlüssel
  `compliance:{template_pk}:{member_pk}:{year or ''}:{YYYY-MM}`), je `expiring` einmalig (Schlüssel mit `due`).
- `digest(today=None) -> int` – montags an `_heads()` (gleiche Logik wie `billing.notices._heads`): Anzahl offener
  Prüfungen und abgelaufener/fehlender Nachweise; nichts, wenn beides 0. Schlüssel `compliance-digest:{user}:{iso-woche}`.

- [ ] **Step 1: Failing tests:** `test_remind_once_per_month`, `test_remind_expiring_once`,
  `test_no_reminder_for_inactive_template`, `test_digest_only_on_monday_and_when_open`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS.
- [ ] **Step 5:** Commit `feat(compliance): Erinnerungen und wöchentliche Übersicht`.

### Task 10: Aufbewahrung, Auskunft, Löschen

**Files:** Create `portal/compliance/retention.py`, `tests/test_retention.py`; Modify `portal/privacy/services.py`,
`portal/privacy/tests/…`, `apps.py`

**Interfaces – Produces:**
- `run(today=None) -> None` (täglich): `trainers.update_activity`; Führungszeugnis-Proofs löschen, wenn
  `TrainerActivity.ended_on + 3 Monate <= today`; Pauschale-Statements löschen, wenn `year + 10 < today.year`;
  andere Statements löschen, wenn das Mitglied seit 3 Jahren kein Übungsleiter mehr ist (`ended_on`); Proofs außer
  Führungszeugnis löschen, wenn abgelaufen/abgelehnt und `valid_until` bzw. letzter Prüfschritt älter als 3 Jahre
  und es einen neueren Proof gibt oder `ended_on` älter als 3 Jahre ist. Jede Löschung im Audit (ohne Inhalte).
- `privacy.export_member` bekommt „Erklärungen“ und „Nachweise“ (mit Prüfschritten, Dateiname, ohne Datei-Inhalt),
  `export_user` „Abgegebene Erklärungen“ (`given_by`). `delete_member`: Statements/Proofs gehen per CASCADE mit,
  Dateien über das Signal; `preview_deletion` zählt sie.

- [ ] **Step 1: Failing tests:** `test_police_certificate_deleted_three_months_after_end`,
  `test_police_certificate_kept_when_trainer_again`, `test_allowance_statement_kept_ten_years`,
  `test_export_member_contains_statements_and_proofs`, `test_delete_member_removes_files`.
- [ ] **Step 2–4:** FAIL → implementieren → PASS.
- [ ] **Step 5:** Commit `feat(compliance): Aufbewahrungsfristen, Auskunft und Löschen`.

### Task 11: Hilfe, ADR, Doku, E2E

**Files:** Create `portal/help/templates/help/chapters/erklaerungen.html` (+ Eintrag im Kapitelverzeichnis),
`docs/adr/0037-erklaerungen-und-nachweise.md`; Modify `docs/betrieb.md` (`PORTAL_TRAINER_ALLOWANCE_LIMIT`),
`docs/ARCHITECTURE.md`, `e2e/pages.spec.ts` (Seiten „Erklärungen und Nachweise“, Übersicht, Prüfliste, Vorlagen mit
axe), E2E-Fixture-Daten, Hilfe-Screenshots.

- [ ] **Step 1:** `docs-writer`: Kapitel (Übungsleiter: abgeben/einreichen; Abteilungsleitung: Vorlagen, Prüfen,
  Führungszeugnis-Einsicht, Übersicht, Fristen), ADR 0037 (Ansatz B, Merkmale im Code, Mitglied als Anker, Hooks,
  Aufbewahrung, rechtliche Einordnung als Einschätzung), Betrieb, Architektur.
- [ ] **Step 2:** `e2e-runner`: `pages.spec.ts` erweitern, E2E laufen lassen, Hilfe-Screenshots erzeugen.
- [ ] **Step 3:** `checks`: ruff, mypy, Migrationen, pytest komplett grün.
- [ ] **Step 4:** `reviewer` über den ganzen Diff; Funde bewerten und beheben.
- [ ] **Step 5:** Commit `docs(compliance): Hilfe, ADR 0037 und Betrieb`; PR erstellen.
