# Betrieb

Das Portal läuft als **ein Docker-Container** (`ghcr.io/tlandsberger/judo-portal`) mit einem Volume für `/data`.
Produktiv in der Homecloud (Repo `tlandsberger/homecloud`, Stack `application/judo-portal`).

## Umgebungsvariablen

| Variable | Pflicht | Beispiel / Standard | Bedeutung |
|---|---|---|---|
| `PORTAL_SECRET_KEY` | ja | `openssl rand -base64 48` | Geheimschlüssel (Sitzungen, Tokens) |
| `PORTAL_BASE_URL` | ja | `https://judo.tlandsberger.de` | Öffentliche Adresse (Links in Mails, CSRF) |
| `PORTAL_ALLOWED_HOSTS` | ja | `judo.tlandsberger.de` | erlaubte Hostnamen, kommagetrennt |
| `PORTAL_INITIAL_ADMIN_EMAIL` | beim ersten Start | `du@example.org` | wird als Administrator eingeladen, solange es keinen aktiven gibt |
| `PORTAL_EMAIL_HOST` | ja | `smtp.ionos.de` | SMTP-Server |
| `PORTAL_EMAIL_PORT` | – | `587` | |
| `PORTAL_EMAIL_USER` / `PORTAL_EMAIL_PASSWORD` | ja | Postfach-Zugang | |
| `PORTAL_EMAIL_USE_TLS` | – | `true` | STARTTLS |
| `PORTAL_EMAIL_FROM` | ja | `Wedeler TSV Judo <portal@tlandsberger.de>` | Absender |
| `PORTAL_VAPID_PUBLIC_KEY` / `PORTAL_VAPID_PRIVATE_KEY` | – | `manage.py generate_vapid_keys` | Schlüssel für Push-Benachrichtigungen; ohne sie geht alles per Mail (siehe unten) |
| `PORTAL_ASSISTANT_URL` | – | `http://judo_portal_llm:8080` | Sprachmodell für den Assistenten Uke (siehe unten); leer = aus |
| `PORTAL_ASSISTANT_TIMEOUT` | – | `90` | Sekunden, die das Portal auf eine Antwort des Modells wartet |
| `PORTAL_DATA_DIR` | – | `/data` | Datenbank, Backups und Anhänge (`uploads/`) |
| `PORTAL_TRAINER_ALLOWANCE_LIMIT` | – | `3300` | Freibetrag der Übungsleiterpauschale (€ pro Jahr); nur für die Anzeige „Bisher abgerechnet“ unter Erklärungen und Nachweise, keine Sperre |
| `PORTAL_BACKUP_HOUR` / `PORTAL_BACKUP_KEEP_DAYS` | – | `2` / `14` | nächtliches Backup |
| `PORTAL_SECURE_COOKIES` | – | `true` | nur für lokale Tests ohne HTTPS auf `false` |
| `PORTAL_TRUSTED_PROXIES` | – | private Netze | Proxys (Traefik), deren `X-Forwarded-For` als echte Client-IP gilt |
| `PORTAL_DEBUG` | – | `false` | nur Entwicklung |
| `PORTAL_VERSION` | – | aus dem Image | setzt der Release-Workflow beim Bauen; steht in der Fußzeile (Link auf die Release-Notes) |

Ohne `PORTAL_EMAIL_HOST` gehen Mails auf die Konsole (Container-Log), mit `PORTAL_EMAIL_FILE_PATH` in Dateien.

## Erster Start

1. Container mit den Variablen oben starten (in der Homecloud: Portainer-Stack anlegen).
2. Der Container migriert die Datenbank und lädt `PORTAL_INITIAL_ADMIN_EMAIL` als Administrator ein. Der Link steht
   zusätzlich im Container-Log, falls die Mail nicht ankommt.
3. Link öffnen → „Einladung annehmen“ → Passkey und/oder Passwort einrichten.
4. Unter **Benutzer** weitere Personen einladen (z. B. die Abteilungsleitung).

