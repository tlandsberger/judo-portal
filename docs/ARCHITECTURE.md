# Architektur – Wedeler TSV Judo

## Ziele

| Leitlinie | Umsetzung |
|---|---|
| **Erweiterbarkeit** | Eine Django-App pro Fachbereich, gemeinsame Rollen und Bausteine; neue Features docken an, ohne Bestehendes umzubauen |
| **Benutzerfreundlichkeit** | Handy zuerst, als App installierbar, hell/dunkel, barrierefrei (WCAG AA), Anmeldung ohne Passwortzwang (Passkey oder Code per Mail), Texte per Du |
| **Wartungsarm** | Wenige Abhängigkeiten, ein Container, SQLite statt Datenbankserver, Anmeldung eingebaut statt eigener Identity-Provider, automatische Updates, Tests und Releases |

## Überblick

```
Browser / installierte App (PWA)
        │ HTTPS
        ▼
Cloudflare-Tunnel ─▶ Traefik (TLS) ─▶ judo-portal (Docker)
                                      ├─ Gunicorn + Django (Seiten, Anmeldung, statische Dateien)
                                      ├─ Zeitplaner (Backup 02:00, Aufräumen, alle 5 Min. Erinnerungen)
                                      └─ /data: portal.sqlite3, backups/
                                      ──▶ judo-portal-llm (llama.cpp, nur intern): Sprachmodell für Uke (ADR 0028)
                                      ──▶ IONOS-SMTP (Einladungen, Anmeldecodes, Sicherheitshinweise, Ersatz für Push-Benachrichtigungen)
                                      ──▶ Dienste für Push-Benachrichtigungen (Google, Apple, Mozilla)
```

- **Ein Container** für das Portal, ein Volume. Keine weitere Infrastruktur (kein Datenbank-Container, kein Keycloak).
  Nur der optionale Assistent Uke braucht einen zweiten Container für das Sprachmodell (ADR 0028).
- **Seiten werden auf dem Server gerendert** (Django-Templates, Tailwind CSS mit DaisyUI). htmx ergänzt Teil-Aktualisierungen, wo
  es der Bedienung hilft.

## Module

| App | Inhalt |
|---|---|
| `portal.core` | App-Rahmen, Startseite, Bausteine, PWA (Manifest, Service Worker), Healthcheck, Backup, Zeitplaner, Änderungsprotokoll |
| `portal.accounts` | Benutzer, Rollen, Einladungen, Benutzerverwaltung, Anpassungen an allauth |
| `portal.members` | Mitglieder, CSV-Import, Verknüpfungen Benutzer ↔ Mitglied (m:n), „Meine Daten“ (ADR 0009) |
| `portal.events` | Veranstaltungen, Arten, Zeitpläne, Termine, Zielgruppen und Vorlagen, Teilnahme mit Rollen und Warteliste, Gäste, Schnellzugang per Code, Anhänge, Excel-Export (ADR 0010, 0012, 0013, 0019, 0020, 0021) |
| `portal.notifications` | Push-Benachrichtigungen je Gerät mit Mail als Ersatz, Aktionsknöpfe (ADR 0011) |
| `portal.privacy` | Auskunft, Löschen auf Wunsch und nach Austritt, Seite „Protokoll“ (ADR 0015) |
| `portal.help` | Hilfe im Portal: Kapitel je Rolle, Kontexthilfe, Screenshots aus Playwright (ADR 0016) |
| `portal.assistant` | KI-Assistent Uke: Chat, Werkzeuge mit den Rechten des Benutzers, Verlauf 30 Tage (ADR 0028) |
| `portal.billing` | Übungsleiterabrechnung: Stundensätze, Monatsabrechnung, Freigabe, PDF (auch per Mail), CSV und ZIP (ADR 0014, 0038) |
| `portal.compliance` | Erklärungen und Nachweise für Übungsleiter: Vorlagen mit Textversionen, Abgaben, Prüfung, Führungszeugnis-Vermerk, Erinnerungen, Aufbewahrung (ADR 0037) |
| `portal.tournament` | Turniermanagement (Stufe 1): Turnier je Termin mit Schnappschüssen der Wettkämpfer, Klassen mit DJB-Vorlage, Wiegen, Gruppenbildung als Kostenfunktion, Kampfsysteme (Pool, vorgepooltes K.-o., Doppel-K.-o.), Kampfplan auf Matten, Ergebnisse und Excel, Geräte koppeln per QR-Code oder Einmalcode. Kennt `portal.events` und `portal.members` nur über `source.py` (ADR 0036) |

Texte von allauth (und anderen Paketen) in Du-Form und mit unseren Begriffen kommen aus eigenen Übersetzungen in
`portal/locale/` (`LOCALE_PATHS`); allauth selbst bleibt unverändert.

## Rollen und Rechte

| Rolle | Zweck |
|---|---|
| Übungsleiter (`trainer`) | Übernimmt über das eigene Mitgliedsprofil Übungsleiter-Rollen (Trainer, Co-Trainer, Prüfer, Betreuer), teilt sich ein; sieht Teilnehmer nur bei eigenen Terminen (ADR 0012) |
| Abteilungsleiter (`department_head`) | Verwaltet Benutzer (einladen, Rollen außer Administrator), Mitglieder, Zugänge, Veranstaltungen, Zielgruppen-Vorlagen, Arten und Rollen |
| Administrator (`admin`) | Technische Rolle: alles, inkl. technischer Verwaltung (Django-Admin unter `/technik/`) |

