# 0037 – Erklärungen und Nachweise für Übungsleiter

- Status: angenommen
- Datum: 2026-12-20

## Kontext

Übungsleiter müssen Erklärungen abgeben (Übungsleiterpauschale nach § 3 Nr. 26 EStG, Ehrenkodex) und Nachweise
vorlegen (erweitertes Führungszeugnis nach § 72a SGB VIII, Erste-Hilfe-Kurs, Lizenzen). Das lief auf Papier, verstreut
und ohne Erinnerung. Das Portal soll es digital, nachweisbar und datensparsam abbilden. Einwilligungen von Mitgliedern
(Fotos, Veröffentlichungen) kommen später dazu. Die rechtliche Einordnung ist eine Einschätzung, keine Rechtsberatung;
verbindliche Texte liefern Hauptverein, Datenschutzbeauftragter oder Steuerberater.

## Entscheidung

- **Eigene App `portal/compliance`.** Die Fachlogik liegt in `services.py`, Nachrichten in `notices.py`, Aufbewahrung
  in `retention.py`.
- **Vorlagen sind Daten** (wie ADR 0012): Name, Textversionen, Turnus oder Gültigkeit, Vorlauf der Erinnerung, Anhang,
  Prüferrolle, Vier-Augen-Prinzip. Es gibt drei Arten: Erklärung, Einwilligung, Nachweis. Das **Verhalten der Arten und
  die Merkmale** `police_certificate`, `trainer_allowance` und `photo_consent` liegen im Code; je Merkmal ist höchstens
  eine Vorlage aktiv. Mitgelieferte Vorlagen (Datenmigration) sind inaktiv und tragen Platzhaltertexte.
- **Ansatz B:** gemeinsame Vorlagen mit Textversionen, aber zwei Arten von Abgaben: `Statement` (Erklärung,
  Einwilligung) und `Proof` (Nachweis mit Prüfung, Anhang, Gültigkeit). Ansatz A (eine Tabelle für alles) vermischt
  Prüfung, Widerruf, Anhang und Löschfristen; Ansatz C (drei getrennte Bereiche) baut Versionierung, Zielgruppen,
  Erinnerungen und Übersicht dreifach.
- **Das Mitglied ist der Anker**, der abgebende oder einreichende Benutzer wird vermerkt (als Name-Schnappschuss, er
  überlebt das Löschen des Benutzers). Eine Abgabe speichert den Text der Version, die die Person gesehen hat; sie ist
  nie bearbeitbar.
- **Übungsleiter** im Sinn der App: Mitglied mit einem Benutzer mit Rolle Übungsleiter, oder mit Rolle an einem Termin
  in den letzten 12 Monaten (abgesagte Termine zählen nicht), oder fest in einem laufenden Zeitplan eingeteilt. Ohne
  verknüpften Benutzer kann es nichts selbst abgeben; die Abteilungsleitung erfasst dann direkt.
- **Führungszeugnis:** jeder Übungsleiter braucht eins, nicht nur in Kinder- und Jugendtrainings. Gespeichert wird nur
  der Vermerk (Einsicht, Ausstellungsdatum, kein einschlägiger Eintrag), nie ein Anhang; das ist technisch
  ausgeschlossen. Es gibt höchstens einen Vermerk, ein neuer bestätigter löscht den alten sofort. Löschen aller
  Vermerke 3 Monate nach Ende der Tätigkeit; wird die Person wieder Übungsleiter, entfällt es. „Nicht bestätigen“
  speichert keinen Grund (ein Freitext könnte Inhalte des Zeugnisses verraten): Die Ankündigung wird sofort gelöscht,
  das Protokoll vermerkt nur die Ablehnung, und der Übungsleiter bekommt einen festen Text mit der Bitte, die
  Abteilungsleitung anzusprechen.
- **Hooks:** `events` und `billing` kennen `compliance` nicht. `compliance.hooks` trägt sich über
  `register_team_notice` (Hinweis bei der Einteilung) und `register_submit_notice` (Hinweis beim Einreichen eines
  Abrechnungsmonats) ein. Beides sind Hinweise, keine Sperren.
- **Benachrichtigungen:** Erinnerungen laufen einmal am Tag zwischen 9 und 20 Uhr über `notify` mit Schlüssel je
  Vorlage, Person, Stand und Monat (bald ablaufend: je Frist); die Abteilungsleitung bekommt wöchentlich eine
  Sammelnachricht. Die Bestätigung einer Erklärung geht direkt per Mail (Belegcharakter, ADR 0011).
- **Aufbewahrung:** Erklärungen zur Pauschale 10 Jahre nach Ablauf des Bezugsjahres, andere Erklärungen und abgelaufene
  Nachweise 3 Jahre. Unbefristete und noch nicht geprüfte Nachweise werden 3 Jahre nach Ende der Tätigkeit gelöscht.
  Ein täglicher Job löscht danach. Mitglied löschen nimmt alles mit, wie bei den Abrechnungen; die steuerliche
  Aufbewahrung liegt beim Kassenwart. Anhänge liegen unter `uploads/nachweise/` ohne öffentliche URL, nur
  Prüfer und Einreicher sehen sie. Abgabe, Prüfung, Löschen und Vorlagenänderungen werden protokolliert (ADR 0015),
  Auskunft und Löschen laufen über `portal/privacy/services.py`.
- **Freibetrag:** Auf der Erklärungsseite steht „Bisher abgerechnet X € von Y €“ als reine Information, summiert über
  eingereichte und freigegebene Monate des Kalenderjahres, alle Rollen zusammen (pragmatisch). Y ist
  `PORTAL_TRAINER_ALLOWANCE_LIMIT` (Standard 3300). Welche Beträge zum Freibetrag zählen, klärt der Maintainer mit dem
  Kassenwart; das ist offen.
- **Einwilligungen** (Mitglied oder Erziehungsberechtigte, Papier-Erfassung, Widerruf, Hinweis in der Teilnehmerliste)
  folgen in Stufe 2.

## Konsequenzen

- Die Abteilungsleitung muss die mitgelieferten Vorlagen mit verbindlichen Texten füllen und aktivieren; vorher
  verlangt das Portal nichts.
- Der Freibetrag-Wert in der Anzeige kann von der steuerlichen Wirklichkeit abweichen, bis die Klärung vorliegt.
- Das Vier-Augen-Prinzip braucht mindestens zwei Personen mit Prüferrolle.
- Neue Verhaltensweisen einer Vorlage (neue Merkmale) brauchen eine Code-Änderung.
- Die Abgaben liegen am Mitglied; das Löschen des Mitglieds löscht auch den Nachweis der Pauschale.

## Verworfene Alternativen

- **Eine Tabelle für alle Abgaben (A)** und **drei getrennte Bereiche (C)**, siehe oben.
- **Kopie des Führungszeugnisses speichern:** unzulässig und unnötig; Einsicht und Datum genügen.
- **Harte Sperre bei fehlendem Führungszeugnis oder fehlender Erklärung:** zu starr für den Vereinsalltag; es gibt
  Hinweise.
- **Abgaben am Benutzer:** Einteilung, Abrechnung und Einwilligungen laufen über das Mitglied.
