# Erklärungen, Einwilligungen und Nachweise – Design

Stand: 20.12.2026, mit dem Maintainer abgestimmt.

## Ziel und Hintergrund

Übungsleiter müssen regelmäßig Erklärungen abgeben (Übungsleiterpauschale nach § 3 Nr. 26 EStG, Ehrenkodex) und
Nachweise vorlegen (erweitertes Führungszeugnis nach § 72a SGB VIII, Erste-Hilfe-Kurs, Lizenzen). Mitglieder bzw.
Erziehungsberechtigte willigen in Veröffentlichungen ein (Website, Social Media, Presse). Heute läuft das auf Papier,
verstreut und ohne Erinnerung an Fristen. Das Portal soll das digital, nachweisbar und datensparsam abbilden.

Rechtlicher Rahmen (Einschätzung, keine Rechtsberatung; verbindliche Texte liefern Hauptverein, Datenschutzbeauftragter
oder Steuerberater):

- Pauschale-Erklärung: keine Schriftform nötig; Abgabe nach Anmeldung im Portal genügt. Unveränderbar und abrufbar
  aufbewahren (GoBD), mehrjährig.
- Führungszeugnis: nur Einsicht, keine Kopie. Gespeichert werden dürfen nur: Einsicht erfolgt, Ausstellungsdatum,
  „kein einschlägiger Eintrag“. Löschen spätestens 3 Monate nach Ende der Tätigkeit. Wiedervorlage üblich nach 5 Jahren.
- Einwilligungen (Art. 6, 7, 8 DSGVO, KUG): elektronisch zulässig; nachweisbar, informiert, je Zweck getrennt, Widerruf
  so einfach wie die Einwilligung. Minderjährige: Erziehungsberechtigte, ab etwa 14 zusätzlich das Kind.
- Beweis: keine qualifizierte Signatur nötig. Anmeldung + Audit-Eintrag + Bestätigungsmail reichen.

## Ziele

- Vorlagen dynamisch im Portal pflegen (Daten statt Konstanten, wie ADR 0012), ohne Software-Update.
- Übungsleiter sehen, was von ihnen fehlt oder bald abläuft, und erledigen es im Portal.
- Abteilungsleitung sieht den Stand aller und prüft Nachweise, optional im Vier-Augen-Prinzip.
- Jede Abgabe hält den genauen Text fest, den die Person gesehen hat.
- Erinnerungen vor Ablauf, an die Person und an die Abteilungsleitung.

## Nicht-Ziele

- Keine qualifizierte elektronische Signatur, keine PDF-Unterschriften.
- Keine verbindlichen Rechtstexte; die mitgelieferten Vorlagen tragen Platzhaltertexte.
- Kein harter Block bei fehlendem Führungszeugnis (nur Hinweis).
- Keine Selbstregistrierung von Mitgliedern oder Eltern für Einwilligungen.

## Anti-Ziele

- Eine Kopie oder ein Scan des Führungszeugnisses landet im Portal – technisch ausgeschlossen, nicht nur ausgeblendet.
- Daten bleiben länger als nötig (Anhänge, Führungszeugnis-Vermerke).
- Ein späterer Textwechsel verfälscht, was jemand früher erklärt hat.

## Begriffe

| Oberfläche | Code | Bedeutung |
|---|---|---|
| Erklärung | `kind=declaration` | Selbstauskunft des Benutzers; abgeben, im Turnus erneuern |
| Einwilligung | `kind=consent` | für ein Mitglied; erteilen, jederzeit widerrufen |
| Nachweis | `kind=proof` | Benutzer reicht ein, andere prüfen; Gültigkeit, Ablauf |
| Vorlage | `Template` | was verlangt wird, mit Textversionen |
| Bereich „Erklärungen und Nachweise“ | App `portal/compliance` | |

## Gewählter Ansatz

**Ansätze:**

- A – eine Vorlage, eine Abgabe-Tabelle für alles: wenig Code, aber Prüfung, Widerruf, Anhang und Löschfristen mischen
  sich in einem Datensatz; Auskunft/Löschen werden unübersichtlich.
- **B – gemeinsame Vorlagen, zwei Arten von Abgaben (gewählt):** Vorlagen mit Textversionen für alle drei Arten;
  Abgaben als `Statement` (Erklärung/Einwilligung) und `Proof` (Nachweis mit Prüfung, Anhang, Gültigkeit). Trennt sauber,
  ohne etwas dreifach zu bauen.