Mitglieder und Eltern sind keine Rolle: Ein Mitglied wird mit seinem eigenen Benutzer verknüpft („selbst“), Eltern
mit den Kindern (bis zu deren 18. Geburtstag). Was ein Benutzer
sieht, ergibt sich aus Rollen und Verknüpfungen; geprüft wird immer auf dem Server (`portal/members/services.py`). Feste Rollen statt Django-Gruppen: ADR 0022.
Unter „Meine Daten“ pflegen Mitglieder und Eltern Kontakt- und Judo-Daten sowie Interessen selbst. Unter „Termine“
sehen sie je Mitglied die passenden Termine (Zielgruppen) und melden an oder ab.

## Anmeldung

- Zugänge entstehen nur per **Einladung** (Mail mit Link, 7 Tage gültig). Den ersten Administrator lädt
  `PORTAL_INITIAL_ADMIN_EMAIL` beim Start ein.
- Anmeldewege, frei kombinierbar: **Passkey** (synchronisiert über iCloud/Google/Microsoft, an fremden Geräten per
  QR-Code), **Passwort** (Argon2, mind. 10 Zeichen), **Anmeldecode per E-Mail** (auch für „Passwort vergessen“).
- Sitzungen liegen in der Datenbank, der Browser hält nur die Sitzungs-ID (HttpOnly, Secure, SameSite). „Angemeldet
  bleiben“: 30 Tage ab letzter Nutzung. Schutz gegen Durchprobieren über allauth-Ratelimits.
- „Meine Anmeldung“ zeigt Passkeys, Passwort und angemeldete Geräte (andere Geräte abmelden).

## Erscheinungsbild

Design System „Wedeler TSV Judo“: Farben (`vereinsgruen` als Leitfarbe), Logos, Vereins-Piktogramme. Tailwind CSS mit
DaisyUI-Komponenten im Standard, nur die Farben als eigene Themes `wtsv-light`/`wtsv-dark` (`portal/assets/app.css`,
ADR 0008). Seitennavigation am Desktop fest, am Handy ausklappbar. Systemschrift. Hell als Standard, dunkel nach
Geräteeinstellung oder Umschalter.

## Sicherheit und Datenschutz

- Content Security Policy ohne Inline-Skripte, keine externen Quellen (keine CDNs, keine fremden Schriften).
- HSTS, `X-Frame-Options: DENY`, sichere Cookies, CSRF-Schutz.
- Datensparsamkeit: keine Adressen, keine Bank- oder Passdaten, Graduierung nur aktuell ohne Historie; Eltern sind
  verknüpfte Benutzer statt Kontaktdaten am Kind (ADR 0009).
- Push-Benachrichtigungen sind Ende-zu-Ende-verschlüsselt und knapp gehalten. Sicherheitsrelevantes (Passwort, Passkey, neues
  Gerät) meldet das Portal immer per Mail (ADR 0011).
- Der Assistent Uke nutzt ein lokales Sprachmodell; es sieht nur Ergebnisse von Werkzeugen, die mit den Rechten des
  Benutzers laufen. Ändern geht nur nach Bestätigung im Portal (ADR 0028).
- Änderungsprotokoll (1 Jahr), Auskunft der eigenen Daten unter „Meine Daten“, Löschung 3 Monate nach Austritt oder
  auf Wunsch, deaktivierte Benutzer ohne Mitglied und Rolle 3 Monate nach dem Deaktivieren (ADR 0015).

## Qualität und Wartung

- **CI** bei jedem Push: Conventional Commits, ruff, mypy, Migrationen, pytest, Image-Bau, Smoke-Test,
  E2E (Playwright) mit axe-Barrierefreiheitsprüfung und Screenshot-Vergleich (hell/dunkel, Desktop/Handy).
- **Renovate** aktualisiert Python-, npm-, Docker- und Action-Versionen; Patch/Minor werden automatisch gemergt,
  wenn alle Tests grün sind.
- **Release** jeden Sonntag 23 Uhr, wenn es neue Commits gibt: Version aus den Commits, Tag, GitHub-Release mit
  Changelog, Image `ghcr.io/tlandsberger/judo-portal`. Renovate in der Homecloud zieht die neue Version nach, Portainer
  deployt.
- **Live-Check** täglich gegen die Produktivseite.

## Roadmap

| # | Schritt | Status |
|---|---|---|
| 1 | Fundament: Anmeldung, Rollen, Einladungen, Design, CI/CD, Betrieb | ✅ |
| 2 | Mitgliederverwaltung inkl. CSV-Import und Zugängen für Mitglieder/Eltern | ✅ |
| 3 | Veranstaltungen und Termine mit Zielgruppen, Anmeldung und Teilnahme mit Rollen | ✅ |
| 4 | Übungsleiterabrechnung | ✅ |
| 5 | Datenschutz-Funktionen (Änderungsprotokoll, Export, Löschung) | ✅ |