### Einladungen und Mail-Scanner

Mailfilter (z. B. Microsoft Safe Links) öffnen Links in einer Sandbox und klicken dort sogar Buttons. Deshalb gibt
„Einladung annehmen“ nur eine **Einrichtungs-Sitzung** (30 Minuten): Erst mit einem eingerichteten Passkey oder
Passwort gibt es Zugang, und nur für die Sitzung, die ihn eingerichtet hat. Bis dahin bleibt der Link 7 Tage gültig
und kann beliebig oft geöffnet werden. Wer keinen Passkey und kein Passwort will, wählt „Lieber per Code anmelden“.

- **Link ohne Mail:** unter Benutzer → „Nur Link erstellen“ bzw. „Link kopieren“ (erzeugt jeweils einen neuen Link).
- **Rettungsweg** ohne Oberfläche (z. B. wenn keine Mail ankommt):
  ```bash
  docker exec judo_portal python manage.py invite du@example.org --admin --no-mail   # Link wird ausgegeben
  ```
- Der erste Administrator wird beim Neustart erneut eingeladen, solange er seinen Zugang nicht eingerichtet hat und
  die alte Einladung abgelaufen ist.

## Mitglieder importieren

Unter **Mitglieder → CSV-Import** (Abteilungsleitung, Administrator). Zuerst kommt eine Vorschau, gespeichert wird erst
mit „Übernehmen“. Regeln und Hintergründe stehen in ADR 0009.

| Spalte | Pflicht | Format |
|---|---|---|
| Mitgliedsnummer | ja | Abgleich mit bestehenden Mitgliedern |
| Vorname, Nachname | ja | |
| Geburtsdatum | ja | `TT.MM.JJJJ` oder `JJJJ-MM-TT` |
| Geschlecht | | `w`, `m` oder `d` |
| Eintritt, Austritt | | Datum wie oben; wer ein Austrittsdatum in der Vergangenheit hat, gilt als ausgetreten und wird nicht neu angelegt |
| E-Mail, Telefon | | |
| Graduierung | | z. B. `5. Kyu`, `1. Dan` |
| Gewicht | | kg, z. B. `32,5` |
| Interessen | | Namen aus **Mitglieder → Interessen**, kommagetrennt, z. B. `Wettkampf, Kata`; ersetzt die bisherigen |

- Trennzeichen ist Semikolon oder Komma. Unbekannte Spalten werden ignoriert.
- Kodierung UTF-8 oder Windows/Excel (cp1252). Die Vorlage gibt es auf der Import-Seite.
- Leere Zellen überschreiben nichts.
- Mitglieder, die nicht in der Datei stehen, bleiben unverändert. Der Import löscht nie.
- Ausgetretene legt der Import nie neu an (ADR 0015); bestehende Mitglieder bekommen das Austrittsdatum.

### Zugänge für Mitglieder und Eltern

Auf der Seite des Mitglieds → **Zugang geben**:
- **Für das Mitglied selbst:** ab 14.
- **Für einen Elternteil:** bis 18. Die Verknüpfung endet automatisch mit dem 18. Geburtstag.

Was dann passiert:
- **Die Adresse hat schon einen Benutzer:** Er wird direkt verknüpft und bekommt eine kurze Mail.
- **Die Adresse ist neu:** Es geht eine Einladung raus, verknüpft wird beim Annehmen.

Einen Elternteil mit mehreren Kindern lädst du nacheinander für jedes Kind ein. Das ergibt eine einzige Einladung.

## Veranstaltungen und Termine

Unter **Veranstaltungen** (Abteilungsleitung; Übungsleiter sehen die Liste und teilen sich ein). Hintergründe in ADR 0010
und 0012.

1. Optional **Zielgruppen-Vorlagen** anlegen (Veranstaltungen → Zielgruppen-Vorlagen), zum Beispiel „U12“ mit
   „Alter bis 11“. Das Alter zählt nach Jahrgang. Die Seite zeigt sofort, wer heute passt.
