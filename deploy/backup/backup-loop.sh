#!/bin/sh
# Runs inside the "backup" container.
#
# Every day at BACKUP_TIME (02:00 Malaysia time by default):
#   1. pg_dump the database to /backups (kept BACKUP_KEEP_DAYS days on the server);
#   2. if OFFSITE_REMOTE and AGE_RECIPIENT are set: encrypt the dump with age to that
#      public key and copy it off-site with rclone (daily/ kept OFFSITE_KEEP_DAYS days,
#      and the first backup of each month also in monthly/, kept OFFSITE_KEEP_MONTHS);
#   3. write /backups/status.json for the app's Settings page and data check;
#   4. optionally ping HEALTHCHECK_URL (e.g. healthchecks.io) so a silent failure is noticed.
#
# Only the public key is on the server: a stolen server or storage account cannot read
# the off-site copies. Keep the private key (age-key.txt) offline, e.g. in your password
# manager and on paper.
set -u

DIR="${BACKUP_PATH:-/backups}"
KEEP="${BACKUP_KEEP_DAYS:-30}"
TIME="${BACKUP_TIME:-02:00}"
REMOTE="${OFFSITE_REMOTE:-}"
RECIPIENT="${AGE_RECIPIENT:-}"
KEEP_DAYS="${OFFSITE_KEEP_DAYS:-30}"
KEEP_MONTHS="${OFFSITE_KEEP_MONTHS:-12}"
export RCLONE_CONFIG="${RCLONE_CONFIG:-/config/rclone.conf}"

log() { echo "$(date -Iseconds) $*"; }

status() {
  # status <ok|failed> <file> <size> <offsite: ok|failed|off> <message>
  cat > "$DIR/status.json.tmp" <<JSON
{"time": "$(date -Iseconds)", "result": "$1", "file": "$2", "size": ${3:-0}, "offsite": "$4", "message": "$5"}
JSON
  mv "$DIR/status.json.tmp" "$DIR/status.json"
}

ping_health() {
  [ -n "${HEALTHCHECK_URL:-}" ] || return 0
  curl -fsS -m 10 --retry 3 "${HEALTHCHECK_URL}$1" >/dev/null 2>&1 || log "health ping failed"
}

offsite() {
  # offsite <dump file>: encrypt and upload. Prints ok / failed / off.
  if [ -z "$REMOTE" ]; then echo off; return 0; fi
  if [ -z "$RECIPIENT" ]; then
    log "OFFSITE_REMOTE is set but AGE_RECIPIENT is not: refusing to upload an unencrypted backup" >&2
    echo failed; return 0
  fi
  enc="$1.age"
  if ! age -r "$RECIPIENT" -o "$enc" "$1"; then echo failed; return 0; fi
  name=$(basename "$enc")
  ok=1
  rclone copyto --retries 5 "$enc" "$REMOTE/daily/$name" || ok=0
  if [ "$ok" = 1 ] && [ "$(date +%d)" = "01" ]; then
    rclone copyto --retries 5 "$enc" "$REMOTE/monthly/$name" || ok=0
  fi
  rm -f "$enc"
  if [ "$ok" = 1 ]; then
    rclone delete --min-age "${KEEP_DAYS}d" "$REMOTE/daily" >/dev/null 2>&1 || true
    rclone delete --min-age "$((KEEP_MONTHS * 31))d" "$REMOTE/monthly" >/dev/null 2>&1 || true
    echo ok
  else
    echo failed
  fi
}

backup() {
  f="$DIR/finance-$(date +%Y%m%d-%H%M%S).dump"
  if ! pg_dump --format=custom --compress=9 --file="$f.partial"; then
    rm -f "$f.partial"
    log "BACKUP FAILED: pg_dump"
    status failed "" 0 off "pg_dump failed"
    ping_health /fail
    return 1
  fi
  mv "$f.partial" "$f"
  size=$(wc -c < "$f" | tr -d ' ')
  log "backup written: $f ($size bytes)"
  find "$DIR" -name 'finance-*.dump' -mtime +"$KEEP" -delete
  off=$(offsite "$f" | tail -n 1)
  log "off-site copy: $off"
  if [ "$off" = failed ]; then
    status ok "$(basename "$f")" "$size" failed "Local backup written; the off-site copy failed (see the backup container's log)."
    ping_health /fail
  else
    status ok "$(basename "$f")" "$size" "$off" ""
    ping_health ""
  fi
}

# One backup at start-up, so a fresh install is covered at once, but only after the API
# has created the schema (it applies migrations as it starts). Otherwise the dump is empty.
for _ in $(seq 60); do
  psql -tAc "SELECT 1 FROM alembic_version" >/dev/null 2>&1 && break
  sleep 5
done
backup
[ "${BACKUP_ONCE:-}" = 1 ] && exit 0
while true; do
  now=$(date +%s)
  next=$(date -d "$(date +%Y-%m-%d) $TIME:00" +%s 2>/dev/null || echo 0)
  [ "$next" -le "$now" ] && next=$((next + 86400))
  [ "$next" -le "$now" ] && next=$((now + 86400))  # date -d unsupported: fall back to 24h
  sleep $((next - now))
  backup
done
