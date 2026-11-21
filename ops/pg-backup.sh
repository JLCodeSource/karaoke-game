#!/bin/sh
# Logical dumps of the song catalog, for the postgres-backup service in docker-compose.yml.
#   pg-backup.sh        dump every day at BACKUP_HOUR (container time), keep BACKUP_KEEP_DAYS days of dumps
#   pg-backup.sh now    one dump, then exit
# Connection settings come from the standard PGHOST / PGUSER / PGPASSWORD / PGDATABASE variables.
# Dumps are pg_dump's custom format; restore with pg_restore (docs/storage.md).
set -eu
BACKUP_DIR=${BACKUP_DIR:-/backups}
BACKUP_HOUR=${BACKUP_HOUR:-3}
BACKUP_KEEP_DAYS=${BACKUP_KEEP_DAYS:-14}

dump() {
    file="$BACKUP_DIR/catalog-$(date -u +%Y%m%dT%H%M%SZ).dump"
    # Written under a temporary name and renamed, so a half-written dump never looks like a good one.
    pg_dump --format=custom --file="$file.part"
    mv "$file.part" "$file"
    echo "pg-backup: wrote $file ($(wc -c <"$file") bytes)"
    find "$BACKUP_DIR" -name 'catalog-*.dump' -mtime +"$BACKUP_KEEP_DAYS" -print -delete | sed 's/^/pg-backup: removed old /'
}

seconds_until_backup_hour() {
    now=$(( $(date +%H | sed 's/^0//') * 3600 + $(date +%M | sed 's/^0//') * 60 + $(date +%S | sed 's/^0//') ))
    wait=$(( (BACKUP_HOUR * 3600 - now + 86400) % 86400 ))
    [ "$wait" -eq 0 ] && wait=86400
    echo "$wait"
}

if [ "${1:-}" = "now" ]; then
    dump
    exit 0
fi
echo "pg-backup: daily at ${BACKUP_HOUR}:00, keeping ${BACKUP_KEEP_DAYS} days, into $BACKUP_DIR"
while true; do
    sleep "$(seconds_until_backup_hour)"
    dump || echo "pg-backup: dump failed; trying again tomorrow" >&2
done
