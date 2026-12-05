#!/bin/sh
set -eu
umask 077
backup_root="${TEAMAGENT_PRIVATE_BACKUP_ROOT:-/backup}"
data_root="${TEAMAGENT_PRIVATE_DATA_ROOT:-/data}"
stamp="$(date -u +%Y%m%dT%H%M%SZ)-$$"
work="$(mktemp -d "$backup_root/.partial-$stamp-XXXX")"
trap 'rm -rf -- "$work"' EXIT HUP INT TERM
MYSQL_PWD="$TEAMAGENT_MYSQL_PASSWORD" mysqldump --host="$TEAMAGENT_MYSQL_HOST" --port="${TEAMAGENT_MYSQL_PORT:-3306}" \
  --user="$TEAMAGENT_MYSQL_USER" --single-transaction --quick --no-tablespaces \
  --set-gtid-purged=OFF "$TEAMAGENT_MYSQL_DATABASE" > "$work/mysql.sql"
mc alias set private "$TEAMAGENT_OBJECT_ENDPOINT" "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY" >/dev/null
mkdir "$work/objects"
mc mirror "private/$TEAMAGENT_OBJECT_BUCKET" "$work/objects/"
tar -C "$data_root" -czf "$work/compat-files.tgz" hub relay
(
  cd "$work"
  find . -type f ! -path ./SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
  sha256sum -c SHA256SUMS >/dev/null
)
mv "$work" "$backup_root/$stamp"
trap - EXIT HUP INT TERM
printf '%s\n' "Verified backup $stamp"
