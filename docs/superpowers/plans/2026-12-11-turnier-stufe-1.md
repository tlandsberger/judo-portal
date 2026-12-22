# Turnier, Ausbaustufe 1: Turnierplanung im Portal – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein Turnier zu einem Termin im Portal vorbereiten und von Hand durchführen: Wettkämpfer übernehmen und
nachmelden, Geräte koppeln, wiegen, Gruppen bilden (offizielle Klassen und Vorschlag), auslosen, Kampfplan auf Matten,
Ergebnisse eintragen, Platzierungen und Ergebnisliste.

**Architecture:** Neue App `portal/tournament` mit Schnappschüssen statt Fremdschlüsseln auf Mitglieder/Gäste. Nur
`portal/tournament/source.py` kennt `portal.events`/`portal.members` (spätere Abspaltung, Hallenmodus in Stufe 3).
Fachlogik in reinen Modulen (`grouping.py`, `systems.py`, `draw.py`, `schedule.py`, `results.py`), Views schlank,
Seiten auf `layouts/page.html`, Ziehen der Gruppen mit SortableJS.

**Tech Stack:** Django, SQLite, Tailwind/DaisyUI, htmx (vorhanden), SortableJS (vorhanden), segno (QR, vorhanden),
openpyxl (vorhanden), pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-11-turniermanagement-design.md` (Abschnitte 5, 6, 9 Stufe 1)

## Global Constraints

- Regeln aus `CLAUDE.md`: Deutsch in Du-Form, Code englisch; DaisyUI-Farbrollen, keine Inline-Skripte/-Styles (CSP);
  Seiten erweitern `layouts/page.html`; WCAG AA, neue Seiten in `e2e/pages.spec.ts` mit axe.
- **Keine harten Grenzen:** jeder Zielwert ist eine Einstellung für den Vorschlag; Einteilungen von Hand sind immer
  erlaubt, Überschreitungen werden nur markiert.
- Begriffe in der Oberfläche: „Turnier“, „Wettkämpfer“, „Gruppe“, „Freundschaftskampf“, „Kampfplan“, „Matte“,
  „Turnierleitung“, „Gerät koppeln“, „Einmalcode“, „Nachmeldung“. Judo-Begriffe wie Ippon, Waza-ari, Shido,
  Hansoku-make, Fusen-gachi, Kiken.
- Turnierleitung online = `MANAGE_EVENTS` (`portal/events/services.py:47`).
- Jedes neue Modell in `portal/tournament/admin.py` über `PortalAdmin`; Tokens/Codes als `secret_fields` (ADR 0035).
- Ergebnisse werden unbefristet vollständig gespeichert; **keine** Datenschutz-Regeln (Export/Löschen) in dieser
  Stufe (Maintainer). Löschen eines Mitglieds/Gasts lässt Turnierdaten unberührt.
- Einstellungen und Voreinstellungen (Spec 5.4/5.5): Zielgröße 4, Gewichtsabstand 15 % vom Leichtesten, Altersabstand
  2 Jahrgänge, Kyu wenig gewichtet, Geschlecht getrennt (stark gewichtet), Pool bis 5, vorgepooltes K.-o. bis 8,
  Doppel-K.-o. ab 9, Auslosung „zufällig“ oder „Vereine trennen“, Einmalcode 10 Minuten gültig.
- Commits: Conventional Commits mit Trailer aus der Sitzung; abwärtskompatibel (nur neue Tabellen/Seiten).

## Review Focus

1. Wettkämpfer ohne jedes Gewicht (nicht gewogen, nichts gemeldet): kommt trotzdem in einen Vorschlag (nach Alter),
   Gruppe zeigt „Gewicht fehlt“ – Test in Task 4.
2. Geschlecht „divers“ oder leer: gilt als „offen“, darf ohne Aufschlag in Jungen- wie Mädchengruppen – Test in Task 4.
3. Neuer Vorschlag nach dem Auslosen oder nach ersten Ergebnissen: Gruppen mit ausgelosten Kämpfen sind automatisch
   festgehalten und bleiben unverändert – Test in Task 5.
4. Wettkämpfer fällt nach dem Auslosen aus („nicht erschienen“/verletzt): offene Kämpfe werden Fusen-gachi bzw. Kiken
   für den Gegner, K.-o. rückt weiter – Test in Task 8.
5. Gewicht ändert sich nach der Einteilung (Wiegen nach Vorschlag): Gruppe zeigt „Gewicht nach Einteilung geändert“,
   Einteilung bleibt – Test in Task 5.

---

## Meilenstein A (PR 1): Turnier, Wettkämpfer, Geräte, Wiegen

### Task 1: App, Modelle, Turnier am Termin anlegen

**Files:**
- Create: `portal/tournament/{__init__,apps,models,admin,services,source,urls,views,forms}.py`,
  `portal/tournament/migrations/0001_initial.py`, `portal/tournament/templates/tournament/{overview,settings}.html`,
  `portal/tournament/tests/{__init__,conftest,test_tournament}.py`
- Modify: `portal/settings.py` (INSTALLED_APPS nach `portal.events`), `portal/urls.py`,
  `portal/events/templates/events/occurrence_detail.html` (Menü „Weitere Aktionen“: „Turnier anlegen“/„Turnier
  öffnen“ für `MANAGE_EVENTS`)

**Interfaces:**
- Produces (models, alle mit `verbose_name` deutsch):
  - `TournamentKind(TextChoices)`: `OFFICIAL="official","Offizielle Klassen"`, `MATCHED="matched","Gruppen bilden"`
  - `Tournament(occurrence_id: PositiveIntegerField unique, title, day: date, kind, mats: PositiveSmallInteger=2,
    settings: JSONField, created_at)` – `occurrence_id` bewusst kein FK.
  - `AgeClass(tournament FK, name, min_age, max_age, mode: TournamentKind, fight_seconds, golden_score_seconds (0 =
    unbegrenzt), osaekomi_ippon_seconds, osaekomi_wazaari_seconds, notes, order)`
  - `WeightClass(age_class FK, gender: "m"/"w", upper_kg: Decimal|None (None = „+“), order)`
  - `Competitor(tournament FK, member_id/guest_id: PositiveInteger null (Schnappschuss-Bezug), first_name,
    last_name, club, birth_year, gender ("m","w","d",""), grade (Grade-Werte), reported_kg, weighed_kg,
    weighed_at, status: "present"/"absent"/"withdrawn", late: bool)` mit `weight` = weighed_kg or reported_kg,
    `age(year)`; `group` und `weight_changed_after_grouping` kommen in Task 5.
  - `TournamentLog(tournament FK, at, actor_name, action, summary, changes: JSON)`.
  - `Device` (Task 3), `Group` (Task 5), `Match` (Task 6) jeweils mit eigener Migration.
  - `Settings` (dataclass in `services.py`): `group_size=4, weight_spread_pct=15, age_years=2, grade_steps=3,
    weight_factor=3.0, age_factor=2.0, grade_factor=0.5, gender_penalty=20.0, pool_max=5, prepool_max=8,
    draw_mode="random"|"clubs", min_rest=2, pair_bouts=3`; `settings_of(t) -> Settings`, `save_settings(t, s)`.
  - `services.create_for_occurrence(occurrence_id: int, by) -> Tournament`; `services.log(t, actor, action, summary,
    changes=None) -> TournamentLog` (actor: User oder Device).
  - `source.occurrence_info(occurrence_id) -> OccurrenceInfo(title, day)`, später `participants(...)` (Task 2).

- [ ] **Step 1: Failing tests** in `test_tournament.py`:
  - `test_create_from_occurrence`: Abteilungsleitung postet `tournament_create` für einen Termin → 302 auf
    `tournament_overview`, `Tournament.title == event.title`, `day == occurrence.starts_at` (lokal) Datum, ein
    `TournamentLog` „Turnier angelegt“; zweites Anlegen leitet auf dasselbe Turnier.
  - `test_only_managers`: Übungsleiter und Eltern bekommen 403 für Anlegen, Übersicht, Einstellungen.
  - `test_settings_roundtrip`: Formular speichert alle `Settings`-Felder; leere Werte → Voreinstellung.
  - `test_only_source_knows_portal_apps`: kein Modul in `portal/tournament/` außer `source.py` (und `tests/`)
    importiert `portal.events` oder `portal.members` (per `ast`).
- [ ] **Step 2:** `uv run pytest portal/tournament -q` → FAIL (App fehlt).
- [ ] **Step 3:** App, Modelle, Migration (`makemigrations tournament`), Admin (alle Modelle, `Device` mit
  `secret_fields=("token","code")`), Views `tournament_create` (POST), `tournament_overview`, `tournament_settings`,
  URLs unter `turnier/<int:pk>/…`, Menüeintrag am Termin.
- [ ] **Step 4:** Tests grün; `uv run pytest portal/core/tests/test_admin.py -q` grün (Admin-Vollständigkeit).
- [ ] **Step 5:** Commit `feat: Turnier zu einem Termin anlegen`

### Task 2: Altersklassen mit DJB-Vorlage, Wettkämpfer übernehmen, Nachmelden, Korrigieren

**Files:**
- Create: `portal/tournament/classes.py`, `portal/tournament/competitors.py`,
  `templates/tournament/{classes,competitors,competitor_form}.html`, `tests/test_competitors.py`
- Modify: `source.py`, `views.py`, `urls.py`, `forms.py`

**Interfaces:**
- Produces:
  - `classes.DJB_TEMPLATE: list[dict]` (U9, U11, U13, U15, U18, U21, Erwachsene; je Altersklasse Alter, Kampfzeit,
    Golden Score, Osaekomi-Zeiten, Hinweise, Gewichtsklassen m/w). Werte aus der aktuellen DJB-Wettkampfordnung und den
    Jugendregeln, Quelle und Stand als Kommentar; im ADR (Task 10) dokumentiert.
  - `classes.load_template(t) -> None` (ersetzt Klassen, nur solange keine Gruppe Kämpfe hat),
    `classes.age_class_for(t, age: int) -> AgeClass | None`, `classes.weight_class_for(ac, gender, kg) -> WeightClass |
    None` (kleinste Obergrenze ≥ kg, sonst „+“; ohne Gewicht `None`).
  - `source.participants(occurrence_id) -> list[ParticipantData]` (angemeldete Teilnahmen ohne Übungsleiter-Rolle;
    Mitglieder und Gäste mit Name, Verein – Mitglieder: „Wedeler TSV“ –, Jahrgang, Geschlecht, Graduierung, Gewicht
    der Teilnahme bzw. Person).
  - `competitors.sync(t, by) -> SyncResult(added, unchanged)` – idempotent über `member_id`/`guest_id`;
    `competitors.add_late(t, data, by) -> Competitor` (`late=True`); `competitors.update(c, data, by)`;
    `competitors.set_status(c, status, by)`. Jede Änderung → `services.log`.

- [ ] **Step 1: Failing tests** `test_competitors.py`:
  - `test_template_loads_classes`: nach `load_template` gibt es U13 mit Gewichtsklassen für m und w, „+“-Klasse
    vorhanden; `weight_class_for(u15, "m", Decimal("41.2"))` liefert die Klasse mit nächster Obergrenze.
  - `test_sync_takes_registered_participants_once`: Mitglied angemeldet, Gast angemeldet, Mitglied auf Warteliste,
    Trainer-Rolle → genau 2 Wettkämpfer; zweiter `sync` fügt nichts hinzu; später angemeldetes Mitglied kommt beim
    dritten `sync` dazu.
  - `test_late_registration_and_correction`: Nachmeldung ohne Bezug (`member_id is None`, `late=True`); Name
    korrigieren protokolliert alt → neu im `TournamentLog.changes`.
  - `test_deleting_member_keeps_competitor`: Mitglied löschen → Wettkämpfer bleibt mit Name.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Umsetzen; Seiten „Klassen“ (Vorlage laden, Klassen bearbeiten per Formset) und „Wettkämpfer“
  (Liste mit Status, Gewicht, „Übernehmen“, „Nachmelden“, Bearbeiten).
- [ ] **Step 4:** grün.
- [ ] **Step 5:** Commit `feat: Turnier übernimmt Wettkämpfer vom Termin, mit Nachmeldung und DJB-Klassen`

### Task 3: Geräte koppeln (QR-Code und Einmalcode) und Wiegen

**Files:**
- Create: `portal/tournament/devices.py`, `templates/tournament/{devices,pair,weigh}.html`,
  `portal/static/js/tournament-weigh.js` (Suche filtern ohne Neuladen), `tests/test_devices.py`, `tests/test_weigh.py`
- Modify: `views.py`, `urls.py`, `competitors.py`

**Interfaces:**
- Produces:
  - `Device(tournament FK, task: "scale"|"mat"|"display", mat: PositiveSmallInteger null, label, token (48 Zeichen
    zufällig, für QR-URL), code (6 Zeichen aus `quicklinks.ALPHABET`-gleichem Alphabet, eindeutig unter gültigen),
    code_expires_at, access (64 Zeichen, gesetzt beim Koppeln), paired_at, valid_until, revoked_at)`
  - `devices.create(t, task, mat=None, by) -> Device` (Code 10 Minuten gültig, `valid_until` = Ende des Turniertags
    lokal); `devices.pair_by_code(code) -> Device | None`, `devices.pair_by_token(token) -> Device | None` (je nur
    einmal, nur vor Ablauf, nicht widerrufen); `devices.revoke(d, by)`; `devices.current(request, t) -> Device |
    None` (Cookie `tournament_device`, `secure`, `httponly`, `samesite=Lax`, Wert = `access`).
  - Decorator `views.tournament_access(*tasks)`: erlaubt `MANAGE_EVENTS` oder gekoppeltes, gültiges Gerät mit
    passender Aufgabe für **dieses** Turnier; sonst 403 (Gerät) bzw. Login-Redirect.
  - `competitors.weigh(c, kg: Decimal, by) -> None` (setzt `weighed_kg`, `weighed_at`; das Flag für Änderungen nach
    der Einteilung ergänzt Task 5).
  - URLs: `turnier/koppeln/` (Code-Eingabe, öffentlich), `turnier/koppeln/<token>/` (QR-Ziel),
    `turnier/<pk>/geraete/`, `turnier/<pk>/wiegen/`, QR als SVG/PNG wie `events.views._qr_response`.

- [ ] **Step 1: Failing tests**:
  - `test_pair_by_code_once`: Code koppelt, setzt Cookie; zweite Eingabe desselben Codes → „Code ungültig oder
    abgelaufen“; Code nach 11 Minuten → ungültig; Kleinschreibung/Leerzeichen egal.
  - `test_pair_by_qr_token_once` analog.
  - `test_device_limited_to_task_and_tournament`: Waage-Gerät darf `tournament_weigh` dieses Turniers (200), nicht
    `tournament_groups` (403) und nicht `tournament_weigh` eines anderen Turniers (403); nach `revoke` oder nach
    `valid_until` → 403.
  - `test_weigh_from_scale_device`: Gerät trägt 34,8 ein → `weighed_kg == Decimal("34.8")`, Log mit Akteur
    „Waage“ (Gerätebezeichnung); Komma und Punkt als Dezimaltrenner; „abc“ → Formularfehler.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Umsetzen. Seite „Geräte“: Aufgabe wählen (in Stufe 1 nur „Waage“ anlegbar), Karte mit QR-Code und
  großem Einmalcode `ABC-234`, Liste gekoppelter Geräte mit „Entziehen“. Seite „Wiegen“ fürs Handy: Suchfeld,
  Treffer mit Jahrgang/Verein/gemeldetem Gewicht, Eingabe Gewicht, „nicht erschienen“.
- [ ] **Step 4:** grün; `e2e/pages.spec.ts` um „Geräte“, „Gerät koppeln“, „Wiegen“ mit axe ergänzen; E2E im
  Playwright-Container grün.
- [ ] **Step 5:** Commit `feat: Turnier-Geräte per QR-Code oder Einmalcode koppeln und wiegen`

**Meilenstein A abschließen:** Hilfe-Kapitel `turnier.html` (Anlegen, Wettkämpfer, Geräte, Wiegen) mit Screenshots,
in `portal/help/chapters.py` für `MANAGE_EVENTS`; checks + reviewer; PR „feat: Turniere vorbereiten (Wettkämpfer,
Geräte, Wiegen)“.

## Meilenstein B (PR 2): Gruppenbildung

### Task 4: Gruppenvorschlag (Kostenfunktion) und offizielle Einteilung

**Files:**
- Create: `portal/tournament/grouping.py`, `tests/test_grouping.py`

**Interfaces:**
- Consumes: `Competitor`, `Settings`, `classes.age_class_for/weight_class_for`.
- Produces:
  - `Candidate` (dataclass: `id, gender, birth_year, kg: Decimal|None, grade_rank: int, club`) –
    `grouping` arbeitet nur auf Candidates (rein, ohne DB).
  - `GroupCost(total: float, weight_pct: float|None, age_span: int, grade_span: int, mixed: bool,
    flags: list[str])` – Flags (Anzeigetexte): „Gewicht 18 % – über dem Ziel“, „3 Jahrgänge“, „gemischt“,
    „Gewicht fehlt“, „Einzelgruppe“, „Größe 6 – über dem Ziel“.
  - `cost(members: Sequence[Candidate], s: Settings) -> GroupCost`
  - `propose(cands: Sequence[Candidate], s: Settings) -> list[list[int]]` (Listen von Candidate-IDs; jeder genau
    einmal; deterministisch).
  - `official(cands, t) -> dict[tuple[age_class_id, gender, weight_class_id|None], list[int]]`

`cost`: Überschreitung `x` eines Zielwerts kostet `factor · x²` (Gewicht in Prozentpunkten über
`weight_spread_pct`/5, Alter in Jahrgängen über `age_years`, Kyu-Stufen über `grade_steps`); Abweichung von
`group_size` kostet `1.0 · |n − group_size|`, Einzelgruppe pauschal `8.0`; gemischt (m und w zugleich) kostet
`gender_penalty`; „d“/leer zählt als offen, nie als gemischt.

`propose` (Algorithmus, nicht durch Signatur bestimmt):
```
1. Je Geschlecht (m, w; offene zunächst zu dem Geschlecht, in dessen sortierter Liste sie die kleinsten Kosten
   verursachen) sortieren nach (birth_year, kg or Infinity, grade_rank, id).
