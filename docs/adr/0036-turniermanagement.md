# 0036 – Turniermanagement

- Status: angenommen
- Datum: 2026-12-11

## Kontext

Der Verein richtet gelegentlich Judo-Turniere aus, offizielle in DJB-Klassen und kleine, bei denen er alters- und
gewichtsnahe Gruppen bildet. Bisher läuft das mit Papier oder Fremdsoftware. Das Portal soll den Turniertag tragen:
Wettkämpfer übernehmen, wiegen, Gruppen bilden, auslosen, Kampfplan auf Matten, Ergebnisse und Platzierungen. Der
Kern ist ein guter Vorschlag für die Gruppenbildung. Der Maintainer will dabei **keine harten Grenzen**: Alle Werte
sind Einstellungen für den Vorschlag, am Ende entscheidet die Turnierleitung. Fachliche Grundlage:
`docs/superpowers/specs/2026-12-11-turniermanagement-design.md`.

Dieses ADR hält die technischen Entscheidungen der Ausbaustufe 1 fest (Vorbereitung, Wiegen, Gruppen, Auslosung,
Kampfplan, Ergebnisse von Hand). Kampftisch mit Scoreboard, Hallenmodus ohne Internet, Turnierpaket,
Zuschauer-Ansicht und die Datenschutz-Regeln für Ergebnisse folgen in späteren Stufen.

## Entscheidung

### Eigene App mit Schnappschüssen

- `portal/tournament` ist eine eigene App. **Nur `source.py` importiert `portal.events` und `portal.members`**
  (Termin, Teilnahmen, Geschlechter, Graduierungen, Rolle für „Veranstaltungen verwalten“). Ein Test
  (`test_only_source_knows_portal_apps`) erzwingt das. So lässt sich die App später herauslösen.
- **Schnappschüsse statt Fremdschlüssel:** Das Turnier hält Termin (`occurrence_id`, kein Fremdschlüssel), Titel und
  Tag. Wettkämpfer sind Kopien von Name, Verein, Jahrgang, Geschlecht, Graduierung und gemeldetem Gewicht. Ergebnisse
  bleiben erhalten, auch wenn ein Mitglied oder Gast gelöscht wird, und spätere Regeln (Anonymisieren, Löschen) sind
  ohne Umbau möglich.
- **Ein Turnier gehört zu genau einem Termin** (ein Turniertag). Angelegt wird es am Termin über „Weitere
  Aktionen“. Recht dafür haben Abteilungsleitung und Administrator (`MANAGE_EVENTS`); die Ergebnisseite sehen
  zusätzlich die Übungsleiter (Teilnahme mit Team-Rolle) dieses Termins, andere Übungsleiter nicht. Mitglieder und Eltern sehen ihren Platz auf der Seite des Mitglieds.
- Altersklassen (Kampfzeit, Golden Score, Haltezeiten, Hinweise) und Gewichtsklassen sind Daten je Turnier. Die Art
  („Offizielle Klassen“ oder „Gruppen bilden“) gilt je Altersklasse. Änderungen an Einteilung und Ergebnissen stehen
  im Turnierprotokoll.

### Gruppenbildung als gewichtete Kostenfunktion

- Der Vorschlag minimiert die Summe der Kosten aller Gruppen. Es gibt **keine harten Grenzen**: Jeder Zielwert
  (Zielgröße, Gewichtsabstand in Prozent vom Leichtesten, Altersspanne in Jahrgängen, Graduierungsabstand) ist nur
  eine Vorliebe. Wer nicht passt, landet in der besten Gruppe oder in einer Einzelgruppe, je nachdem, was weniger
  kostet.
- Überschreitung kostet bei Gewicht und Alter **quadratisch**, bei der Graduierung **linear** (der Maintainer: Kyu darf
  weiter auseinanderliegen). Voreinstellungen: Zielgröße 4, Gewicht 15 %, Alter 2 Jahrgänge, Graduierung 3 Stufen,
  Gewichtung Gewicht 3, Alter 2, Graduierung 0,5.
