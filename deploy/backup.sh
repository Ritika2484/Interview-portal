#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${RELEASE_ENV:?}" "${BACKUP_RECIPIENT:?}" "${BACKUP_REMOTE:?}" "${BACKUP_STATUS_DIR:?}"
root=$(cd "$(dirname "$0")" && pwd)
compose=(docker compose --env-file "$RELEASE_ENV" -f "$root/compose.production.yaml")
exec 9>"$BACKUP_STATUS_DIR/backup.lock"
flock -n 9
stamp=$(date -u +%Y%m%dT%H%M%SZ)
artifact=$(mktemp "$BACKUP_STATUS_DIR/.backup.XXXXXX")
status=""
trap 'rm -f -- "$artifact"; if [ -n "$status" ]; then rm -f -- "$status"; fi' EXIT
"${compose[@]}" exec -T db pg_dump -U interview_backup -d interview --no-owner --no-acl -Fc \
    | age -r "$BACKUP_RECIPIENT" > "$artifact"
object="${BACKUP_REMOTE%/}/db/$stamp.dump.age"
rclone copyto --immutable "$artifact" "$object"
rclone cat "$object" | cmp -s "$artifact" -
status=$(mktemp "$BACKUP_STATUS_DIR/.timestamp.XXXXXX")
date -u +%s > "$status"
chmod 0644 "$status"
mv -f -- "$status" "$BACKUP_STATUS_DIR/db_backup_timestamp"
echo "Encrypted database backup uploaded and verified."

