#!/usr/bin/env bash
# WP-006: restore an encrypted AEGIS backup into a NEW, empty Compose project
# (docs/operations/BACKUP_RESTORE.md).
#
#   AEGIS_BACKUP_KEY_FILE=/secure/aegis-backup.key \
#   AEGIS_COMPOSE_PROJECT=aegis-restore AEGIS_API_PORT=8001 \
#     scripts/restore.sh backups/aegis-<stamp>.dump.gpg
#
# Steps: verify the manifest checksum, start PostgreSQL on a fresh volume (initdb creates
# the migrator and runtime roles from ./secrets), refuse if the database already holds
# the aegis schema, stream gpg --decrypt into pg_restore in a single transaction, revoke
# every restored session and record an `instance.restored` audit event, run the migration
# service (a no-op when the backup is at the image's revision), start the API and wait for
# readiness. Restoring never touches another project's volume.
#
# The restored API is published on host loopback only (127.0.0.1), whatever
# AEGIS_API_BIND_ADDRESS the shell or .env sets, and the script checks the effective
# binding. Making the restored instance reachable by users is a separate cutover step
# (docs/operations/BACKUP_RESTORE.md), taken only after verification.
#
# Environment: AEGIS_BACKUP_KEY_FILE (required), AEGIS_COMPOSE_PROJECT (default
# aegis-restore), AEGIS_API_PORT (default 8001), AEGIS_PUBLIC_ORIGIN (default
# http://127.0.0.1:$AEGIS_API_PORT).
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "restore: $*" >&2; exit 1; }
backup="${1:-}"
[[ -n "$backup" && -s "$backup" ]] || die "usage: scripts/restore.sh <backup.dump.gpg>"
key="${AEGIS_BACKUP_KEY_FILE:-}"
[[ -n "$key" && -s "$key" ]] || die "set AEGIS_BACKUP_KEY_FILE to the passphrase file"
(( (8#$(stat -c '%a' "$key") & 8#077) == 0 )) || die "key file $key must be owner-only; chmod 600 it"
[[ "$(stat -c '%u' "$key")" == "$(id -u)" ]] || die "key file $key must be owned by the user running the restore"
project="${AEGIS_COMPOSE_PROJECT:-aegis-restore}"
export AEGIS_API_PORT="${AEGIS_API_PORT:-8001}"
if [[ -n "${AEGIS_API_BIND_ADDRESS:-}" && "$AEGIS_API_BIND_ADDRESS" != "127.0.0.1" ]]; then
  echo "restore: ignoring AEGIS_API_BIND_ADDRESS=$AEGIS_API_BIND_ADDRESS; the restored API binds to 127.0.0.1 until cutover" >&2
fi
# Exported, so it takes precedence over .env and any inherited value.
export AEGIS_API_BIND_ADDRESS=127.0.0.1
export AEGIS_PUBLIC_ORIGIN="${AEGIS_PUBLIC_ORIGIN:-http://127.0.0.1:$AEGIS_API_PORT}"
# Only compose.yaml: an explicit -f stops Compose from also loading compose.override.yaml
# or COMPOSE_FILE, which could publish ports regardless of AEGIS_API_BIND_ADDRESS.
unset COMPOSE_FILE COMPOSE_PROFILES
COMPOSE=(docker compose -p "$project" -f compose.yaml)

# Validate the effective port configuration before anything starts: only the api
# service may publish ports, and only on 127.0.0.1.
ports="$("${COMPOSE[@]}" config --format json | jq -r '
  .services | to_entries[] | select(.value.ports != null) | .key as $svc
  | .value.ports[] | "\($svc) \(.host_ip // "") \(.published // "")"')"
while read -r svc host_ip published; do
  [[ -z "$svc" ]] && continue
  [[ "$svc" == "api" && "$host_ip" == "127.0.0.1" ]] \
    || die "refusing to restore: $svc would publish ${host_ip:-<all interfaces>}:$published (only api on 127.0.0.1 is allowed)"
done <<<"$ports"
grep -q '^api 127\.0\.0\.1 ' <<<"$ports" || die "refusing to restore: api has no loopback port in the effective configuration"

manifest="${backup%.dump.gpg}.json"
if [[ -s "$manifest" ]]; then
  expected="$(jq -r .sha256 "$manifest")"
  actual="$(sha256sum "$backup" | cut -d' ' -f1)"
  [[ "$expected" == "$actual" ]] || die "checksum mismatch for $backup (manifest $expected)"
  echo "restore: checksum matches $manifest"
else
  echo "restore: WARNING no manifest next to $backup; checksum not verified" >&2
fi

psql_tA() { "${COMPOSE[@]}" exec -T -u postgres postgres psql -X -U postgres -d aegis -v ON_ERROR_STOP=1 -tAc "$1"; }

"${COMPOSE[@]}" up -d --wait --wait-timeout 120 postgres
[[ "$(psql_tA "SELECT count(*) FROM pg_namespace WHERE nspname = 'aegis'")" == "0" ]] \
  || die "project $project already has an aegis schema; restore only into a fresh volume"

gnupg_home="$(mktemp -d)"
trap 'rm -rf "$gnupg_home"' EXIT
started="$(date +%s.%N)"
GNUPGHOME="$gnupg_home" gpg --batch --quiet --pinentry-mode loopback \
    --passphrase-file "$key" --decrypt "$backup" \
  | "${COMPOSE[@]}" exec -T -u postgres postgres \
      pg_restore -U postgres -d aegis --exit-on-error --single-transaction
restored="$(date +%s.%N)"

# Sessions in the backup are revoked: everyone signs in again on the restored instance.
# The file name is passed as a psql variable and quoted by psql (:'backup_name'), never
# interpolated into the SQL text.
"${COMPOSE[@]}" exec -T -u postgres postgres psql -X -U postgres -d aegis -v ON_ERROR_STOP=1 \
    -v backup_name="$(basename "$backup")" >/dev/null <<'SQL'
BEGIN;
UPDATE aegis.sessions SET revoked_at = now() WHERE revoked_at IS NULL;
INSERT INTO aegis.audit_events (scope, actor_type, action, resource_type, resource_id, outcome, details)
  VALUES ('instance', 'system', 'instance.restored', 'backup', :'backup_name', 'success', '{}');
COMMIT;
SQL

"${COMPOSE[@]}" run --rm migrate
# Pending report bytes are never in a backup (scripts/backup.sh): park every pending
# report so no worker waits for bytes that will not come; identical resubmission by
# the tenant requeues it once (docs/api/REPORTS.md, WP-008-03).
parked="$("${COMPOSE[@]}" run --rm -T migrate python -m app.cli park-pending)"
echo "restore: $parked"
echo "parked_reports=$(sed -n 's/^parked \([0-9]*\) .*/\1/p' <<<"$parked")"
# Should the start or the binding check below fail, stop the API rather than leave it
# serving the restored data.
trap 'rm -rf "$gnupg_home"; [[ "${api_verified:-0}" == "1" ]] || "${COMPOSE[@]}" stop api >/dev/null 2>&1 || true' EXIT
"${COMPOSE[@]}" up -d --wait --wait-timeout 120 api
# Fail closed: stop the API at once unless every published binding is loopback.
bindings="$(docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}{{.HostIp}}:{{.HostPort}} {{end}}{{end}}' "$("${COMPOSE[@]}" ps -q api)")"
for binding in $bindings; do
  if [[ "$binding" != 127.0.0.1:* ]]; then
    "${COMPOSE[@]}" stop api >/dev/null 2>&1 || true
    die "restored API published on $binding; stopped it (expected 127.0.0.1 only)"
  fi
done
[[ -n "$bindings" ]] || die "restored API has no published port"
api_verified=1
echo "restore: API published on ${bindings% } (loopback only)"
echo "api_bindings=${bindings% }"
deadline=$((SECONDS + 60))
until [[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "http://127.0.0.1:$AEGIS_API_PORT/health/ready" || true)" == "200" ]]; do
  (( SECONDS < deadline )) || die "readiness did not reach 200"
  sleep 1
done
ready="$(date +%s.%N)"

awk -v a="$started" -v b="$restored" -v c="$ready" \
  'BEGIN { printf "restore: decrypt+pg_restore %.2fs, ready after %.2fs total\n", b - a, c - a }'
echo "restore_seconds=$(awk -v a="$started" -v b="$restored" 'BEGIN { printf "%.2f", b - a }')"
echo "ready_seconds=$(awk -v a="$started" -v c="$ready" 'BEGIN { printf "%.2f", c - a }')"