2. Dynamische Programmierung über zusammenhängende Abschnitte der Länge 1..group_size+2:
   best[i] = min(best[j] + cost(sorted[j:i]).total)  → Ausgangseinteilung.
3. Lokale Verbesserung bis keine Verbesserung (max. 50 Durchgänge): einzelne Kandidaten zwischen Gruppen
   (auch über Geschlechter) verschieben oder tauschen, wenn die Summe der Kosten sinkt; Einzelgruppen dürfen mit einer
   anderen Gruppe verschmelzen, wenn das billiger ist.
4. Ergebnis sortiert nach (Geschlecht, kleinster Jahrgang, kleinstes Gewicht).
```

- [ ] **Step 1: Failing tests** (`test_grouping.py`, nur Candidates, keine DB):
  - `test_everyone_exactly_once_and_deterministic`: 37 zufällig erzeugte (Seed 1) → Vereinigung = alle IDs, keine
    doppelt; zweimal `propose` → gleiches Ergebnis.
  - `test_similar_kids_grouped_within_targets`: 8 Jungen 2015/2016, 30–35 kg → 2 Gruppen à 4, jede
    `weight_pct <= 15` und `age_span <= 1`.
  - `test_outlier_gets_single_group`: 4 Jungen 31–35 kg + 1 Junge 2014 mit 41,5 kg → Ausreißer allein, Flag
    „Einzelgruppe“.
  - `test_genders_separate_unless_clearly_better`: 4 m + 4 w ähnlich → nie gemischt; 1 w + 4 m sehr ähnlich, sonst
    keine Mädchen → w als Einzelgruppe (Kosten 8 < 20).
  - `test_open_gender_not_mixed` (Review Focus 2): „d“ kommt in eine Jungengruppe ohne Flag „gemischt“.
  - `test_missing_weight_still_grouped` (Review Focus 1): Kandidat ohne kg landet in einer Gruppe seines Jahrgangs,
    Flag „Gewicht fehlt“.
  - `test_no_hard_limits`: `weight_spread_pct=1` → trotzdem jeder in einer Gruppe.
  - `test_performance`: 200 Kandidaten < 2 Sekunden.
  - `test_official_assignment`: U15 m 41,2 kg und 43,0 kg in dieselbe Klasse, 46,5 kg in die nächste; ohne Gewicht →
    Schlüssel mit `None`.
- [ ] **Step 2:** FAIL. **Step 3:** umsetzen. **Step 4:** grün.
- [ ] **Step 5:** Commit `feat: Gruppenvorschlag nach Alter, Gewicht und Kyu`

### Task 5: Gruppen-Seite: Vorschlag übernehmen, Ziehen, festhalten, teilen, zusammenlegen

**Files:**
- Create: `templates/tournament/groups.html`, `templates/tournament/_group_card.html`,
  `portal/static/js/tournament-groups.js`, `tests/test_groups_view.py`
- Modify: `models.py` (Group; `Competitor.group` FK null, `Competitor.weight_changed_after_grouping`), Migration,
  `competitors.weigh` (setzt das Flag, wenn `group` gesetzt ist und sich das Gewicht ändert), `services.py`,
  `views.py`, `urls.py`

**Interfaces:**
- Produces:
  - `Group(tournament FK, number, name (z. B. „Jungen U13 −40 kg“ bzw. „Gruppe 7“), age_class FK null, gender,
    weight_class FK null, fixed: bool, system: "pool"|"prepool"|"double_ko"|"" (leer = automatisch), draw_mode: ""
    (= Turnier), mat: int null, order)`; `Group.has_matches` (Kämpfe angelegt).
  - `services.apply_proposal(t, by) -> int` (ersetzt alle nicht festgehaltenen Gruppen **ohne Kämpfe**; offizielle
    Altersklassen per `grouping.official`, andere per `grouping.propose`; nur anwesende/ungewogene, nicht
    „absent“/„withdrawn“); `services.move(c, group|None, by)`, `split(g, ids, by) -> Group`, `merge(a, b, by)`,
    `set_fixed(g, bool, by)`, `group_cost(g) -> GroupCost`; jede Änderung → `log`. Ein Umzug löscht
    `weight_changed_after_grouping`.
  - JS: SortableJS mit `group: "competitors"` zwischen Karten; nach Ablegen POST `tournament_move` (`competitor`,
    `group`), Antwort = neu gerenderte Karten (htmx-Swap der beiden betroffenen Karten). Ohne JS: Auswahlfeld „In
    Gruppe …“ je Wettkämpfer.

- [ ] **Step 1: Failing tests**:
  - `test_apply_proposal_keeps_fixed_groups`: festgehaltene Gruppe bleibt mit gleicher Besetzung; übrige neu.
  - `test_groups_with_matches_untouched` (Review Focus 3): Gruppe mit ausgelosten Kämpfen bleibt bei
    `apply_proposal` unverändert, auch wenn nicht `fixed`.
  - `test_move_split_merge_logged`: verschieben → Kosten beider Gruppen neu, Log „Ben M. → Gruppe 3“; teilen und
    zusammenlegen ergeben erwartete Besetzung.
  - `test_card_shows_span_and_flags`: Seite enthält „2015–2016“, „31,2–34,8 kg (11 %)“, Flag-Texte; Einzelgruppe
    mit Hinweis „Freundschaftskämpfe vorschlagen“ (Ziel: Task 7).
  - `test_weight_change_after_grouping_flagged` (Review Focus 5): Wettkämpfer in Gruppe, neues Gewicht → Flag und
    Hinweis „Gewicht nach Einteilung geändert“ auf der Karte; gleiches Gewicht erneut → keine Änderung.
  - `test_moving_into_group_with_matches_refused`: Verschieben in/aus Gruppe mit Kämpfen → Meldung „Gruppe hat schon
    Kämpfe – erst Auslosung zurücknehmen“.
- [ ] **Step 2:** FAIL. **Step 3:** umsetzen (Karten wie in Spec 5.4, Markierungen `badge-soft badge-error`).
- [ ] **Step 4:** grün; E2E: Spec `e2e/tournament.spec.ts` – Vorschlag übernehmen, Kämpfer per Ziehen verschieben,
  Karte aktualisiert sich; axe für die Seite.
- [ ] **Step 5:** Commit `feat: Turniergruppen per Vorschlag bilden und von Hand anpassen`

**Meilenstein B abschließen:** Hilfe „Gruppen bilden“ + Screenshots; checks, E2E, reviewer; PR „feat: Gruppen für
Turniere bilden“.

## Meilenstein C (PR 3): Kampfsysteme, Auslosung, Freundschaftskämpfe, Kampfplan

### Task 6: Kampfsysteme und Auslosung

**Files:**
- Create: `portal/tournament/systems.py`, `portal/tournament/draw.py`, `tests/test_systems.py`, `tests/test_draw.py`

**Interfaces:**
- Produces:
  - `Match(group FK, bracket: "pool"|"pool_a"|"pool_b"|"main"|"rep_a"|"rep_b"|"semi"|"final"|"bronze"|"friendly",
    round, slot, white FK Competitor null, blue FK null, white_from FK Match null, white_from_winner: bool, blue_from,
    blue_from_winner, friendly: bool, mat null, order null, status: "planned"|"ready"|"done"|"void", winner FK null,
    result: ""|"ippon"|"wazaari"|"yuko_decision"|"hansoku"|"fusen"|"kiken"|"draw", white_points, blue_points)`
  - `systems.system_for(n: int, s: Settings) -> str` (≤ pool_max → "pool", ≤ prepool_max → "prepool", sonst
    "double_ko"; n == 2 → "pool" mit `pair_bouts`).
  - `systems.build(g, order: list[Competitor]) -> list[Match]` (legt Kämpfe an, K.-o.-Folgekämpfe mit `*_from`).
  - `systems.advance(m) -> None` (nach Ergebnis: Folgekämpfe füllen, Freilose sofort entscheiden).
  - `draw.order(competitors, mode, seed: int) -> list[Competitor]` – "random": gemischt mit `random.Random(seed)`;
    "clubs": gleiche Vereine so verteilt, dass sie in Runde 1 nicht und möglichst in verschiedenen Hälften stehen.
  - `services.draw_group(g, by, seed=None)` (Seed gespeichert in `Group`-Log; nur ohne Ergebnisse; neu auslosen löscht
    Kämpfe ohne Ergebnis), `services.undo_draw(g, by)`.

Kampfsysteme (Abgleich mit aktueller DJB-WKO vor Umsetzung, Abweichungen im ADR festhalten):
- **Pool:** jeder gegen jeden, Reihenfolge nach Berger-Tabelle (maximale Pausen); 2 Kämpfer: `pair_bouts`
  Kämpfe, der dritte nur bei 1:1 (`status="void"` sonst).
- **Vorgepooltes K.-o. (6–8):** Pools A/B (Größen ⌈n/2⌉/⌊n/2⌋, abwechselnd aus der Auslosung), Halbfinale A1–B2 und
  B1–A2, Finale; Plätze 1, 2, 3, 3.
- **Doppel-K.-o. (≥ 9):** Hauptrunde auf nächste Zweierpotenz mit Freilosen; Verlierer der oberen Hälfte in die
  Trostrunde `rep_b`, der unteren in `rep_a` (Kreuzung gegen Wiederholungen); Sieger jeder Trostrunde gegen den
  Halbfinal-Verlierer der **anderen** Hälfte um Platz 3; Plätze 1, 2, 3, 3, 5, 5, 7, 7. Würde ein Trostrunden-Kampf
  eine frühere Begegnung wiederholen, gleichwertige Positionen derselben Trostrunden-Runde tauschen; ist das nicht
  möglich, `Match`-Hinweis „Wiederholung“.

- [ ] **Step 1: Failing tests**:
  - `test_system_thresholds`: 2→pool, 5→pool, 6→prepool, 8→prepool, 9→double_ko; mit `pool_max=3`: 4→prepool.
  - `test_pool_round_robin`: 4 Kämpfer → 6 Kämpfe, jede Paarung genau einmal, niemand in zwei aufeinanderfolgenden
    Kämpfen (Berger).
  - `test_pair_third_bout_only_on_tie`.
  - `test_prepool_crossover_semis`: Pool-Gegner treffen frühestens im Finale.
  - `test_double_ko_structure_12`: 12 Kämpfer → 4 Freilose, Freilose sofort entschieden, nach simulierten Siegen der
    weißen Seite ergeben sich Plätze 1, 2, 3, 3, 5, 5, 7, 7.
  - `test_double_ko_no_rematch_in_repechage`: 16 Kämpfer, alle Ergebnisse zufällig (Seed 1..50) → in keiner Trostrunde
    eine Paarung, die schon in der Hauptrunde stattfand, außer als „Wiederholung“ markiert; bei 16 nie markiert.
  - `test_draw_random_reproducible`: gleicher Seed → gleiche Reihenfolge.
  - `test_draw_clubs_separates`: 8 Kämpfer, 2 Vereine à 4 → in Runde 1 (K.-o.) keine Vereinspaarung, je Hälfte 2.
  - `test_redraw_only_without_results`: Gruppe mit Ergebnis → `draw_group` verweigert.
- [ ] **Step 2:** FAIL. **Step 3:** umsetzen. **Step 4:** grün.
- [ ] **Step 5:** Commit `feat: Kampfsysteme und Auslosung für Turniergruppen`

### Task 7: Freundschaftskämpfe und Kampfplan auf Matten

**Files:**
- Create: `portal/tournament/schedule.py`, `templates/tournament/{schedule,friendly_form}.html`,
  `tests/test_schedule.py`, `tests/test_friendly.py`
- Modify: `services.py`, `views.py`, `urls.py`, `_group_card.html`

**Interfaces:**
- Produces:
  - `services.suggest_friendlies(c, s, limit=3) -> list[Competitor]` (kleinste `grouping.cost` für das Paar, ohne
    eigene Gruppe, bevorzugt wer bisher die wenigsten Kämpfe hat); `services.add_friendly(g, white, blue, by) ->
    Match` (`friendly=True`, `bracket="friendly"`, beliebige Kämpfer, auch gruppenfremd).
  - `schedule.assign_mats(t) -> None` (Gruppen ohne Matte gleichmäßig nach geschätzter Dauer: Kämpfe ×
    (Kampfzeit + 60 s); bestehende Zuordnung bleibt), `schedule.order(t) -> None` (je Matte Reihenfolge `order`
    setzen: gierig den nächsten **bereiten** Kampf wählen, dessen Kämpfer in den letzten `min_rest` Kämpfen aller Matten
    nicht dran waren, bevorzugt aus der zuletzt gewählten Gruppe; findet sich keiner, den mit der längsten Pause);
    `schedule.queue(t, mat) -> list[Match]`.

- [ ] **Step 1: Failing tests**:
  - `test_add_friendly_across_groups`: `add_friendly` legt Kampf mit `friendly=True` zwischen Kämpfern zweier Gruppen
    an; er erscheint im Kampfplan mit Badge „Freundschaftskampf“ (Wertung prüft Task 8).
  - `test_single_group_suggestions`: Einzelgruppe Finn → 3 Vorschläge aus Nachbargruppen, sortiert nach Kosten.
  - `test_mats_balanced`: 6 Gruppen mit 6/6/3/3/10/10 Kämpfen auf 2 Matten → Summen je Matte unterscheiden sich um
    höchstens die größte Einzelgruppe.
  - `test_min_rest_respected`: 3 Pools à 4 auf einer Matte, `min_rest=2` → kein Kämpfer in zwei Kämpfen mit weniger
    als 2 anderen dazwischen, sofern möglich.
- [ ] **Step 2:** FAIL. **Step 3:** umsetzen; Seite „Kampfplan“: je Matte Spalte mit Reihenfolge, Gruppe, weiß/blau,
  Freundschaftskampf-Badge; Gruppe per Auswahl einer anderen Matte zuordnen; „Neu ordnen“.
- [ ] **Step 4:** grün; axe für „Kampfplan“.
- [ ] **Step 5:** Commit `feat: Freundschaftskämpfe und Kampfplan auf Matten`

**Meilenstein C abschließen:** Hilfe „Auslosung und Kampfplan“; checks, E2E, reviewer; PR „feat: Kampfsysteme,
Auslosung und Kampfplan für Turniere“.

## Meilenstein D (PR 4): Ergebnisse, Platzierungen, Ergebnisliste

### Task 8: Ergebnisse von Hand, Ausfälle, Platzierungen

**Files:**
- Create: `portal/tournament/results.py`, `templates/tournament/{result_form,results}.html`, `tests/test_results.py`
- Modify: `views.py`, `urls.py`, `competitors.py` (`set_status` → offene Kämpfe)

**Interfaces:**
- Produces:
  - `results.record(m, winner: Competitor, result: str, by) -> None` (Punkte: Ippon/Hansoku-make/Fusen-gachi/Kiken
    = 10, Waza-ari = 1, Entscheidung = 0 – mit DJB-WKO abgleichen; setzt `status="done"`, ruft `systems.advance`,
    `log`); `results.correct(m, ..., by)` (nur wenn Folgekämpfe noch kein Ergebnis haben).
  - `results.placements(g) -> list[Placement(place: int, competitor, wins, points)]` – Pool: Siege, dann Punkte,
    dann direkter Vergleich; bleibt Gleichstand unter drei, gleicher Platz und Hinweis „Stichkampf nötig“;
    K.-o.-Systeme aus dem Baum. Freundschaftskämpfe zählen nie.
  - `competitors.set_status(c, "absent"|"withdrawn", by)`: offene Kämpfe → Gegner gewinnt mit „fusen“ (vor erstem
    Kampf) bzw. „kiken“ (danach), K.-o. rückt weiter.

- [ ] **Step 1: Failing tests**:
  - `test_pool_ranking_wins_then_points_then_direct`.
  - `test_three_way_tie_flagged`.
  - `test_friendly_not_in_ranking`.
  - `test_ko_placements_from_bracket` (vorgepoolt und Doppel-K.-o.).
  - `test_withdrawal_gives_fusen_and_advances` (Review Focus 4): Kämpfer im Doppel-K.-o. „nicht erschienen“ →
    Gegner im offenen Kampf Sieger mit „fusen“, Folgekampf gefüllt.
  - `test_correction_blocked_after_next_bout`.
  - `test_scale_device_cannot_record`: Waage-Gerät → 403 auf `tournament_result`.
- [ ] **Step 2:** FAIL. **Step 3:** umsetzen; Ergebnis-Formular am Kampf (Sieger weiß/blau, Wertung), erreichbar aus
  dem Kampfplan.
- [ ] **Step 4:** grün.
- [ ] **Step 5:** Commit `feat: Turnierergebnisse eintragen und Platzierungen berechnen`

### Task 9: Ergebnisliste, Excel, Platz am Mitglied

**Files:**
- Create: `portal/tournament/export.py`, `tests/test_export.py`
- Modify: `templates/tournament/results.html`, `source.py`, `portal/members/templates/members/member_detail.html`
  (bzw. die Seite, die Eltern zu ihrem Kind sehen – vor Umsetzung prüfen), `portal/members/views.py` über
  `portal.tournament.services.placements_for_member(member_id) -> list[MemberPlacement(title, day, group, place)]`

**Interfaces:**
- Produces: `export.workbook(t) -> bytes` mit Blättern „Platzierungen“ (Gruppe, Platz, Nachname, Vorname, Verein,
  Jahrgang) und „Kämpfe“ (Matte, Nr., Gruppe, Weiß, Blau, Sieger, Wertung, Freundschaftskampf).
- Sichtbarkeit: Ergebnisliste für `MANAGE_EVENTS` und Übungsleiter (`Role.TRAINER`); Eltern/eigene Mitglieder sehen
  nur die eigenen Plätze auf der Mitgliederseite.

- [ ] **Step 1: Failing tests**: `test_workbook_sheets_and_rows` (mit openpyxl gelesen), `test_results_visibility`
  (Eltern 403 auf Ergebnisliste, Übungsleiter 200), `test_member_page_shows_place` (Mutter sieht „Platz 2 ·
  Kreisturnier · Gruppe 7“ bei Mia, nicht bei fremdem Kind).
- [ ] **Step 2:** FAIL. **Step 3:** umsetzen. **Step 4:** grün; axe für „Ergebnisse“.
- [ ] **Step 5:** Commit `feat: Turnier-Ergebnisliste mit Excel und Platz am Mitglied`

### Task 10: ADR, Hilfe, Abschluss

**Files:**
- Create: `docs/adr/0036-turniermanagement.md` (App-Grenze und Schnappschüsse, Kostenfunktion statt Grenzen,
  Kampfsysteme und Abweichungen von der WKO, Gerätekopplung, Ergebnisse unbefristet bis zur Datenschutz-Stufe, Quellen
  der DJB-Werte), Hilfe-Abschnitte „Ergebnisse“
- Modify: `docs/adr/README.md`, `docs/ARCHITECTURE.md` (App `tournament`), `portal/help/templates/help/chapters/turnier.html`

- [ ] **Step 1:** Doku schreiben (docs-writer), Hilfe-Screenshots `npm run help:screenshots`.
- [ ] **Step 2:** `uv run ruff format . && uv run ruff check --fix . && PORTAL_SECRET_KEY=ci uv run mypy portal &&
  uv run pytest` → alles grün; E2E im Playwright-Container grün.
- [ ] **Step 3:** reviewer über den Diff; Funde bewerten und beheben.
- [ ] **Step 4:** Commit `docs: Turniermanagement (ADR 0036, Hilfe)`; PR „feat: Turnierergebnisse und Ergebnisliste“.
