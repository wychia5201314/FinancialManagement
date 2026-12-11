#!/usr/bin/env bash
# Update the app to the latest version on the branch it runs. Run as the app user:
#   cd /opt/finance && deploy/update.sh
# Takes a backup first, rebuilds, waits until the app answers, and prints the version.
# To go back: git checkout <previous commit> && deploy/update.sh --no-pull
set -euo pipefail
cd "$(dirname "$0")/.."

pull=1
[[ ${1:-} == --no-pull ]] && pull=0

echo "==> Backup before updating"
docker compose run --rm -e BACKUP_ONCE=1 backup

if [[ ${pull} == 1 ]]; then
  echo "==> Fetching the new version"
  git pull --ff-only
fi
version="$(git describe --always --dirty --tags 2>/dev/null || git rev-parse --short HEAD)"
if grep -q '^APP_VERSION=' .env; then
  sed -i "s/^APP_VERSION=.*/APP_VERSION=${version}/" .env
else
  echo "APP_VERSION=${version}" >> .env
fi

echo "==> Building and restarting (database changes are applied as the API starts)"
docker compose build --pull
docker compose up -d --remove-orphans

echo "==> Waiting for the app"
port="$(grep -E '^HTTP_PORT=' .env | cut -d= -f2)"
port="${port:-80}"
for _ in $(seq 60); do
  if curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
    docker image prune -f >/dev/null
    echo "Running version ${version}."
    exit 0
  fi
  sleep 2
done
echo "The app did not come back within 2 minutes. Look at: docker compose logs api" >&2
exit 1
