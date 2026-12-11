# Turniermanagement – Konzept

- Stand: 2026-12-11, zur Freigabe
- Herkunft: Gespräch mit dem Maintainer; mit „(Vorschlag)“ markierte Punkte hat Claude ergänzt

## 1. Worum es geht

Der Verein richtet gelegentlich Judo-Turniere aus und will sie im Portal planen und durchführen, statt mit
Fremdsoftware oder Papier. Zwei Arten kommen vor:

- **Offizielle Turniere** in festen Alters- und Gewichtsklassen nach DJB.
- **Kleine Turniere**, bei denen der Verein alters- und gewichtsnahe Gruppen bildet und dabei das Leistungsniveau
  (Kyu-Grad) etwas mitberücksichtigt. Hier soll die Software **elegant bei der Gruppenbildung helfen** – das ist der
  Kern des Mehrwerts.

Am Turniertag ist das Internet in der Halle oft unzuverlässig. **Die Geräte in der Halle müssen untereinander
zusammenarbeiten, ohne auf das Internet angewiesen zu sein.**

### Ablauf am Turniertag (vom Maintainer)

- Ein **Organisationsrechner im Regieraum** steuert das ganze Turnier.
- An der **Waage** trägt jemand per Smartphone die Wiegeergebnisse ein.
- An den **Kampftischen** werden die Kämpfe geführt und die Ergebnisse eingetragen; im Idealfall mit einem
  **Judo-Scoreboard**.
- Später (eigene Ausbaustufe): **Zuschauer** sehen den Turnierverlauf, z. B. wann die nächsten Kämpfe ihrer Kinder
  sind.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**

- Turnierplan zu einem Termin: Teilnehmer übernehmen, wiegen, Gruppen bilden, Kampfsysteme festlegen, Kampfplan auf
  Matten verteilen, Kämpfe durchführen, Platzierungen und Ergebnisliste.
- Beide Turnierarten (offizielle Klassen und gebildete Gruppen), auch gemischt in einem Turnier je Altersklasse
  (Vorschlag).
- Ein guter, nachvollziehbarer Vorschlag für die Gruppenbildung, den man von Hand anpasst.
- Freundschaftskämpfe einplanen, die nicht in die Wertung gehen.
- Scoreboard am Kampftisch mit Anzeige fürs Publikum.
- Vollständig nutzbar ohne Internet in der Halle.

**Nicht-Ziele (vorerst)**

- Sammelanmeldung durch andere Vereine – Anmeldung wird später gesondert betrachtet. Bis dahin gilt die bestehende
  Teilnahme am Termin (Mitglieder und externe Teilnehmer, ADR 0013).
- Zuschauer-Ansicht – eigene, spätere Ausbaustufe (siehe Abschnitt 10).
- Meldung von Ergebnissen an Verbände, Ranglisten, Kata-Wettbewerbe, Mannschaftsturniere.
- Die Software entscheidet keine Kampfrichter-Fragen (z. B. ob eine Technik verboten war).

**Anti-Ziele (wäre ein Fehlschlag, selbst wenn es technisch funktioniert)**

- Die Halle hängt am Internet: fällt es aus, stockt das Turnier.
- **Harte Grenzen**, die einen Vorschlag oder eine Einteilung verhindern. Alle Werte sind Einstellungen für den
  Vorschlag; am Ende entscheidet der Mensch (ausdrücklich vom Maintainer).
- Das Scoreboard bleibt stehen oder verliert den Kampfstand, weil das WLAN kurz weg ist.
- Personenbezogene Daten aller Mitglieder liegen auf dem Hallenrechner.

## 3. Rahmenbedingungen

- Bestehendes Portal: Django, SQLite, Tailwind/DaisyUI, CSP ohne Inline-Skripte, WCAG AA, deutsche Oberfläche in
  Du-Form, Regeln aus `CLAUDE.md`. Alles abwärtskompatibel.
- Teilnahmen hängen am **Termin** (`Occurrence`); Mitglieder haben Geburtsdatum, Geschlecht, Gewicht, Graduierung
  (`Grade`, Kyu/Dan); externe Teilnehmer (`Guest`) Jahrgang, Geschlecht, Gewicht, Graduierung, Verein.
