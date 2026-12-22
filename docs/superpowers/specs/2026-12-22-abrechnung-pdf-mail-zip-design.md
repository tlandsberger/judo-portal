# Abrechnung: PDF per Mail und ZIP je Monat – Entwurf (kurz)

## Warum

Weniger Papierweg: Übungsleiter haben ihren Tätigkeitsnachweis ohne Anmeldung im Postfach, die Abteilungsleitung
gibt der Geschäftsstelle einen Monat als eine Datei statt vieler PDFs.

## Ziele

- Bei jeder Freigabe einer Abrechnung bekommt der eigene Benutzer des Übungsleiters direkt eine Mail mit dem PDF im
  Anhang (Betreff „Freigegeben: Abrechnung <Monat>“, kurzer Text, Link zum Monat).
- Die Mail ersetzt die bisherige Benachrichtigungs-Mail zur Freigabe; Push-Benachrichtigungen gehen wie bisher raus.
- Nach Reklamation und erneuter Freigabe geht das korrigierte PDF raus.
- Abteilungsleitung und Admin laden je Monat eine ZIP mit allen PDFs der freigegebenen Abrechnungen (gewohnte
  Dateinamen) und der CSV des Monats herunter, im Bereich „Für die Geschäftsstelle“ neben dem CSV-Knopf.

## Nicht-Ziele

- Keine Mail an Mitglieder ohne Benutzer, keine Kopie an die Geschäftsstelle.
- Keine PDFs für nicht freigegebene Abrechnungen in der ZIP.

## Randbedingungen

- Versand erst nach dem Commit; scheitert er, bleibt die Freigabe bestehen.
- Keine Migration, keine neue Umgebungsvariable.
- Mail mit Anhang ist eine Ausnahme zu „Tägliches über `notify`“ (ADR 0011) und wird als ADR 0038 festgehalten.

## Ansätze

1. **Direkte Mail mit Anhang, Benachrichtigung nur noch als Push-Benachrichtigung** (gewählt): ein Anlass, eine
   Mail; Push-Nutzer bekommen zusätzlich den Hinweis aufs Handy.
2. Benachrichtigung unverändert und zusätzlich Mail mit PDF: Mail-Nutzer bekämen zwei Mails.
3. Nur einen Link ins Portal verschicken: verfehlt den Zweck (Nachweis ohne Anmeldung).

## Dem Umsetzer überlassen

Aufbau der ZIP (im Speicher, `zipfile`), Mail-Templates, Aufteilung CSV-Erzeugung für View und ZIP.
