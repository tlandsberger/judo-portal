# 0030 – Version 1.0 mit neuer Datenbank

- Status: angenommen
- Datum: 2026-12-02

## Kontext

Vor dem Start mit den ersten Testbenutzern wird das Portal einmal komplett zurückgesetzt: Produktion und
Testinstanz beginnen mit leeren Volumes. Bis dahin sind je App bis zu 13 Migrationen entstanden, darunter
Datenmigrationen für längst umgebaute Strukturen (Teilnahme mit Rollen, Zielgruppen je Veranstaltung, entfernte
Benutzerrolle), dazu Weiterleitungen alter Adressen und Tests für diese Migrationen. Für eine neue Datenbank sind sie
nur Ballast.

## Entscheidung

- **Migrationen neu:** Jede App startet mit einer `0001_initial`, die direkt das heutige Schema anlegt. Die
  Standard-Veranstaltungsarten und Teilnahme-Rollen legt `events/0002_arten_und_rollen` an, mit denselben Werten wie
  bisher. Schema und Standarddaten sind nachweislich gleich (Vergleich einer frisch migrierten Datenbank alt/neu:
  Tabellen, Spalten, Fremdschlüssel, Indizes, Inhalte).
- **Altlasten entfernt:** die Weiterleitungen `/stunden/`, `/einsaetze/` und `termine/<id>/nicht-dabei/` sowie die
  Tests der alten Datenmigrationen.
- **Version 1.0.0:** Weil bestehende Datenbanken nicht mehr passen, ist das ein Breaking Change. Ab 1.0 gilt wieder
  die Regel: abwärtskompatibel bauen, Migrationen nur noch ergänzen.

## Konsequenzen

- ➕ Kleines, lesbares Migrationsverzeichnis; neue Datenbanken entstehen schnell und ohne Umwege über alte Strukturen.
- ➕ Weniger Code ohne Nutzen.
- ➖ Einmalig beide Volumes löschen (Ablauf in `docs/betrieb.md`). Eine Datenbank von vor 1.0 lässt sich mit 1.0
  nicht weiterverwenden; ein Wechsel zurück auf 0.x braucht ein Backup von vor dem Umstieg.

## Verworfene Alternativen

- **`squashmigrations` mit `replaces`:** hält alte Datenbanken lauffähig, aber die alten Migrationen und
  Datenmigrationen müssten bleiben, bis alle Datenbanken umgestellt sind. Ohne Daten, die erhalten bleiben müssen,
  unnötig.
