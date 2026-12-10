#!/bin/sh
# Runs inside the "backup" container: a compressed pg_dump at 02:00 Malaysia time each day,
# keeping BACKUP_KEEP_DAYS days. Off-site copies are added in Phase 6.
set -eu
KEEP="${BACKUP_KEEP_DAYS:-30}"

backup() {
  f="/backups/finance-$(date +%Y%m%d-%H%M%S).dump"
  pg_dump --format=custom --compress=9 --file="$f.partial" && mv "$f.partial" "$f"
  echo "$(date -Iseconds) backup written: $f"
  find /backups -name 'finance-*.dump' -mtime +"$KEEP" -delete
}

# One backup at start-up, so a fresh install is covered at once, but only after the API
# has created the schema (it applies migrations as it starts). Otherwise the dump is empty.
for _ in $(seq 60); do
  psql -tAc "SELECT 1 FROM alembic_version" >/dev/null 2>&1 && break
  sleep 5
done
backup
while true; do
  now=$(date +%s)
  next=$(date -d "$(date +%Y-%m-%d) 02:00:00" +%s 2>/dev/null || echo 0)
  [ "$next" -le "$now" ] && next=$((next + 86400))
  [ "$next" -le "$now" ] && next=$((now + 86400))  # date -d unsupported: fall back to 24h
  sleep $((next - now))
  backup || echo "$(date -Iseconds) BACKUP FAILED" >&2
done
