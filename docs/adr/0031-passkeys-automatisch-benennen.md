# 0031 – Passkeys automatisch benennen

- Status: angenommen
- Datum: 2026-12-07

## Kontext

Beim Anlegen eines Passkeys mussten Benutzer vorher einen Namen eintippen; viele ließen allauths Vorschlag
„Hauptschlüssel“ stehen. In der Liste unter „Meine Passkeys“ war dann nicht zu erkennen, welcher Passkey wo liegt.
Beim Anlegen schickt der Passwortmanager eine Kennung mit (AAGUID), aus der sich der Anbieter ablesen lässt.

## Entscheidung

- **Erst anlegen, dann benennen:** „Passkey hinzufügen“ hat kein Namensfeld mehr. Nach dem Anlegen öffnet sich
  „Passkey eingerichtet“ mit dem vorgeschlagenen Namen zum Überschreiben, „Überspringen“ behält den Vorschlag. Danach
  geht es zur aufrufenden Seite zurück (z. B. zur Einrichtung nach der Einladung).
  - Umgesetzt mit `MFA_FORMS["add_webauthn"]` (`PasskeyAddForm`) und zwei Views, die allauths Views erben und unter
    denselben Pfaden und Namen vor `allauth.urls` stehen (`PasskeyAddView`, `PasskeyEditView`).
- **Vorschlag:** Name des Passwortmanagers zur AAGUID, z. B. „Apple Passwörter“, „Google Passwortmanager“,
  „1Password“. Hat der Benutzer schon einen Passkey mit dem Namen, kommt das Gerät aus dem User-Agent dazu
  („1Password (iPhone)“), sonst eine Nummer. Fehlt die AAGUID (nur Nullen) oder ist sie unbekannt: „Passkey auf
  iPhone“ bzw. „Passkey“.
- **Zuordnung lokal:** Die Namen liegen als fester Stand in `portal/accounts/passkey_providers.json`, englische
  Namen der großen Anbieter eingedeutscht. Das Portal ruft nichts ab.
  - Quelle ist die Community-Liste `passkeydeveloper/passkey-authenticator-aaguids`. Sie ist seit November 2026
    eingefroren und liefert ab Januar 2027 online nichts mehr; maßgeblich ist künftig der FIDO Convenience Metadata
    Service (C-MDS). Laut dessen Hinweisen für Websites bleibt ein lokaler Stand der Community-Liste als Rückfall
    gültig. Weil der Name nur ein Vorschlag ist, reicht er uns; neue Anbieter landen im Gerätenamen.
  - Der Name wird beim Anlegen gespeichert, nicht bei jeder Anzeige nachgeschlagen: Er gehört dem Benutzer und ist
    änderbar. Für Sicherheitsentscheidungen wird die AAGUID nicht verwendet.
- **Bestehende Passkeys:** Die Migration `accounts/0002_passkey_names` benennt einmalig nur Passkeys mit allauths
  Standardnamen („Hauptschlüssel“, „Sicherungsschlüssel“, „Schlüsselnr. N“ bzw. englisch) nach dem Passwortmanager um,
  wenn er erkannt wird. Selbst vergebene Namen bleiben.

## Konsequenzen

- Keine neue Abhängigkeit, keine Konfiguration, kein Netzwerkzugriff.
- Die Liste altert: Anbieter, die erst nach Dezember 2026 dazukommen, heißen „Passkey auf …“, bis wir den Stand
  aktualisieren (dann aus C-MDS).
- allauth-Updates, die die Add- oder Edit-View ändern, betreffen die geerbten Views; die Tests in
  `portal/accounts/tests/test_passkeys.py` decken den Ablauf ab.

## Verworfene Alternativen

- **C-MDS täglich abrufen:** neue ausgehende Verbindung und Zeitplaner-Job für einen reinen Namensvorschlag.
- **Name bei jeder Anzeige aus der AAGUID:** widerspricht dem frei wählbaren Namen.
- **Namensfeld vor dem Anlegen vorbefüllen:** Der Anbieter steht erst nach dem Anlegen fest.