- C – drei getrennte Bereiche: maximal klar, aber Versionierung, Zielgruppen, Erinnerungen und Übersicht dreifach.

Der Maintainer hat B gewählt.

## Datenmodell (fachlich)

**Vorlage** (`Template`)

- Art: Erklärung, Einwilligung oder Nachweis (nach Anlage nicht änderbar).
- Name, Kurzbeschreibung, aktiv/ausgemustert. Ausgemusterte Vorlagen verlangen nichts mehr; Abgaben bleiben erhalten.
- Textversionen (`TemplateVersion`): Text (einfacher Absatz-Text, Links erlaubt), gültig ab, Versionsnummer. Eine
  neue Version kann als „erneute Abgabe nötig“ markiert werden (für wesentliche Änderungen) oder nicht (Tippfehler).
  Nur bei Erklärung und Einwilligung; beim Nachweis beschreibt der Text nur, was vorzulegen ist.
- Zielgruppe:
  - Erklärung/Nachweis: alle Übungsleiter (siehe „Mitglied und Benutzer“).
  - Einwilligung: Mitglieder, optional mit Mindest-/Höchstalter.
- Turnus (Erklärung): einmalig oder jährlich (Kalenderjahr). Jährliche Erklärungen gelten für ein Kalenderjahr und
  werden ab 1.12. für das Folgejahr angeboten.
- Gültigkeit (Nachweis): Jahre ab Ausstellungsdatum, oder „bis-Datum wird eingegeben“, oder unbefristet.
- Erinnerung: Vorlauf in Wochen (Standard 8).
- Anhang (Nachweis): verboten, erlaubt oder Pflicht; „Anhang nach Bestätigung löschen“ (Standard an).
- Prüfung (Nachweis): Prüferrolle Abteilungsleiter oder Administrator; Vier-Augen-Prinzip an/aus.
- Merkmale aus dem Code (Auswahlliste, je Merkmal höchstens eine aktive Vorlage):
  - `police_certificate` – „Führungszeugnis nach § 72a SGB VIII“ (nur Nachweis): Anhang technisch verboten und nicht
    umstellbar, Vier-Augen standardmäßig aus, eigene Löschregel, Hinweis bei Einteilung.
  - `trainer_allowance` – „gehört zur Übungsleiterpauschale“ (nur Erklärung, jährlich): Hinweis in der Abrechnung.
  - `photo_consent` – „Fotoerlaubnis“ (nur Einwilligung, PR 2): Hinweis in der Teilnehmerliste.

**Erklärung/Einwilligung** (`Statement`)

- Vorlage, Textversion (Schnappschuss des Textes, damit spätere Änderungen nichts verfälschen).
- Mitglied, abgegeben von Benutzer (Übungsleiter selbst, Mitglied selbst oder Erziehungsberechtigter) bzw. „auf
  Papier erfasst von …“ mit Datum der Papiererklärung; Name des Abgebenden als Schnappschuss. Bezugsjahr bei
  jährlichen Erklärungen.
- Zeitpunkt der Abgabe, Widerruf (Zeitpunkt, durch wen) – Widerruf nur bei Einwilligungen.
- Nie bearbeitbar; eine neue Abgabe erzeugt einen neuen Datensatz.

**Nachweis** (`Proof`)

- Vorlage, Mitglied, eingereicht von Benutzer, Ausstellungsdatum, gültig bis (berechnet oder eingegeben), Anhang (optional), Bemerkung.
- Status: angekündigt (nur Führungszeugnis: „liegt vor, bitte einsehen“) → eingereicht → erste Prüfung erfolgt (nur bei
  Vier-Augen) → bestätigt | abgelehnt; bestätigt wird zu abgelaufen, wenn „gültig bis“ vorbei ist (berechnet, kein Job
  nötig).
- Prüfschritte (`ProofReview`): wer, wann, Ergebnis, Begründung (bei Ablehnung Pflicht). Wer eingereicht hat oder dessen eigenes Mitglied betroffen ist, kann nicht prüfen;
  zweiter Prüfer muss eine andere Person als der erste sein.