- Gewicht wird in Einheiten `WEIGHT_UNIT_PCT = 2,5` Prozentpunkten über dem Ziel gezählt. Damit kostet ein Paar ab
  etwa **18 % Abstand** mehr als eine Einzelgruppe (Beispiel aus der Fachvorgabe: „nächste Gruppe +18 %“ wird
  Einzelgruppe). Mit 5 läge die Grenze erst bei etwa 21,5 %.
- Geschlechter bleiben getrennt, es sei denn, gemischt ist deutlich besser (Aufschlag, Voreinstellung 20). Wettkämpfer
  mit Geschlecht „d“ oder ohne Angabe sind offen und passen in beide Gruppen.
- Nach dem ersten Lauf verbessert ein lokales Verfahren das Ergebnis: Gruppen werden mit ihren Nachbarn
  zusammengelegt und neu aufgeteilt (Merge und Re-Split), solange es billiger wird.
- **Deterministisch:** Gleiche Daten ergeben denselben Vorschlag. Die Kosten je Gruppe werden zwischengespeichert.
  Zielwert aus der Fachvorgabe: 200 Wettkämpfer in unter 2 Sekunden; zwei Tests prüfen das (auch ein dichtes Feld).
- Die Turnierleitung bedient den Vorschlag von Hand: ziehen, festhalten, teilen, zusammenlegen. Festgehaltene Gruppen
  und Gruppen mit ausgelosten Kämpfen bleiben bei einem neuen Vorschlag unverändert. Überschreitungen sind
  markiert. Eine Einzelgruppe bekommt Freundschaftskämpfe vorgeschlagen; sie zählen nicht für die Wertung.

### Kampfsysteme

- Nach Gruppengröße, die Schwellen sind einstellbar, das System je Gruppe umstellbar: **Pool** bis 5 (jeder gegen
  jeden, Berger-Tabelle, Reihenfolge mit möglichst viel Pause), **vorgepooltes K.-o.** bis 8 (zwei Pools, Halbfinale
  über Kreuz, Finale), **Doppel-K.-o.** ab 9.
- **Vorgepooltes K.-o. hat keinen Kampf um Platz 3:** Beide Halbfinal-Verlierer sind Dritte. Ein ausgefallener
  Pool-Zweiter bekommt deshalb trotzdem Platz 3.
- **Doppel-K.-o.:** Hauptrunde auf die nächste Zweierpotenz, Freilose so, dass nie zwei aufeinandertreffen.
  **Trostrunde über Kreuz** statt der schlichten Zuordnung „obere Hälfte nach `rep_b`“: Die Verlierer je Hauptrunde
  kommen abwechselnd auf `rep_a` und `rep_b`. Grund: Der Maintainer wollte in der Trostrunde keine Wiederholung
  früherer Begegnungen. Bis 16 Wettkämpfer gibt es so nie eine Wiederholung. Ab 32 tauscht das System gleiche Farben
  offener Kämpfe derselben Trostrunden-Runde; gelingt das nicht, trägt der Kampf den Hinweis „Wiederholung“. Dieser
  Tausch kann **bereite, noch nicht gekämpfte Kämpfe** umbesetzen. Das ist eine Abweichung von einem möglichen
  DJB-Standardablauf.
- **Kampf um Platz 3** wird dynamisch gepaart: Standard ist der Sieger der Trostrunde A gegen den Halbfinal-Verlierer
  oben, B gegen den unten. Wiederholt das eine Begegnung, die andere Paarung aber nicht, wird getauscht, sonst
  Hinweis „Wiederholung“. Plätze: 1, 2, 3, 3, 5, 5, 7, 7.
- Im Pool zu viert lassen sich zwei direkt aufeinanderfolgende Kämpfe nicht vermeiden (Berger). Bei den Pools zu 9 und
  10 gibt es je eine solche Stelle.
- **Auslosung** in zwei Modi, je Turnier einstellbar und je Gruppe umstellbar: „zufällig“ und „Vereine trennen“. Der
  Startwert (Seed) wird mit der Gruppe gespeichert; die Auslosung ist reproduzierbar. Neu auslosen und die Auslosung
  zurücknehmen geht, solange es kein Ergebnis gibt.
