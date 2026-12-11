#!/bin/sh
# Restore a backup into the running stack. THIS REPLACES ALL CURRENT DATA.
#   scripts/restore.sh backups/finance-20261208-020000.dump
#   AGE_KEY=~/age-key.txt scripts/restore.sh finance-20261208-020000.dump.age   (off-site copy)
# Before restoring, the current data is backed up once more, so this can be undone.
set -eu
[ $# -eq 1 ] || { echo "usage: $0 <backup.dump | backup.dump.age>" >&2; exit 1; }
src="$1"
[ -f "$src" ] || { echo "No such file: $src" >&2; exit 1; }
cd "$(dirname "$0")/.."
tmp=""
case "$src" in
  *.age)
    [ -n "${AGE_KEY:-}" ] || { echo "Set AGE_KEY to your private key file (age-key.txt)." >&2; exit 1; }
    tmp="$(mktemp)"
    age -d -i "$AGE_KEY" -o "$tmp" "$src"
    src="$tmp"
    ;;
esac
printf 'This will REPLACE all data with %s. Type "restore" to continue: ' "$1"
read -r answer
[ "$answer" = "restore" ] || { echo "Cancelled."; [ -n "$tmp" ] && rm -f "$tmp"; exit 1; }
echo "Backing up the current data first..."
docker compose run --rm -e BACKUP_ONCE=1 backup
docker compose stop api
docker compose exec -T db pg_restore --clean --if-exists --no-owner -U finance -d finance < "$src"
docker compose start api
[ -n "$tmp" ] && rm -f "$tmp"
echo "Restored from $1."
