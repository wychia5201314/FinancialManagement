#!/bin/sh
# Restore a backup into the running stack. THIS REPLACES ALL CURRENT DATA.
#   scripts/restore.sh backups/finance-20261208-020000.dump
set -eu
[ $# -eq 1 ] || { echo "usage: $0 <backup.dump>" >&2; exit 1; }
printf 'This will REPLACE all data with %s. Type "restore" to continue: ' "$1"
read -r answer
[ "$answer" = "restore" ] || { echo "Cancelled."; exit 1; }
docker compose stop api
docker compose exec -T db pg_restore --clean --if-exists --no-owner -U finance -d finance < "$1"
docker compose start api
echo "Restored from $1."