- Produktion in der Homecloud hinter Cloudflare; der Hallenrechner ist davon unabhängig.

## 4. Gewählte Lösung und verworfene Wege

### 4.1 Halle ohne Internet

| Weg | Bewertung |
|---|---|
| **A) Hallen-Server** auf dem Organisationsrechner (oder Mini-PC daneben) mit eigenem WLAN-Router; alle Geräte im Browser gegen diesen Server | **Gewählt.** Einziger Weg, bei dem die Geräte ohne Internet sicher denselben Stand sehen. Kostet einmalige Einrichtung (Docker, Router). |
| B) Alle Geräte direkt an der Homecloud, jedes puffert offline | Verworfen: bei Ausfall sehen sich die Geräte nicht; Ergebnisse erreichen den Organisationsrechner nicht, nächste Kämpfe lassen sich nicht freigeben. |
| C) Nur Browser, Geräte direkt verbunden (WebRTC) | Verworfen: Kopplung per QR-Code fehleranfällig, sehr aufwendig. |

Folge: Ein Service Worker ist für den Betrieb **nicht nötig** – der Server steht in der Halle. Robust gegen kurze
WLAN-Aussetzer werden die Geräte, indem die geöffnete Seite ihren Stand selbst hält (Abschnitt 8).

### 4.2 Eine Codebasis oder zwei Projekte

Gewählt (mit dem Maintainer): **eine Codebasis mit klarer Grenze.**

- Eigene App `portal/tournament`. Sie kennt die anderen Apps nur über ein **festes Austauschformat**
  („Turnierpaket“, Abschnitt 7), nicht über Fremdschlüssel. Damit ließe sie sich später ohne Umbau herauslösen.
- **Hallenmodus** `PORTAL_MODE=hall`: nur Turnier und Hallen-Anmeldung aktiv; Mitglieder, Abrechnung, Mails,
  Push-Benachrichtigungen und nächtliche Jobs aus; eigene lokale Datenbank.
- **Ein Image** für beides; der Hallenmodus wird per Umgebungsvariable gewählt (Maintainer: passt, solange es später
  leicht abspaltbar bleibt). Ein eigenes Image wäre bei Bedarf ein kleiner Schritt (zweites Ziel im Dockerfile).
- Verworfen: ein eigenes Projekt (doppelte Pflege von Design, CI, Tests, Renovate bei einem Ein-Personen-Projekt);
  Turnier ohne klare Grenze in die bestehenden Apps einbauen (nicht mehr abspaltbar).

## 5. Fachliches

### 5.1 Turnier und Termin

- Ein Turnier gehört zu genau einem **Termin** (ein Turniertag). Ein mehrtägiges Turnier hat je Tag einen Termin und
  damit je Tag einen Turnierplan.
- **Nachmeldungen und Korrekturen** sind jederzeit möglich, auch in der Halle (Maintainer): Wettkämpfer am
  Organisationsrechner hinzufügen (Name, Verein, Jahrgang, Geschlecht, Kyu, Gewicht), Daten korrigieren, als „nicht
  erschienen“ markieren. Beim Zurückspielen schlägt das Portal für Nachgemeldete eine Zuordnung zu einem Mitglied oder
  externen Teilnehmer vor (Name, Jahrgang, Verein); ohne Zuordnung stehen sie nur in der Ergebnisliste (Vorschlag).
- Teilnehmer sind die Teilnahmen des Termins mit Status „angemeldet“ (Mitglieder und externe Teilnehmer, ohne
  Übungsleiter-Rollen). Beim Anlegen bzw. Übernehmen werden sie als **Wettkämpfer** in das Turnier kopiert
  (Schnappschuss: Name, Verein, Jahrgang, Geschlecht, Kyu/Dan, gemeldetes Gewicht). Spätere Anmeldungen lassen sich
  nachziehen (Vorschlag).
- Im Portal (online) wird das Turnier angelegt und vorbereitet; in der Halle läuft es auf dem Hallen-Server.

### 5.2 Altersklassen, Gewichtsklassen, Regeln

