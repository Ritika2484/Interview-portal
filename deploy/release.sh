#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${RELEASE_ENV:?Set RELEASE_ENV to the immutable candidate release configuration.}"
: "${BACKUP_RECIPIENT:?}" "${BACKUP_REMOTE:?}" "${BACKUP_STATUS_DIR:?}"
root=$(cd "$(dirname "$0")" && pwd)
compose=(docker compose --env-file "$RELEASE_ENV" -f "$root/compose.production.yaml")
exec 9>"$BACKUP_STATUS_DIR/release.lock"
flock -n 9
"${compose[@]}" config --quiet
"${compose[@]}" pull frontend api worker beat db redis
"${compose[@]}" up -d --wait --wait-timeout 120 db redis
bash "$root/backup.sh"
"${compose[@]}" run --rm --no-deps --entrypoint python migrate manage.py check --deploy --fail-level WARNING
"${compose[@]}" run --rm --no-deps migrate --verbosity 1
"${compose[@]}" up -d --no-deps --wait --wait-timeout 240 api parser worker beat frontend
echo 'Readiness checks passed. Perform the HTTPS and authenticated release smoke before marking this release active.'