- Führungszeugnis: kein Anhang; die prüfende Person bestätigt „Original eingesehen, kein einschlägiger Eintrag“ und
  erfasst das Ausstellungsdatum. Optional kann die Abteilungsleitung den Vermerk auch direkt anlegen (Übungsleiter zeigt
  das Original beim Training, ohne vorher im Portal anzukündigen).

## Mitglied und Benutzer

Alle Abgaben hängen am **Mitglied** und vermerken, **welcher Benutzer** sie abgegeben hat (Maintainer-Entscheidung).
Einteilung, Abrechnung und Einwilligungen laufen ohnehin über das Mitglied; so passt alles zusammen. Ein Übungsleiter
gibt für sein eigenes Mitglied ab (Verknüpfung „eigenes Profil“, `MemberLink` kind `self`); Einwilligungen gibt das
Mitglied selbst oder ein Erziehungsberechtigter ab, Papier-Erfassungen die Abteilungsleitung.

**Wer ist Übungsleiter** (Zielgruppe für Erklärungen und Nachweise): ein Mitglied, dessen verknüpfter Benutzer die
Rolle Übungsleiter hat, oder das in den letzten 12 Monaten eine Übungsleiter-Rolle an einem Termin hatte oder in
einem Zeitplan fest eingeteilt ist. Ohne verknüpften Benutzer kann es selbst nichts abgeben; die Übersicht zeigt
dann „kein Benutzer verknüpft“, und die Abteilungsleitung kann Nachweise (z. B. Führungszeugnis-Vermerk) direkt
erfassen.

**Jeder Übungsleiter braucht ein Führungszeugnis** (Maintainer-Entscheidung). Es gibt keine Einschränkung auf
Kinder- und Jugendtrainings.

## Abläufe

**Übungsleiter**

- Startseite: Karte „Offene Erklärungen und Nachweise“, wenn etwas fehlt, abgelehnt wurde oder binnen Vorlauf abläuft.
- Seite „Erklärungen und Nachweise“: Liste aller für ihn geltenden Vorlagen mit Status (fehlt, abgegeben am …,
  gültig bis …, abläuft bald, abgelehnt mit Begründung) und eigene Historie.
- Erklärung abgeben: Text lesen, Häkchen „Ich erkläre …“, Absenden. Bestätigungsmail mit Text und Zeitpunkt (direkt per
  Mail wie Sicherheitsmails, da Nachweischarakter).
- Nachweis einreichen: Ausstellungsdatum, ggf. gültig bis, ggf. Anhang (PDF/JPG/PNG, max. 10 MB). Führungszeugnis:
  „Liegt vor, bitte einsehen“ ankündigen.
- Bei Ablehnung: Benachrichtigung mit Begründung, neu einreichen möglich.

**Abteilungsleitung**

- Vorlagen anlegen, bearbeiten, neue Textversion, ausmustern.
- Übersicht: Matrix Übungsleiter × Vorlage mit Status; Filter „fehlt/läuft ab“; Export als Excel (openpyxl, wie
  vorhandene Exporte).
- Prüfliste: offene Nachweise; Anhang ansehen (nur Prüfer), bestätigen oder mit Begründung ablehnen. Bei Vier-Augen
  geht ein Nachweis nach der ersten Bestätigung an die anderen Prüfer.
- Führungszeugnis-Vermerk direkt erfassen.
- Einwilligungen (PR 2): auf Papier erfassen, Widerruf auf Papier erfassen.

**Erinnerungen** (Job über `register_daily`, Benachrichtigung über `notify`, Schlüssel je Vorlage/Person/Frist)

- An die Person: wenn etwas fehlt (einmal bei Fälligkeit, dann monatlich), und Vorlauf vor Ablauf.
- An die Abteilungsleitung: wöchentliche Sammelnachricht über offene Prüfungen und Abgelaufenes, nur wenn es etwas
  gibt.
- Abrechnung: Beim Einreichen eines Monats Hinweis (kein Block), wenn die Pauschale-Erklärung für dieses Jahr fehlt.
  Dazu auf der Erklärungsseite als reine Information „bisher abgerechnet X € von 3.300 €“: Summe aller eingereichten
  und freigegebenen Monate des Kalenderjahres, alle Rollen zusammen (pragmatisch; Klärung mit dem Kassenwart steht
  aus, ob z. B. Betreuer herausfallen). Betrag als Einstellung `PORTAL_TRAINER_ALLOWANCE_LIMIT`, Standard 3300.