- **Altersklassen** als Daten mit Vorlagen nach den DJB-Jugendregeln (U9 … U18, Erwachsene), je Klasse:
  Jahrgänge (relativ zum Turnierjahr), Kampfzeit, Golden Score (Dauer/unbegrenzt), Osaekomi-Zeiten für Ippon und
  Waza-ari, Hinweise zu verbotenen Techniken (Text, nur Anzeige).
- **Gewichtsklassen** je Altersklasse und Geschlecht als Daten mit DJB-Vorlage.
- Die genauen Werte entnimmt der Umsetzer der **aktuellen DJB-Wettkampfordnung und den Jugendregeln** (2026 wird
  überarbeitet). Alles ist je Turnier bearbeitbar; eine Regeländerung braucht kein Software-Update.

### 5.3 Wiegen

- Am Smartphone an der Waage: Wettkämpfer suchen (Name, Verein), Gewicht eintragen, fertig. Optional „nicht
  erschienen“.
- Gewogenes Gewicht ersetzt das gemeldete. Bei offiziellen Turnieren: Hinweis, wenn das Gewicht nicht zur gemeldeten
  Klasse passt, mit Umsetzen per Klick (Vorschlag).
- Der Organisationsrechner sieht live, wer gewogen ist.

### 5.4 Gruppenbildung

**Offizielle Turniere:** Einteilung nach Altersklasse, Geschlecht und Gewichtsklasse – vollautomatisch, von Hand
änderbar.

**Kleine Turniere – Vorschlag statt Grenzen** (Maintainer: nirgendwo harte Grenzen):

- Grundlage: Jahrgang, Gewicht (gewogen, sonst gemeldet), Kyu-Grad, Geschlecht.
- **Einstellungen je Turnier** (Voreinstellung in Klammern):
  - Zielgröße einer Gruppe (4, sinnvoll 3–5) (Vorschlag)
  - Gewichtsabstand, gemessen am Leichtesten der Gruppe (Ziel bis 15 %; DJB-Klassen liegen bei etwa 8–12 %)
  - Altersabstand (Ziel bis 2 Jahrgänge)
  - Kyu-Abstand (wenig gewichtet; der Verein berücksichtigt das sonst selbst)
  - Geschlecht getrennt (stark gewichtet; gemischt nur, wenn deutlich besser)
  - Gewichtung der Merkmale untereinander (Gewicht hoch, Alter mittel, Kyu niedrig)
- Der Vorschlag minimiert eine **Kostenfunktion**: jede Überschreitung eines Zielwerts kostet, stärker je weiter
  darüber; Abweichung von der Zielgröße kostet; gemischtes Geschlecht kostet viel. Niemand bleibt „unlösbar“ übrig –
  wer nicht passt, landet in der besten Gruppe oder in einer **Einzelgruppe**, je nachdem, was weniger kostet.
- **Einzelgruppe:** Ist der Abstand zu allen anderen deutlich zu groß, schlägt die Software eine eigene Gruppe vor
  (kampflos Platz 1) und dazu **Freundschaftskämpfe** (5.6).
- **Bedienung am Organisationsrechner:** Gruppen als Karten mit Spannweite (Jahrgänge, kg und %, Kyu), Kämpfer per
  Ziehen verschieben, Gruppen teilen und zusammenlegen, Gruppe „festhalten“ (bleibt bei neuem Vorschlag unverändert).
  Überschreitungen sind markiert und aktualisieren sich sofort. Neuer Vorschlag jederzeit, z. B. nach dem Wiegen –
  nur für nicht festgehaltene Gruppen.

```
Gruppe 7 · Jungen · 2015–2016 · 31,2–34,8 kg (11 %) · 7.–5. Kyu        [festhalten]
  Ben M. (2015, 34,8 kg, 5. Kyu)      Leon K. (2016, 31,2 kg, 7. Kyu)
  Tim S. (2015, 33,0 kg, 6. Kyu)      Noah B. (2016, 32,4 kg, 6. Kyu)

Gruppe 8 · Jungen · 2014 · 41,5 kg · 4. Kyu · Einzelgruppe
  Finn R. – nächste Gruppe +18 % Gewicht · Freundschaftskämpfe: Ben M., Tim S. [übernehmen]
```