2. **Veranstaltung** anlegen: Art, Ort, Zielgruppen (direkt im Formular oder aus einer Vorlage kopiert), optional
   Höchstzahl und „Gewicht bei Anmeldung erforderlich“.
   Arten und Rollen pflegst du unter Veranstaltungen → **Veranstaltungsarten** bzw. **Rollen**.
3. **Termine** gleich beim Anlegen, optional gleich mit einem Übungsleiter (Mitglied und Rolle):
   - **Einmalig:** Beginn, Ende (auch über mehrere Tage) und Anmeldezeitraum.
   - **Wiederkehrend:** Wochentage, Uhrzeit, gültig von–bis, Anmeldung X bzw. Y Stunden vorher. Je Wochentag entsteht
     ein **Zeitplan**; das Portal legt die Termine bis zu einem Jahr im Voraus an.
   - **Später festlegen:** Weitere Zeitpläne und Termine ergänzt du jederzeit auf der Veranstaltung; nach „Termin“
     trägst du die Übungsleiter am Termin ein.
   - Neue Trainingszeiten: alten Zeitplan mit „Gültig bis“ beenden, neuen anlegen.
4. **Feste Übungsleiter** je Zeitplan: Mitglied und Rolle (Trainer, Co-Trainer …); kommende Termine übernehmen sie.
   Übungsleiter brauchen dafür ein **eigenes Mitgliedsprofil** (Mitglied → Zugang geben → „… selbst“). Die Seite
   „Rollen“ nennt alle, denen es noch fehlt.
5. **Gäste:** Mit „Externe Teilnehmer zulassen“ zeigt die Veranstaltung einen **Anmeldelink** zum Teilen (z. B. an andere
   Vereine). Gäste bestätigen ihre Anmeldung per Mail; unbestätigte werden nach 24 Stunden gelöscht, alle Gastdaten
   90 Tage nach dem letzten Termin. Die Übungsleiter können Gäste auch direkt am Termin eintragen („Gast eintragen“). Hintergründe
   in ADR 0013.
6. **Ferien und Ausfälle:** auf der Veranstaltung „Termine absagen“ mit Zeitraum. Angemeldete und Übungsleiter bekommen eine
   Mail.

Für Notfälle sehen die Übungsleiter eines Termins das Telefon des Mitglieds und der Eltern. Eltern tragen ihr Telefon unter
**Meine Anmeldung** ein. Die Mails bei Absage und Nachrücken laufen über die normale Mail-Konfiguration; neue
Umgebungsvariablen gibt es nicht.

## Übungsleiterabrechnung

Unter **Abrechnung**. Hintergründe in ADR 0014.

1. **Stundensätze** (Abteilungsleitung): je Übungsleiter und abrechnungsrelevanter Rolle (Trainer, Co-Trainer …) ein
   Satz in €/Stunde mit „gültig ab“. Für eine Erhöhung trägst du einen neuen Satz ein; alte Monate bleiben, wie sie
   sind. Welche Rollen abrechnungsrelevant sind, legst du unter Veranstaltungen → Rollen fest.
2. **Übungsleiter** bestätigen nach jedem Termin ihre Stunden und reichen nach Monatsende den Monat ein. **Frist** ist
   der 5. des dritten Folgemonats (Januar bis 5. April). Erinnert werden sie am 1. eines Monats an den Vormonat und
   an den Monat, dessen Frist am 5. endet. Später Eingereichtes ist als **verspätet** markiert.
3. **Abteilungsleitung** gibt unter Abrechnung → Abrechnungen frei oder gibt mit Rückmeldung zurück. Bei verspäteten
   Abrechnungen ist „Freigeben“ die Ausnahme; sonst gibst du sie mit Begründung zurück. Die eigene Abrechnung darfst
   du selbst freigeben; geprüft wird zusätzlich in der Geschäftsstelle.