- Einteilung: Wird ein Mitglied ohne gültiges Führungszeugnis als Übungsleiter eingeteilt (Termin oder Zeitplan),
  sieht die einteilende Person einen Hinweis (kein Block); die Abteilungsleitung sieht es zusätzlich in der Übersicht.

## Datenschutz und Aufbewahrung

- Audit-Log (`portal.core.audit.log`) für Abgabe, Widerruf, Einreichen, Prüfen, Löschen, Vorlagenänderungen.
- Auskunft: Statements, Nachweise, Prüfschritte in `export_*`; Anhänge als Dateien wie bei Veranstaltungen.
- Anhänge: nur Prüfer und der Einreicher sehen sie; Ablage unter `MEDIA_ROOT/nachweise/` ohne öffentliche URL; nach
  Bestätigung gelöscht, wenn die Vorlage das vorsieht.
- Führungszeugnis-Vermerke: Ist ein neuerer Vermerk bestätigt, wird der alte sofort gelöscht (eigene Entscheidung,
  Datensparsamkeit); es gibt immer höchstens einen. Ein abgelaufener Vermerk bleibt bis zum neuen oder bis zur
  Löschung nach Tätigkeitsende stehen. Alle Vermerke werden 3 Monate nach Ende der Tätigkeit gelöscht. Ende der Tätigkeit = das Mitglied ist kein
  Übungsleiter mehr im Sinne von „Mitglied und Benutzer“ (keine Rolle, keine Einteilung in 12 Monaten, keine feste
  Einteilung) oder tritt aus. Der Zeitpunkt wird festgehalten; wird es wieder Übungsleiter, entfällt die Löschung. Täglicher Job.
- Erklärungen zur Pauschale: Aufbewahrung 10 Jahre nach Ablauf des Bezugsjahres (steuerliche Frist), danach
  automatisch gelöscht. Andere Erklärungen und abgelaufene Nachweise: 3 Jahre nach Ablauf bzw. Ende der Tätigkeit.
  Widerrufene Einwilligungen: 3 Jahre nach Widerruf (Nachweis, dass bis dahin eine Einwilligung bestand).
- Mitglied löschen (drei Monate nach Austritt): alles wird mitgelöscht, wie heute schon die Abrechnungen. Die
  steuerliche Aufbewahrung liegt wie bei den Abrechnungen beim Kassenwart (Export/PDF); das Portal ist dafür nicht
  das Archiv. Benutzer löschen: Abgaben bleiben am Mitglied, der Abgebende bleibt als Name-Schnappschuss.

## Ausbaustufen

- **PR 1:** App `compliance`, Vorlagen mit Versionen, Erklärungen, Nachweise mit Prüfung/Vier-Augen/Anhang,
  Führungszeugnis-Regeln, Startseitenkarte, Übersicht + Export, Erinnerungen, Hinweise in Abrechnung und Einteilung,
  Aufbewahrungsjobs, Admin (`PortalAdmin`), Auskunft/Löschen, Hilfe-Kapitel, ADR. Mitgelieferte Vorlagen per
  Datenmigration (inaktiv, mit Platzhaltertext): Pauschale-Erklärung, Ehrenkodex/Selbstverpflichtung,
  Führungszeugnis, Erste-Hilfe-Kurs, Trainerlizenz.
- **PR 2:** Einwilligungen: Erteilen/Widerrufen durch Mitglied oder Erziehungsberechtigte (ab 14 beide), Papier-
  Erfassung, Hinweis „keine Fotoerlaubnis“ in der Teilnehmerliste, Vorlage Fotoerlaubnis Website/Social Media
  (getrennte Vorlagen je Zweck).

## Einschränkungen

- Normale Mitglieder nutzen das Portal noch nicht; Einwilligungen werden bis dahin auf Papier erfasst.
- Vier-Augen braucht mindestens zwei Personen mit Prüferrolle; sonst Hinweis beim Einschalten.
- Feste Rollen: Zielgruppe und Prüfer beschränken sich auf die vorhandenen Rollen.

## Dem Umsetzer überlassen

- Genaue Modell- und Feldnamen, Indizes, Aufteilung in Services und Views.
- Layout der Seiten im Rahmen von ADR 0017 und DaisyUI.
- Ob Statusberechnung per Query oder Python-Hilfsfunktion.