- Algorithmus: dem Umsetzer überlassen (z. B. Sortieren nach Geschlecht/Alter/Gewicht, zusammenhängende Abschnitte
  per dynamischer Programmierung, danach lokale Verbesserung durch Tauschen). Muss bei ~200 Kämpfern auf dem
  Organisationsrechner in unter 2 Sekunden laufen und bei gleichen Daten dasselbe Ergebnis liefern.

### 5.5 Kampfsysteme

Nach Gruppengröße, Schwellen einstellbar, je Gruppe von Hand umstellbar:

| Teilnehmer | System |
|---|---|
| 2–5 | Jeder gegen jeden (Pool) |
| 6–8 | Zwei Pools vorweg, danach K.-o. über Kreuz (Halbfinale, Finale) |
| ab 9 | Doppel-K.-o. mit Trostrunde |

- Wertung im Pool (Siege, Unterwertungen, direkter Vergleich) und Ablauf des Doppel-K.-o. mit Trostrunde nach DJB-WKO;
  der Umsetzer recherchiert die genauen Regeln (Platz 3 doppelt usw.).
- **Doppelte Begegnungen vermeiden** (Maintainer): Im Doppel-K.-o. werden Verlierer so in die Trostrunde gesetzt,
  dass sie dort möglichst nicht erneut auf einen früheren Gegner treffen (Verlierer der oberen Hälfte in die
  Trostrunde der unteren und umgekehrt, wie im DJB-System üblich; wo das nicht reicht, Tausch gleichwertiger
  Positionen). Lässt sich eine Wiederholung nicht vermeiden, zeigt der Kampfplan sie an. Gleiches im vorgepoolten
  K.-o.: Halbfinale über Kreuz, damit Pool-Gegner frühestens im Finale wieder aufeinandertreffen.
- **Auslosung mit zwei Modi** je Turnier, für einzelne Gruppen umstellbar (Maintainer):
  - **Zufällig:** völlig zufällige Setzung.
  - **Vereine trennen:** Kämpfer desselben Vereins treffen möglichst spät aufeinander (erste Runde getrennt, möglichst
    verschiedene Hälften; im Pool ohne Wirkung auf die Paarungen, nur auf die Reihenfolge, Vorschlag).
  - In beiden Modi: neu auslosen und von Hand ändern, solange die Gruppe noch nicht gekämpft hat; die Auslosung wird
    gespeichert und ist nachvollziehbar (Vorschlag).
- Gruppe mit 2 Kämpfern: Pool mit einem oder mehreren Kämpfen (best of 3, einstellbar, Vorschlag).

### 5.6 Freundschaftskämpfe

- In jeder Gruppe anlegbar, auch gegen Kämpfer anderer Gruppen.
- Laufen am Kampftisch und auf dem Scoreboard wie normale Kämpfe, zählen aber **nicht** für Platzierung und Wertung;
  im Kampfplan als „Freundschaftskampf“ gekennzeichnet.
- Die Software schlägt passende Gegner vor (nächstliegend nach der Kostenfunktion) und achtet darauf, dass niemand zu
  viele Kämpfe bekommt.

### 5.7 Kampfplan und Matten

- Anzahl Matten je Turnier. Gruppen werden Matten zugeordnet (automatisch nach Dauer ausgeglichen, von Hand
  änderbar).
- Reihenfolge je Matte so, dass niemand zwei Kämpfe direkt hintereinander hat (Mindestpause einstellbar) und Gruppen
  möglichst am Stück fertig werden (Vorschlag).
- Kämpfe des K.-o. werden freigegeben, sobald beide Kämpfer feststehen.
- Organisationsrechner sieht je Matte: laufender Kampf, nächste Kämpfe, Verzug.

### 5.8 Kampftisch und Scoreboard

- **Bedienung** (Tablet/Laptop am Kampftisch): aktueller Kampf der Matte, Namen weiß/blau, Uhr starten/stoppen,
  Ippon, Waza-ari, Shido (3. Shido = Hansoku-make), Hansoku-make direkt, Osaekomi mit eigener Uhr und automatischer
  Wertung nach den Zeiten der Altersklasse, Golden Score, Rückgängig, Ergebnis bestätigen. Kampfzeit und Regeln aus
  der Altersklasse; Hinweise zu verbotenen Techniken eingeblendet.
