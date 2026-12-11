#!/bin/sh
# The encrypted off-site backup copies, through the backup container's rclone.
#   scripts/offsite.sh list                                  # what is stored off-site
#   scripts/offsite.sh fetch finance-20261208-020000.dump.age  # copy one back to ./backups
# To restore it: AGE_KEY=~/age-key.txt scripts/restore.sh backups/<file>.age
set -eu
cd "$(dirname "$0")/.."
case "${1:-}" in
  list)
    docker compose run --rm --no-deps --entrypoint sh backup -c \
      'for d in daily monthly; do echo "== $d"; rclone lsl "$OFFSITE_REMOTE/$d" 2>/dev/null | sort -k2,3; done'
    ;;
  fetch)
    [ -n "${2:-}" ] || { echo "usage: $0 fetch <file name from the list>" >&2; exit 1; }
    docker compose run --rm --no-deps --entrypoint sh -e FILE="$2" backup -c \
      'rclone copyto "$OFFSITE_REMOTE/daily/$FILE" "/backups/$FILE" 2>/dev/null || rclone copyto "$OFFSITE_REMOTE/monthly/$FILE" "/backups/$FILE"'
    echo "Fetched to the backup folder: $2"
    ;;
  *) echo "usage: $0 list | fetch <file>" >&2; exit 1 ;;
esac
