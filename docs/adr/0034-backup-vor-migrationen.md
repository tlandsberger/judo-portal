# 0034 – Backup vor Migrationen

- Status: angenommen
- Datum: 2026-12-07

## Kontext

Der Container spielt beim Start die Django-Migrationen ein (`docker-entrypoint.sh`). Bisher gab es nur das nächtliche
Backup um 02:00. Ging ein Update mit Migration tagsüber schief oder sollte auf das alte Image zurück, wäre nur der
Stand der letzten Nacht geblieben. Migrationen laufen nur vorwärts; ein älteres Image passt nach einer Migration
nicht mehr zur Datenbank.

## Entscheidung

- **Backup vor dem Migrieren:** `manage.py backup_before_migrate` läuft im Entrypoint vor `migrate`. Sind Migrationen
  offen, schreibt es über die Backup-API von SQLite `portal-vor-migration-<Zeitpunkt>-<Version>.sqlite3` nach
  `/data/backups/`. Bei einer frischen Datenbank (noch nichts eingespielt) und bei normalen Neustarts entsteht keins.
  Schlägt das Backup fehl, bricht der Start ab (`set -e`), bevor migriert wird.
- **Aufräumen:** Wird danach ein reguläres Backup geschrieben (nächtlich oder per `backup_db`), lief die neue Version
  und die Migration ist offenbar gelungen. Ältere Vor-Migration-Backups werden dann gelöscht. Startet der Container
  wegen einer fehlgeschlagenen Migration nicht, läuft auch kein nächtliches Backup, das Vor-Migration-Backup bleibt.
- Die Aufbewahrung nach Tagen (`PORTAL_BACKUP_KEEP_DAYS`) gilt nur für die regulären Backups.

## Konsequenzen

- Nach einem Update mit Migration liegt bis zum nächsten regulären Backup eine zusätzliche Kopie im Volume. Bei der
  Testinstanz (Image `:main`, ADR 0029) können es mehrere am Tag sein, die nächste Nacht räumt sie weg.
- Zurück auf ein älteres Image geht nur bis zum nächsten regulären Backup mit dem Vor-Migration-Backup. Danach ist es
  weg, und es bleiben die regulären Backups, die schon den neuen Stand haben.
- Keine neue Umgebungsvariable, in der Homecloud ist nichts nachzuziehen.

## Verworfene Alternativen

- **Vor-Migration-Backups nach Tagen aufbewahren wie die regulären:** Das gibt länger einen Rückweg, aber jede Kopie
  hat die volle Größe. Gewünscht war, sie wegzuräumen, sobald klar ist, dass das Update läuft.
- **Backup bei jedem Start:** Das macht unnötige Kopien bei Neustarts ohne Änderung an der Datenbank.