4. **Für die Geschäftsstelle:** PDF je Abrechnung (mit Unterschriftszeilen) und eine CSV je Monat mit allen
   freigegebenen Abrechnungen; beide weisen verspätete Abrechnungen aus.

## Datenschutz

Hintergründe in ADR 0015.

- **Protokoll** (Abteilungsleitung): wer wann was geändert hat, mit Filter nach Bereich, Text und Zeitraum. Am Mitglied
  stehen die letzten Änderungen. Einträge werden nach einem Jahr gelöscht.
- **Auskunftsanfrage:** Jeder lädt seine Daten selbst unter **Meine Daten → Datenauskunft (Art. 15 DSGVO)** als PDF
  herunter (auch für Kinder unter 18; maschinenlesbar zusätzlich als JSON). Für eine Anfrage per Post oder Mail: auf der
  Seite des Mitglieds **Datenauskunft (Art. 15 DSGVO)** herunterladen.
- **Eigenen Zugang löschen:** unter **Meine Anmeldung → Meinen Zugang löschen**, z. B. wenn ein Kind volljährig ist.
  Die Mitglieder bleiben erhalten und lassen sich neu einladen. Der letzte Administrator kann sich nicht löschen.
- **Benutzer löschen:** am Benutzer über **Weitere Aktionen → Benutzer löschen**. Die Mitglieder bleiben, der
  Benutzer bekommt eine Mail. Deaktivierte Benutzer ohne Mitglied und Rolle löscht das Portal nach drei Monaten von
  selbst, mit Hinweis einen Monat vorher.
- **Löschanfrage:** auf der Seite des Mitglieds **Löschen**. Die Bestätigungsseite zeigt, was verschwindet und welche
  Zugänge mitgelöscht werden.
- **Austritt:** Trag das Austrittsdatum ein (oder per CSV-Import). Am Austrittsdatum bekommen die Zugänge eine Mail,
  drei Monate danach löscht das Portal das Mitglied mit allem, auch Teilnahmen und Abrechnungen. Wer doch bleibt:
  Austrittsdatum entfernen.

| Was | Frist |
|---|---|
| Mitglieder mit allem | 3 Monate nach Austritt |
| Deaktivierte Benutzer ohne Mitglied und Rolle | 3 Monate nach dem Deaktivieren, Hinweis einen Monat vorher |
| Protokoll | 1 Jahr |
| Gäste | 90 Tage nach dem letzten Termin, unbestätigte nach 24 Stunden |
| Versandprotokoll | 90 Tage |
| Backups | Aufbewahrung von restic in der Homecloud |

## Push-Benachrichtigungen

Tägliches (Absagen, Änderungen, Nachrücken, „Anmeldung offen“, Erinnerungen) kommt als Push-Benachrichtigung aufs Handy, wenn der
Benutzer es unter **Meine Anmeldung → Benachrichtigungen** eingeschaltet hat, sonst per Mail. Einladungen,
Anmeldecodes, Sicherheitshinweise und neue Verknüpfungen gehen immer per Mail. Hintergründe stehen in ADR 0011.

**Einrichten (einmalig):**
1. Schlüssel erzeugen: `docker exec -it judo-portal python manage.py generate_vapid_keys`.
2. Beide Werte in Portainer als `PORTAL_VAPID_PUBLIC_KEY` und `PORTAL_VAPID_PRIVATE_KEY` eintragen und den Stack neu
   starten. Den privaten Schlüssel geheim halten; ein neues Paar beendet alle bestehenden Abos.

**Was du wissen solltest:**
- Der Container muss die Dienste für Push-Benachrichtigungen von Google, Apple und Mozilla per HTTPS erreichen (normaler ausgehender
  Verkehr).
- iPhone und iPad können Push-Benachrichtigungen nur, wenn das Portal zum Home-Bildschirm hinzugefügt ist (iOS ab 16.4).
- Die Erinnerungen prüft der Zeitplaner im Container alle 5 Minuten. Was rausging, steht in der technischen
  Verwaltung unter „Versandte Benachrichtigungen“ (90 Tage).