- **Anzeige fürs Publikum:** eigene Seite je Matte (großer Bildschirm per HDMI am Tisch-Laptop oder zweites Gerät),
  zeigt Stand, Zeit, Namen, Verein; danach den nächsten Kampf.
- Ergebnis: Sieger, Wertung (Ippon, Waza-ari, Shido, Hansoku-make, Kiken, Fusen-gachi), Kampfdauer.
- Bewusst nicht: Videobeweis, Kampfrichter-Zeichen erkennen.

### 5.9 Ergebnisse

- Platzierungen je Gruppe, Ergebnisliste je Turnier (Bildschirm, Druck/PDF), Export Excel wie bei Teilnehmerlisten
  (Vorschlag: Urkundendaten als Excel für Serienbrief).
- Nach dem Turnier zurück ins Portal: **vollständige Ergebnisse unbefristet** (Wettkämpfer-Schnappschüsse, Gruppen,
  Kämpfe, Platzierungen) am Turnier des Termins (Maintainer). Sichtbar für Abteilungsleitung und Übungsleiter; Eltern
  sehen den Platz ihres Kindes auf dessen Seite (Vorschlag).
- **Datenschutz-Regeln für Ergebnisse (Aufbewahrung, Löschen, Auskunft) folgen gesondert** (Maintainer). Bis dahin
  bleiben Ergebnisse auch erhalten, wenn ein Mitglied oder externer Teilnehmer gelöscht wird; das Turnier hält
  Schnappschüsse statt Fremdschlüssel, damit spätere Regeln (Anonymisieren, Löschen) ohne Umbau möglich sind.

## 6. Rollen und Rechte

- **Im Portal (online):** Turnier anlegen und vorbereiten darf die Abteilungsleitung (wie Veranstaltungen verwalten).
- **Turnierleitung:** online ein Benutzer mit Rolle Abteilungsleitung; in der Halle lokale Anmeldung am
  Organisationsrechner (Passwort wird beim Holen des Turniers gesetzt, Vorschlag). Kein Zugriff auf Portal-Benutzer
  in der Halle.
- **Geräte koppeln per QR-Code oder Einmalcode – online und in der Halle gleich** (Maintainer). Helfer brauchen keinen Benutzer.
  - Die Turnierleitung erzeugt je Aufgabe einen QR-Code (Waage, Matte 1 … n, Anzeige). **Daneben steht ein kurzer
    Einmalcode zum Abtippen** für Geräte ohne Kamera, z. B. Notebooks (Maintainer). Eingabe auf einer festen Seite
    „Gerät koppeln“; der Code gilt einmal und nur kurz (z. B. 10 Minuten), ohne verwechselbare Zeichen wie beim
    Schnellzugang (ADR 0020) (Vorschlag). Das Gerät bekommt einen
    Zugang nur für diese Aufgabe in diesem Turnier: Waage wiegt, Matte führt die Kämpfe dieser Matte, Anzeige liest.
  - Online gilt die Kopplung nur bis zum Ende des Turniertags und ist jederzeit entziehbar; der Code ist lang und
    zufällig, die Zugriffe sind auf die Turnierseiten der Aufgabe beschränkt (Vorschlag).
  - Die Kopplung gehört deshalb schon in Ausbaustufe 1 (Waage) bzw. 2 (Kampftische).
- Änderungen an Einteilung und Ergebnissen werden protokolliert (wer, wann, was) – lokal im Turnier; beim
  Zurückspielen ins Portal-Protokoll übernommen (Vorschlag).

## 7. Hallenmodus und Austausch

- **Turnierpaket:** versioniertes JSON mit Turnier, Einstellungen, Alters-/Gewichtsklassen, Wettkämpfern
  (Schnappschuss, nur Turnierteilnehmer), Gruppen, Kampfplan, Ergebnissen. Gleiches Format hin und zurück.
- **Holen und Zurückspielen:**
  - online: Der Hallen-Server holt das Paket mit einem **Turnier-Token** (in der Turnierverwaltung im Portal erzeugt,
    nur für dieses Turnier, befristet) und spielt Ergebnisse damit zurück;
  - ohne Internet: Paket als Datei herunterladen/hochladen (USB-Stick) – beide Richtungen.
