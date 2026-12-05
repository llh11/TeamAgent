#!/bin/sh
set -eu
umask 077
backup_root="${TEAMAGENT_PRIVATE_BACKUP_ROOT:-/backup}"
data_root="${TEAMAGENT_PRIVATE_DATA_ROOT:-/data}"
[ "${TEAMAGENT_RESTORE_ISOLATED:-}" = yes ] || { echo 'Set TEAMAGENT_RESTORE_ISOLATED=yes on a disposable target' >&2; exit 1; }
case "${1:-}" in
  ''|*[!A-Za-z0-9-]*) echo 'Expected a named backup directory under /backup' >&2; exit 1 ;;
esac
backup="$backup_root/$1"
test -f "$backup/mysql.sql"
test -f "$backup/compat-files.tgz"
test -d "$backup/objects"
(cd "$backup" && sha256sum --strict -c SHA256SUMS)
sql() {
  MYSQL_PWD="$TEAMAGENT_MYSQL_PASSWORD" mysql --host="$TEAMAGENT_MYSQL_HOST" --port="${TEAMAGENT_MYSQL_PORT:-3306}" \
    --user="$TEAMAGENT_MYSQL_USER" "$TEAMAGENT_MYSQL_DATABASE" "$@"
}
[ "$(sql -Nse 'SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()')" = 0 ] ||
  { echo 'Restore requires an empty database' >&2; exit 1; }
for path in "$data_root/hub" "$data_root/relay"; do
  [ -z "$(find "$path" -mindepth 1 -print -quit)" ] || { echo "Restore requires an empty $path" >&2; exit 1; }
done
mc alias set private "$TEAMAGENT_OBJECT_ENDPOINT" "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY" >/dev/null
[ -z "$(mc ls --recursive "private/$TEAMAGENT_OBJECT_BUCKET")" ] ||
  { echo 'Restore requires an empty object bucket' >&2; exit 1; }
mc mirror "$backup/objects/" "private/$TEAMAGENT_OBJECT_BUCKET"
check="$(mktemp -d)"
trap 'rm -rf -- "$check"' EXIT HUP INT TERM
mkdir "$check/objects"
mc mirror "private/$TEAMAGENT_OBJECT_BUCKET" "$check/objects/"
(cd "$check" && find ./objects -type f -print0 | sort -z | xargs -0 -r sha256sum) > "$check/object-sums"
# sha256sum can mark a file as binary (*) or text (space). Compare the digest and path.
awk 'substr($0, 67, 10) == "./objects/" {print substr($0, 1, 64), substr($0, 67)}' \
  "$backup/SHA256SUMS" > "$check/expected"
awk 'substr($0, 67, 10) == "./objects/" {print substr($0, 1, 64), substr($0, 67)}' \
  "$check/object-sums" > "$check/object-digests"
cmp "$check/expected" "$check/object-digests"
tar -C "$data_root" -xzf "$backup/compat-files.tgz"
tar -C "$data_root" -dzf "$backup/compat-files.tgz"
sql < "$backup/mysql.sql"
printf '%s\n' "Restored $1; verify tenant row counts, permissions and application behavior before routing traffic"
