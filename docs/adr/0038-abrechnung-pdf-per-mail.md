# 0038 – Abrechnung: PDF per Mail und ZIP je Monat

- Status: angenommen
- Datum: 2026-12-22

## Kontext

Übungsleiter brauchen den Tätigkeitsnachweis ihrer freigegebenen Abrechnung (ADR 0014), bisher nur als Download im
Portal. Die Abteilungsleitung gibt der Geschäftsstelle je Monat alle PDFs weiter und musste jedes einzeln laden.
Tägliches geht nach ADR 0011 über `notify` (Push-Benachrichtigung, sonst Mail); `notify` kennt keine Anhänge.

## Entscheidung

- **Bei jeder Freigabe geht direkt eine Mail mit dem PDF** an den eigenen Benutzer des Übungsleiters
  (`billing.notices.decided`), nach dem Commit, mit den Mail-Vorlagen der Benachrichtigungen
  (`notifications.services.send_mail` hat dafür optionale Anhänge). Nach Reklamation und erneuter Freigabe geht das
  korrigierte PDF raus. Mitglieder ohne Benutzer bekommen nichts.
- **Die Benachrichtigung zur Freigabe geht dann nur noch als Push-Benachrichtigung** (`notify(..., mail_fallback=False)`),
  und nur an Benutzer mit Push-Benachrichtigungen. So kommt keine zweite Mail an.
- **Scheitert der Versand,** bleibt die Freigabe bestehen; der Fehler wird geloggt und die Benachrichtigung geht wie
  bisher über `notify`, notfalls als Mail ohne Anhang.
- **ZIP je Monat** für Abteilungsleitung und Admin (`billing.export.month_zip`): CSV und PDFs aller freigegebenen
  Abrechnungen, im Speicher gebaut. Gleiche Dateinamen bekommen eine Nummer. Ohne Freigabe im Monat: 404.
  CSV-Erzeugung, Dateinamen und ZIP liegen in `portal/billing/export.py`; CSV-Spalten und URLs bleiben gleich.

## Konsequenzen

- Ausnahme zu ADR 0011: eine Fach-App verschickt eine tägliche Mail selbst, weil sie einen Anhang braucht.
- Das PDF wird bei der Freigabe einmal mehr erzeugt; das ist bei einer Seite je Rolle vernachlässigbar.

## Verworfene Alternativen

- Benachrichtigung unverändert plus zusätzliche Mail mit PDF: Mail-Nutzer bekämen zwei Mails.
- Nur ein Link ins Portal: verfehlt den Zweck, den Nachweis ohne Anmeldung zu haben.
