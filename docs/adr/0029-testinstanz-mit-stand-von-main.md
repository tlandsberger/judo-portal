# 0029 – Testinstanz mit dem Stand von main

- Status: angenommen
- Datum: 2026-12-02

## Kontext

Images entstehen bisher nur beim wöchentlichen Release. Gemergte Änderungen lassen sich deshalb erst in der Produktion
ausprobieren. Gewünscht ist eine zweite Instanz in der Homecloud, auf der neue Stände vorher laufen.

## Entscheidung

- **Image `:main`:** Ein eigener Workflow („Image für die Testinstanz“) startet nach jeder grünen CI auf `main`
  (`workflow_run`) und pusht `ghcr.io/tlandsberger/judo-portal:main` sowie `:main-<Commit>`. Die Version lautet
  `main-<Commit>`; der Fuß der Seite verlinkt dann auf den Commit statt auf Release-Notes.
- **Eigener Workflow statt eines Schritts in der CI:** Die CI läuft auch als `workflow_call` im Release und für PRs.
  Dort soll sie keine Schreibrechte auf Pakete brauchen.
- **Betrieb:** Dienst `judo_portal_test` im bestehenden Stack der Homecloud (`application/judo-portal/`) unter
  `judo-test.tlandsberger.de`. Bewusst als weitgehend kopierter Dienst statt einer per Variablen gesteuerten zweiten
  Instanz derselben Datei: etwas Doppelung, dafür alles in einer Datei und ohne Sonderregeln für Renovate. Er hat eigene, leere Daten,
  verschickt echte Mails mit dem Absendernamen „Wedeler TSV Judo (Test)“ und hat
  Push-Benachrichtigungen mit dem Schlüsselpaar der Produktion (Abos gelten je Domain); Uke ist wie in der Produktion
  derzeit aus. Extern liegt er hinter der Cloudflare-Access-Wildcard.
- `:latest` und die Versionsnummern bleiben dem Release vorbehalten. Die Produktion steht auf einer festen Version,
  die Renovate anhebt (statt `:latest`), damit Updates in der Git-Historie der Homecloud nachvollziehbar sind.

## Konsequenzen

- ➕ Gemergtes ist wenige Minuten nach der CI testbar, ohne Code-Änderung am Portal.
- ➕ Keine Kopie echter Mitgliederdaten (Datenschutz).
- ➖ Ein weiterer Build je Merge; durch den Build-Cache der CI dauert er nur kurz.
- ➖ Mails der Testinstanz gehen an echte Adressen. Darum Testdaten nur mit eigenen Adressen anlegen.

## Verworfene Alternativen

- **Image je PR:** mehr Images in GHCR und Auswahl über Variablen in Portainer. Für den Bedarf zu aufwendig.
- **Kopie der Produktionsdaten:** realistischer, aber echte Personendaten lägen doppelt vor, und die Testinstanz könnte
  Mails an Mitglieder schicken.
