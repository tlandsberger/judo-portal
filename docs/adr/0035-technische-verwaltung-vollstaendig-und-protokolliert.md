# 0035 – Technische Verwaltung: jedes Modell, protokolliert

- Status: angenommen
- Datum: 2026-12-07

## Kontext

Die technische Verwaltung (Django-Admin unter `/technik/`, nur für Administratoren, ADR 0002) enthielt nur die Modelle
der ersten Ausbaustufen. Spätere Modelle (Gäste, Anhänge, Ferien und Feiertage, Kalender-Abos, Gespräche mit Uke …)
fehlten, weil niemand daran dachte. Außerdem speichert der Admin an den Services vorbei: Änderungen dort landeten
nicht im Änderungsprotokoll (ADR 0015).

## Entscheidung

- **Jedes Modell des Portals ist erreichbar**, eigenständig oder als Unterliste eines anderen. Ein Test
  (`portal/core/tests/test_admin.py`) schlägt fehl, wenn ein neues Modell fehlt; bewusste Ausnahmen stehen dort mit
  Grund in `NOT_IN_ADMIN` (derzeit keine).
- **Alles leitet von `PortalAdmin` ab** (`portal/core/admin.py`), auch das prüft der Test. Die Basisklasse schreibt bei
  jedem Anlegen, Ändern und Löschen, auch in Unterlisten, einen Eintrag im Bereich „Technische Verwaltung“ mit den
  geänderten Feldern und dem Bezug auf Mitglied, Benutzer oder Gast. So finden Auskunft und Löschen ihn wie jeden
  anderen Eintrag. Unterlisten ohne eigenen Bezug (z. B. Zeilen einer Abrechnung) erben den des übergeordneten
  Datensatzes. Dateiinhalte kommen nicht ins Protokoll.
- **Geheimnisse** (`secret_fields`: Tokens von Einladung, Mail-Änderung, Gäste-Link, Gast und Kalender-Abo,
  Geräte-Fingerabdruck, Schlüssel der Push-Benachrichtigungen) erscheinen nicht im Formular, nur gekürzt, und nie im
  Protokoll.
- **Löschen** wird ebenfalls protokolliert, Löschen in der Liste läuft in einer Transaktion. Mitglieder und Benutzer
  löscht der Admin über den Datenschutz-Dienst (`delete_member`, `delete_user`): mit verknüpften Daten, verwaisten
  Benutzern und ihren Protokolleinträgen, wie beim Löschen im Portal.
- **Nur lesen:** das Protokoll selbst (auch nicht löschen, das macht nach einem Jahr `audit.cleanup`), versendete
  Benachrichtigungen und Gespräche mit Uke (die sind ohnehin Teil der Auskunft).
- **Kein Anlegen** dort, wo ein Datensatz nur im Portal sinnvoll entsteht: Gäste (Einwilligung, Token), Anhänge (Prüfung
  von Typ und Größe), Kalender-Abos, Geräte, Mail-Änderungen, Push-Abos.

## Konsequenzen

- Der Admin umgeht weiterhin die Fachlogik: keine Benachrichtigungen, keine Sperre eingereichter Abrechnungsmonate,
  kein Nachrücken von der Warteliste. Er ist für Korrekturen im Notfall; das steht auch auf seiner Startseite.
- Neue Modelle brauchen eine Zeile Registrierung, sonst wird die CI rot.
- Modelle von Bibliotheken (allauth, Django-Gruppen) bleiben, wie sie sind.

## Verworfene Alternativen

- **Signale an allen Modellen statt am Admin:** erfassen auch Services, die schon ausdrücklich protokollieren, und
  wissen nicht, wer handelt. Im Admin ist der Benutzer bekannt.
- **Admin nur für ausgewählte Modelle:** führte genau zu den Lücken, die der Anlass waren.