## Assistent Uke

Uke beantwortet Fragen zu Terminen und zum Portal (ADR 0028). Das Sprachmodell läuft lokal in einem eigenen Container
mit `llama.cpp`, nur im internen Docker-Netz; Fragen verlassen den NUC nicht. Produktion und Testinstanz nutzen
dasselbe Modell. Derzeit ist Uke in beiden abgeschaltet.

**Einrichten:** Im Stack (`tlandsberger/homecloud`, `application/judo-portal/`) beim Dienst `judo_portal_llm` die Zeile
`profiles` entfernen und im Portal (und/oder der Testinstanz) `PORTAL_ASSISTANT_URL=http://judo_portal_llm:8080`
setzen. Beim ersten Start lädt der Dienst das Modell
(einige GB) in sein Volume; bis dahin antwortet Uke mit „gerade nicht erreichbar“.

**Prüfen und messen:** `docker exec judo_portal python manage.py assistant_benchmark` schickt drei Beispielfragen an
das Modell und zeigt Zeit, benutzte Werkzeuge und Antwort. Über etwa 10 Sekunden je Frage: ein kleineres Modell
nehmen oder prüfen, ob die Grafik (`/dev/dri`) im Container ankommt (Log von `judo_portal_llm`: „Vulkan“).

**Abschalten:** `PORTAL_ASSISTANT_URL` leeren; der Menüpunkt verschwindet, gespeicherte Gespräche werden nach 30
Tagen wie immer gelöscht.

**Daten:** Fragen und Antworten stehen 30 Tage in der Datenbank (Datenauskunft „Gespräche mit Uke“), danach löscht
sie der nächtliche Job. Die technische Verwaltung zeigt sie nicht.

## Backup und Wiederherstellung

- Täglich um 02:00 schreibt die App `portal-JJJJ-MM-TT.sqlite3` nach `/data/backups/` (14 Tage). Das restic-Backup
  der Homecloud sichert das Volume um 02:30. Sofort-Backup: `docker exec judo_portal python manage.py backup_db`.
- Vor Migrationen: Startet ein neues Image mit offenen Datenbank-Migrationen, schreibt der Container vorher
  `portal-vor-migration-<Zeitpunkt>-<Version>.sqlite3` nach `/data/backups/` (ADR 0034). Ohne offene Migrationen
  (normaler Neustart) entsteht keins. Sobald danach ein reguläres Backup geschrieben ist (nachts oder per
  `backup_db`), lief die neue Version und das Vor-Migration-Backup wird gelöscht. Schlägt eine Migration fehl, startet
  der Container nicht; zurück geht es dann mit dem alten Image und diesem Backup (Wiederherstellen wie unten).
- Anhänge an Veranstaltungen liegen unter `/data/uploads/` (ADR 0021). Das restic-Backup sichert sie mit, das
  nächtliche SQLite-Backup nicht. Beim Wiederherstellen der Datenbank bleiben die Dateien, wie sie sind; Anhänge, die
  nach dem Backup hochgeladen wurden, liegen dann ohne Eintrag im Ordner und stören nicht.
- Nachweise (Erklärungen und Nachweise, ADR 0037) liegen unter `/data/uploads/nachweise/`, ohne öffentliche URL; das
  Portal löscht sie nach der Bestätigung oder nach den Aufbewahrungsfristen. Führungszeugnisse werden nie gespeichert.
  Das restic-Backup sichert den Ordner mit.
- Wiederherstellen:
  ```bash
  docker stop judo_portal
  # im Volume: Backup an die Stelle der Datenbank kopieren und WAL-Dateien entfernen
  cp backups/portal-2026-11-14.sqlite3 portal.sqlite3 && rm -f portal.sqlite3-wal portal.sqlite3-shm
  docker start judo_portal
  ```

## Updates und Releases

