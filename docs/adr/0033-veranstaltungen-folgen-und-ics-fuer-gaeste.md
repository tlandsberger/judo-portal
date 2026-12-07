# 0033 – Veranstaltungen folgen und Kalenderdatei für externe Teilnehmer

- Status: angenommen
- Datum: 2026-12-07
- Ergänzt: [0013](0013-gaeste.md), [0032](0032-kalender-abo.md)

## Kontext

Mitglieder wollen Veranstaltungen im Blick behalten, für die sie (noch) nicht angemeldet sind, etwa einen Wettkampf,
der nicht zur Zielgruppe passt. Externe Teilnehmer haben keinen Zugang und damit kein Kalender-Abo; sie sollen ihre
Termine trotzdem bequem in den Kalender bekommen.

## Entscheidung

- **Folgen je Mitglied** (`EventFollow`, eindeutig je Mitglied und Veranstaltung): Der Stern sitzt in der Zeile des
  Mitglieds unter „Termine“ und auf der Termin-Seite, bei mehreren Kindern einer je Kind. Damit landet der Termin genau
  im Kalender-Abo dieses Mitglieds (ADR 0032), nicht doppelt in mehreren. Gefolgt wird der ganzen Veranstaltung, nicht
  einzelnen Terminen. Die URL hängt am Termin (`/termine/<termin>/folgen/<mitglied>/`), weil Mitglieder die
  Veranstaltungsseite nicht sehen.
- **Wirkung:**
  - „Für mich“ zeigt Termine gefolgter Veranstaltungen auch ohne passende Zielgruppe; Filter „Gefolgt“ zeigt nur sie.
    Die Anmelderegeln ändern sich nicht (Vorgabe bleibt Vorgabe, ADR 0019).
  - Im Kalender-Abo stehen kommende Termine ohne aktive Teilnahme als „… (unter Vorbehalt)“ mit `STATUS:TENTATIVE` und
    `TRANSP:TRANSPARENT`, abgesagte als „Abgesagt: …“. Vergangene ohne Teilnahme fehlen. Die UID ist dieselbe wie nach
    einer Anmeldung, die App ersetzt den Eintrag dann.
  - „Anmeldung offen“ und die Erinnerung vor dem Anmeldeschluss gehen auch an Gefolgte ohne passende Zielgruppe, aber
    nur, wenn sie sich selbst anmelden können (Zielgruppe als Empfehlung). Absagen und Änderungen bekommen weiter nur
    Angemeldete.
- **Kein Protokolleintrag** für den Stern: Er ist eine Vorliebe wie ein Gerät für Push-Benachrichtigungen, keine
  Änderung an Vereinsdaten. In der Auskunft steht er unter „Gefolgte Veranstaltungen“; beim Löschen von Mitglied oder
  Veranstaltung geht er per `CASCADE` mit.
- **Kalenderdatei für externe Teilnehmer** (`calendar.guest_ics`, Anhang `termine.ics`, `METHOD:PUBLISH` ohne
  Kalendername, damit sie sich in den vorhandenen Kalender einfügt):
  - Mail „Angemeldet“ nach der Bestätigung (neu: bisher bekam nur ein von Übungsleitern eingetragener Gast sie) mit
    allen aktiven Terminen.
  - Neue Mail bei einem weiteren Termin über die Gastseite, bei Nachrücken, Absage und Änderung, jeweils mit dem
    aktuellen Stand dieses Termins.
  - „Bitte bestätigen“ ohne Anhang, der Platz ist dann noch nicht sicher.
  - UID `termin-<termin>-gast-<gast>` bleibt gleich, so ersetzen Apple Kalender und Outlook den Eintrag. Link ist die
    persönliche Seite des Gastes, nicht die Termin-Seite (dafür bräuchte er einen Zugang).

## Konsequenzen

- Google Kalender übernimmt Änderungen aus Mail-Anhängen nicht immer; die Mail weist darauf hin.
- Externe Teilnehmer bekommen eine Mail mehr (nach der Bestätigung).

## Verworfene Alternativen

- **Folgen je Benutzer:** ein Stern je Veranstaltung, aber unklar, in welchem Kalender-Abo der Termin landet; bei
  mehreren abonnierten Kindern stünde er doppelt.
- **Echte Kalender-Einladungen (`METHOD:REQUEST`):** würden Zu- und Absagen per Mail ans Portal erwarten, die es nicht
  verarbeitet.
- **Kalender-Abo für Gäste:** mehr Aufwand (eigener Schlüssel, Ablauf), für meist einzelne Termine nicht nötig.