- **Gleichstand:** Reihung nach Siegen, Punkten aus gewonnenen Kämpfen, direktem Vergleich. Bleibt ein Gleichstand,
  markiert das Portal „Stichkampf nötig“. Der Stichkampf wird **außerhalb des Systems** ausgetragen, die
  Turnierleitung legt die Reihung von Hand fest (`Group.manual_ranking`, nur innerhalb gleichstehender Blöcke).
  Grund: Ein Mensch entscheidet, nicht die Software.

### Ergebnisse von Hand und Ausfälle

- Ergebnisse trägt die Turnierleitung von Hand ein (Sieger, Wertung: Ippon, Waza-ari, Entscheidung, Hansoku-make,
  Fusen-gachi, Kiken; im Freundschaftskampf auch Unentschieden). Der K.-o. rückt weiter, neu bereite Kämpfe werden an
  das Ende der Matte gehängt, damit die Nummern am Tisch stabil bleiben. Ein Ergebnis lässt sich korrigieren, solange
  kein Folgekampf entschieden ist.
- **Ausfälle** (nicht erschienen, ausgeschieden) werden zu Fusen-gachi bzw. Kiken für offene Kämpfe. In Stufe 1 sind
  sie **nicht zurücknehmbar**. Nach der Auslosung darf nur die Turnierleitung das, nach Bestätigung. Fehler werden
  über die Korrektur der Kämpfe behoben.
- Der Kampfplan verteilt Gruppen nach Dauer auf die Matten. Die Reihenfolge je Matte hält die Mindestpause ein. Gewählt
  wird die Gruppe mit den meisten offenen Kämpfen, dann die zuletzt gewählte. Die reine Regel „Gruppe am Stück“
  verletzte die Mindestpause, Gruppen werden dadurch etwas weniger am Stück fertig.
- Die Zahl der Matten steht am Turnier (Voreinstellung 2) und ist in Stufe 1 nur in der technischen Verwaltung
  änderbar.

### Geräte koppeln

- Helfer brauchen keinen Benutzer. Die Turnierleitung legt je Aufgabe ein Gerät an (Stufe 1: Waage; später Matte und
  Anzeige). Es bekommt einen **QR-Code** und einen **Einmalcode**.
- **QR-Code:** Der Aufruf per GET zeigt nur eine Bestätigung, **gekoppelt wird erst per POST** („Jetzt koppeln“).
  Vorschauen von Messengern und Scanner koppeln so nichts (wie bei ADR 0002).
- **Einmalcode:** 6 Zeichen aus 31 (ohne 0/O und 1/I/L), also 31^6 Möglichkeiten, **10 Minuten** gültig, **einmal**
  nutzbar, eingegeben auf der Seite „Gerät koppeln“. Es gibt **keine Ratenbegrenzung**: Der Raum ist groß, die
  Gültigkeit kurz, und der Code gilt nur für ein einzelnes, gerade angezeigtes Gerät. Offene Codes sind unter allen
  noch einlösbaren eindeutig.
- Danach hält das Gerät ein **Cookie**. Es gilt nur für die Aufgabe und das Turnier und endet mit dem Ende des
  Turniertags (mindestens sechs Stunden ab dem Koppeln, damit ein spät gekoppeltes Gerät benutzbar bleibt). Die
  Turnierleitung kann es jederzeit **entziehen**.

### Ergebnisse und Datenschutz

- Ergebnisse bleiben **unbefristet** am Turnier. Regeln zu Aufbewahrung, Löschen und Auskunft für Ergebnisse
  **vertagt der Maintainer** auf eine spätere Stufe; bis dahin nehmen `portal.privacy` (Auskunft, Löschen) und das
  Löschen von Mitgliedern Wettkämpfer nicht mit. Die Schnappschüsse machen eine spätere Regelung ohne Umbau
  möglich.