- Wer ist führend: Nach dem Holen gilt der Stand in der Halle; das Portal zeigt das Turnier als „in der Halle“ und
  sperrt dort die Bearbeitung des Turniers, bis Ergebnisse zurück sind (Vorschlag; Entsperren von Hand möglich). Die
  Anmeldung zum Termin bleibt offen; spätere Anmeldungen erscheinen in der Halle nicht automatisch, sondern werden dort
  nachgemeldet.
- **Daten auf dem Hallen-Server:** nur die der Turnierteilnehmer. Nach dem Zurückspielen lässt sich das Turnier dort
  auf Knopfdruck löschen (Hinweis darauf).
- Das Turnier kann auch **ganz im Portal online** laufen (gleiche Oberfläche), z. B. bei einem kleinen Vereinsturnier
  mit gutem Netz. Der Hallenmodus ist für unsichere Netze.

## 8. Technik in der Halle

- **Gerät:** Organisationsrechner mit Docker (Windows/Mac/Linux) oder ein vereinseigener Mini-PC; dazu ein
  WLAN-Router. Anleitung im Betriebshandbuch (`docs/betrieb.md`, neuer Abschnitt „Turnier in der Halle“), möglichst
  ein `docker compose up` (Vorschlag: vorkonfigurierter Mini-PC als empfohlene Variante).
- **Adresse:** Die Geräte öffnen eine lokale Adresse (z. B. per QR-Code vom Organisationsrechner). HTTPS ist im
  lokalen Netz nicht erforderlich, solange keine Funktion einen sicheren Kontext braucht; ob ein Zertifikat sinnvoll
  ist, entscheidet der Umsetzer.
- **Live-Aktualisierung:** Organisationsrechner, Anzeigen und Kampftische sehen Änderungen ohne Neuladen (Server-Sent
  Events oder kurzes Polling – Umsetzer entscheidet; kein externer Dienst).
- **Robustheit:** Die Kampftisch-Seite hält den laufenden Kampf im Browser (lokaler Speicher) und läuft ohne Server
  weiter; Ereignisse werden nachgereicht, sobald die Verbindung zurück ist (idempotent, mit Zeitstempel). Gleiches
  für Wiegeergebnisse. Neuladen der Seite stellt den Stand wieder her.
- SQLite genügt (wenige Schreiber, kleine Datenmengen).

## 9. Ausbaustufen

Jede Stufe ist für sich nutzbar und kommt als eigener PR (bzw. mehrere):

1. **Turnierplanung im Portal:** Turnier am Termin, Alters- und Gewichtsklassen mit DJB-Vorlagen, Wettkämpfer
   übernehmen, Nachmeldungen, Geräte koppeln per QR-Code, Wiegen (online), Gruppenbildung beider Arten mit Vorschlag und Ziehen, Freundschaftskämpfe,
   Kampfsysteme, Kampfplan, Ergebnisse von Hand eintragen, Platzierungen, Ergebnisliste. Schon online nutzbar.
2. **Kampftisch und Scoreboard:** Bedienung und Anzeige, Ergebnisse direkt vom Tisch, Live-Aktualisierung.
3. **Hallenmodus:** `PORTAL_MODE=hall`, Turnierpaket (Token und Datei), Zuordnung Nachgemeldeter beim
   Zurückspielen, Robustheit bei Aussetzern, Anleitung.
4. **Zuschauer** (später): öffentliche Ansicht im Hallen-WLAN – nächste Kämpfe je Kämpfer/Verein, Ergebnisse; online
   im Portal nach dem Zurückspielen.
5. **Anmeldung durch Vereine** (später, gesondert zu planen).
6. **Datenschutz für Ergebnisse** (später, gesondert zu planen).

## 10. Dem Umsetzer überlassen

- Algorithmus der Gruppenbildung im Rahmen von 5.4.
- Genaue DJB-Werte (Klassen, Zeiten, Wertungs- und Platzierungsregeln) aus aktueller WKO/Jugendregeln.
- Live-Technik (SSE/Polling), Speicherung der Kampfereignisse, Form des Turnierpakets.
- Aufteilung der Ausbaustufen in PRs, ADRs (mindestens: Turniermanagement und Hallenmodus), Hilfe-Kapitel „Turnier“.
