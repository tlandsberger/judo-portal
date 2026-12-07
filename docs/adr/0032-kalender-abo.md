# 0032 – Kalender-Abo je Mitglied

- Status: angenommen
- Datum: 2026-12-07
- Ergänzt: [0012](0012-teilnahme-mit-rollen.md), [0015](0015-datenschutz.md)

## Kontext

Mitglieder und Eltern wollen ihre Termine in der eigenen Kalender-App sehen, ohne sie abzutippen. Kalender-Apps
abonnieren dafür eine ICS-Datei über einen Link und fragen sie in ihrem eigenen Takt ab (Apple stündlich bis täglich,
Google alle paar Stunden). Ein Login ist dabei nicht möglich, der Link selbst muss der Zugang sein.

Zwei Eigenschaften der Kalender-Apps bestimmen den Zuschnitt:

- Ein Abo-Link ist immer genau ein Kalender. Unterkalender in einer Datei gibt es nicht.
- Abonnierte Kalender gehören zum Konto des Benutzers. iCloud-Familienfreigabe und Google teilen sie nicht mit.

## Entscheidung

- **Ein Abo je Benutzer und eigenem Mitglied** (`CalendarFeed`, eindeutig je `user` und `member`). Eltern sehen
  „Meine Termine“ und „Termine von Mia“ als getrennte Kalender, mit eigener Farbe und einzeln ausblendbar. Ein Kalender
  lässt sich weitergeben, z. B. an die Großeltern, ohne die Termine der übrigen Familie preiszugeben.
- **Eigener Schlüssel je Benutzer:** `secrets.token_urlsafe(32)` im Pfad `/kalender/<schlüssel>.ics`. Erzeugt ein
  Elternteil seinen Link neu, bleibt der Link des anderen Elternteils gültig. Neu erzeugen wird protokolliert
  (`calendar_feed_renew`); einzelne Abrufe nicht, die Seite zeigt nur „Zuletzt abgerufen“, höchstens stündlich
  geschrieben.
- **Prüfung bei jedem Abruf:** Der Link liefert nur, solange der Benutzer aktiv ist und das Mitglied für ihn ein eigenes
  ist (`members.effective_links`: eigenes Profil, Kinder unter 18). Mit dem 18. Geburtstag oder dem Lösen einer
  Verknüpfung endet das Abo sofort mit 404, ohne dass ein Job aufräumen muss.
- **Inhalt** (`portal/events/calendar.py`):
  - Teilnahmen des Mitglieds mit Status angemeldet oder Warteliste, deren Termin in den letzten 180 Tagen endete
    oder noch kommt.
  - Titel ist der Veranstaltungsname, bei Übungsleitern mit Rolle („Training (Co-Trainer)“), bei Warteliste mit
    „(Warteliste)“.
  - Abgesagte Termine stehen als „Abgesagt: …“ mit `STATUS:CANCELLED` darin, abgemeldete fallen heraus.
  - Ort, Link zum Termin, Hinweis am Termin und „Abmelden bis …“.
  - Keine Daten anderer Personen.
  - Zeiten in UTC. Die UID ist je Termin und Mitglied gleich, auch über Benutzer hinweg.
  - `REFRESH-INTERVAL` und `X-PUBLISHED-TTL` schlagen eine Stunde vor.
- **Ort in der Oberfläche:** unter „Termine“, Menü „Weitere Aktionen“ → „Kalender abonnieren“, für alle Benutzer mit
  eigenen Mitgliedern. Die Links entstehen beim ersten Aufruf der Seite.
  - Dort gibt es je Kalender einen `webcal://`-Knopf (Apple), den `https`-Link zum Kopieren (Google, Outlook) und
    „Neuen Link erzeugen“ mit Rückfrage.
- **Hinweis** auf der Seite Termine, bis der Benutzer ein Abo abgerufen oder „Nicht mehr anzeigen“ gewählt hat.
  Gemerkt wird das am Benutzer (`CalendarHint`), also auf allen Geräten.
- **Datenschutz:** Abos und Hinweis stehen in der Auskunft (ohne Schlüssel). Beim Löschen von Benutzer oder Mitglied
  gehen sie per `CASCADE` mit.

## Konsequenzen

- Kein Login für Abrufe: Wer den Link kennt, sieht die Termine eines Mitglieds. Der Schlüssel hat 256 Bit. Die Seite
  weist darauf hin, und neu erzeugen macht einen weitergegebenen Link wertlos.
- Änderungen erscheinen erst, wenn die Kalender-App wieder abruft. Das Portal kann das nicht beschleunigen.
- Keine neue Umgebungsvariable. Die Links bauen auf `PORTAL_BASE_URL` auf.

## Verworfene Alternativen

- **Ein Kalender je Benutzer mit allen Kindern:** einfacher, aber ohne getrennte Farben. Weitergeben gäbe alle Termine
  der Familie preis. Ein Sammelkalender kann später als zusätzlicher Link dazukommen.
- **Ein Link je Mitglied für alle Eltern:** Neu erzeugen durch einen Elternteil würde das Abo des anderen brechen.
- **Unterkalender in einer Datei:** Kalender-Apps unterstützen das nicht.
