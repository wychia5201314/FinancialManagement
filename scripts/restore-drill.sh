#!/bin/sh
# Quarterly restore test: restore a backup into a throwaway PostgreSQL container and check
# it, without touching the live database. With no argument it uses the newest local backup.
#   scripts/restore-drill.sh
#   scripts/restore-drill.sh backups/finance-20261208-020000.dump
#   AGE_KEY=~/age-key.txt scripts/restore-drill.sh finance-20261208-020000.dump.age
set -eu
cd "$(dirname "$0")/.."
dir="$(grep -E '^BACKUP_DIR=' .env 2>/dev/null | cut -d= -f2)"
dir="${dir:-./backups}"
src="${1:-$(ls -1t "$dir"/finance-*.dump 2>/dev/null | head -n 1)}"
[ -n "$src" ] && [ -f "$src" ] || { echo "No backup found (looked in $dir)." >&2; exit 1; }
name="finance-restore-drill-$$"
tmp=""
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; [ -n "$tmp" ] && rm -f "$tmp"; }
trap cleanup EXIT INT TERM
case "$src" in
  *.age)
    [ -n "${AGE_KEY:-}" ] || { echo "Set AGE_KEY to your private key file (age-key.txt)." >&2; exit 1; }
    tmp="$(mktemp)"
    age -d -i "$AGE_KEY" -o "$tmp" "$src"
    file="$tmp"
    ;;
  *) file="$src" ;;
esac
echo "==> Restore drill with $src"
docker run -d --name "$name" -e POSTGRES_PASSWORD=drill -e POSTGRES_DB=finance postgres:16-alpine >/dev/null
for _ in $(seq 60); do
  docker exec "$name" pg_isready -U postgres -d finance >/dev/null 2>&1 && break
  sleep 1
done
sleep 2
docker exec -i "$name" pg_restore --no-owner -U postgres -d finance < "$file"
q() { docker exec "$name" psql -U postgres -d finance -tA -c "$1"; }
txns=$(q "SELECT count(*) FROM txn")
accounts=$(q "SELECT count(*) FROM account WHERE type IN ('ASSET','LIABILITY')")
unbalanced=$(q "SELECT count(*) FROM (SELECT t.id FROM txn t LEFT JOIN posting p ON p.txn_id = t.id GROUP BY t.id HAVING coalesce(sum(p.amount),0) <> 0 OR count(p.id) < 2) x")
total=$(q "SELECT coalesce(sum(amount),0) FROM posting")
latest=$(q "SELECT coalesce(max(txn_date)::text, '-') FROM txn")
migration=$(q "SELECT version_num FROM alembic_version")
users=$(q "SELECT count(*) FROM app_user")
echo "    schema version:          $migration"
echo "    sign-in accounts:        $users"
echo "    bank/card/loan accounts: $accounts"
echo "    transactions:            $txns (latest dated $latest)"
echo "    unbalanced transactions: $unbalanced"
echo "    sum of all postings:     $total (must be 0)"
fail=""
[ "$unbalanced" = 0 ] || fail="$fail; some transactions do not balance"
[ "$(q "SELECT coalesce((sum(amount) = 0)::int, 1) FROM posting")" = 1 ] || fail="$fail; the postings do not sum to zero"
[ "$users" != 0 ] || fail="$fail; there is no sign-in account (an empty database?)"
if [ -n "$fail" ]; then
  echo "RESTORE DRILL FAILED: the backup restored, but${fail#;}." >&2
  exit 1
fi
echo "Restore drill passed: the backup restores and balances."