- Das Mitglied zeigt seine Plätze über `tournament.services.placements_for_member` auf der Seite des Mitglieds
  (Abschnitt „Turniere“). Der Excel-Export der Ergebnisse enthält personenbezogene Daten; er ist Turnierleitung und
  den Übungsleitern des Termins vorbehalten und wird auch im Protokoll des Portals (Bereich Veranstaltungen)
  festgehalten. Das Mitglied sieht nur fertige Gruppen; eine Einzelgruppe zählt als kampflos Platz 1.

### DJB-Werte

Altersklassen, Kampfzeiten, Golden Score, Haltezeiten, Gewichtsklassen (`classes.py`, `DJB_TEMPLATE`) und der Ablauf
des Doppel-K.-o. mit Trostrunde (`systems.py`) stammen **aus Wissen**, nicht aus den aktuellen DJB-Quellen: Die
Seiten des DJB waren bei der Umsetzung nicht erreichbar. **Vor dem ersten Turnier prüfen:** die Vorlage in
`portal/tournament/classes.py` (insbesondere die Gewichtsklassen der U18 weiblich) und die Abläufe in
`portal/tournament/systems.py` (Trostrunde, Kampf um Platz 3, Wertung im Pool) gegen die aktuelle
DJB-Wettkampfordnung und die Jugendregeln. Die Werte sind je Turnier bearbeitbar, eine Korrektur braucht kein Update.

## Konsequenzen

- Turniere laufen in Stufe 1 online im Portal. Fällt in der Halle das Internet aus, stockt es. Der Hallenmodus
  (`PORTAL_MODE=hall`) folgt in **Stufe 3**.
- Das Turnier ist von Mitgliedern und Terminen entkoppelt. Ändert sich ein Mitglied, ändert sich das Turnier nicht;
  neue Anmeldungen am Termin holt „Übernehmen“ nach.
- Die Abweichung bei der gekreuzten Trostrunde kann von einer strengen DJB-Auslegung abweichen und gehört zur Prüfung
  vor dem ersten Turnier.
- Ausfälle sind in Stufe 1 endgültig. Das verhindert Fehler im K.-o. mit schon besetzten Folgekämpfen, kostet aber
  eine Korrektur über die Kämpfe.
- Ein Gleichstand bedeutet Handarbeit: Der Stichkampf läuft außerhalb des Systems.
- Ergebnisse (personenbezogen) liegen unbefristet, bis die Datenschutz-Regeln dafür beschlossen sind.
- Neue Datenbanktabellen: Das Modul ist abwärtskompatibel, es gibt keine Änderung an bestehenden Tabellen. Neue
  Umgebungsvariablen gibt es nicht, in der Homecloud ist nichts nachzuziehen.

## Verworfene Alternativen

- **Eigenes Projekt für das Turnier:** doppelte Pflege von Design, CI, Tests und Renovate bei einem Ein-Personen-Projekt.
- **Fremdschlüssel auf Termin, Mitglied und Gast:** Die App wäre nicht mehr abspaltbar, und ein Löschen würde
  Ergebnisse mitnehmen.
- **Harte Grenzen für Gewicht, Alter und Graduierung:** Sie machen Einzelne „unlösbar“; der Maintainer wollte, dass
  der Mensch entscheidet.
- **Quadratische Kosten für die Graduierung:** Kyu darf nach dem Maintainer weiter auseinanderliegen.
- **`WEIGHT_UNIT_PCT` 5:** Einzelgruppen erst ab etwa 21,5 % Abstand, das widersprach dem Beispiel der Fachvorgabe.
- **Trostrunde „obere Hälfte nach `rep_b`“:** Rematches in der Trostrunde schon ab 8 Kämpfern.
- **Stichkampf als Kampf im System:** mehr Aufwand ohne klaren Nutzen; die Turnierleitung entscheidet ohnehin.
- **Kopplung per GET beim QR-Aufruf:** Scanner und Link-Vorschauen würden Geräte koppeln.
- **Ratenbegrenzung für den Einmalcode:** zusätzlicher Zustand bei 31^6 Codes und 10 Minuten Gültigkeit, kein
  erkennbarer Nutzen.
- **Zurücknehmen von Ausfällen in Stufe 1:** Es müsste bereits besetzte Folgekämpfe wieder öffnen.