- Jeden Sonntag 23:00 entsteht automatisch ein Release, wenn es neue Commits gibt (Version, Changelog, Image).
  Manuell: GitHub → Actions → „Release“ → „Run workflow“. Ist die CI für den Commit auf `main` schon grün, übernimmt
  das Release das Ergebnis; sonst läuft sie im Release noch einmal.
- Renovate hebt danach die feste Version in der Homecloud an; Patch und Minor werden automatisch gemergt, Major nur
  nach Freigabe, Portainer deployt. Datenbank-Migrationen laufen beim Start des Containers, vorher mit Backup (siehe oben).
- Testinstanz: Nach jeder grünen CI auf `main` pusht der Workflow „Image für die Testinstanz“ das Image `:main`
  (Version `main-<Commit>`). Die Homecloud betreibt damit `https://judo-test.tlandsberger.de` mit eigenen, leeren
  Daten (Dienst `judo_portal_test` im selben Stack wie die Produktion). So lässt sich Gemergtes vor dem Sonntags-Release ausprobieren.
- Zurückrollen: Image-Tag in der Homecloud auf die Vorversion setzen. Bei neuen Migrationen vorher aus dem Backup
  wiederherstellen. Versionen vor 1.0 passen nicht zu Datenbanken ab 1.0 (ADR 0030).

### Umstieg auf 1.0 (einmalig)

Version 1.0 fasst alle Migrationen neu zusammen; bestehende Datenbanken passen nicht dazu (ADR 0030). Darum beide
Instanzen mit leerem Volume neu starten:

1. **Testinstanz**, sobald der Merge auf `main` als Image `:main` da ist: Container `judo_portal_test` stoppen und
   entfernen, Volume `judo-portal_judo_portal_test_data` löschen, Stack neu deployen.
2. **Produktion** mit dem Renovate-PR auf 1.0.0 (Major, darum Freigabe im Dependency Dashboard der Homecloud):
   vor dem Merge Container `judo_portal` stoppen und entfernen, Volume `judo-portal_judo_portal_data` löschen, dann
   mergen. Nach dem Start kommt die Einladung an `PORTAL_INITIAL_ADMIN_EMAIL`.

Ein Volume mit alten Daten erkennt man daran, dass der Container beim Start in
`events.0002_arten_und_rollen` mit `UNIQUE constraint failed: events_eventtype.name` abbricht (die Standardarten
würden doppelt angelegt). Die Daten bleiben dabei unverändert.

## Client-IP hinter dem Reverse-Proxy

Das Portal ersetzt die Verbindungsadresse (Traefik) durch die echte Quell-IP aus `X-Forwarded-For`: von rechts der
erste Eintrag, der kein vertrauenswürdiger Proxy ist (`PORTAL_TRUSTED_PROXIES`). Andere Header, etwa
`CF-Connecting-IP`, wertet es nicht aus. Die IP erscheint unter „Meine Anmeldung → Angemeldete Geräte“ und zählt für
die Sperre gegen Durchprobieren.

Der Proxy muss den Header vertrauenswürdig setzen. In der Homecloud übernimmt Traefik das `X-Forwarded-For` von
Cloudflare nur aus dem Netz `cloudflare` (`forwardedHeaders.trustedIPs` am Eingang `cloudflare`) und setzt es am
LAN-Eingang selbst, siehe README im Repo `homecloud`.

## Überwachung

- `GET /healthz` (Docker-Healthcheck im Image).
- Täglicher Live-Check in GitHub Actions, sobald die Repository-Variable `LIVE_URL` gesetzt ist.

## Einmalige Einstellungen auf GitHub

1. **Default-Branch** auf `main` stellen (Settings → General). Entwicklung über Pull Requests nach `main`.
2. **Renovate-App** für das Repo freischalten (wie in der Homecloud).
3. Nach dem ersten Release das Paket `judo-portal` unter Packages auf **public** stellen.
4. Variable **`LIVE_URL`** = `https://judo.tlandsberger.de` setzen (Settings → Secrets and variables → Actions).
