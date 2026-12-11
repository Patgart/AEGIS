#!/usr/bin/env bash
# WP-006: encrypted logical backup of the AEGIS database (docs/operations/BACKUP_RESTORE.md).
#
#   AEGIS_BACKUP_KEY_FILE=/secure/aegis-backup.key scripts/backup.sh [output-dir]
#
# Writes, into output-dir (default ./backups, git-ignored):
#   aegis-<UTC stamp>-<random>.dump.gpg pg_dump custom format, encrypted with GnuPG
#                                    (symmetric AES-256, passphrase from the key file)
#   aegis-<UTC stamp>-<random>.json     manifest: schema revision, PostgreSQL version,
#                                    per-table row counts and the SHA-256 of the .gpg file
#
# The plaintext dump never touches the disk: pg_dump streams from the postgres
# container straight into gpg. Keep the key file away from the backups (another host or
# a secrets manager); without it the backup cannot be restored.
#
# Environment: AEGIS_BACKUP_KEY_FILE (required), AEGIS_COMPOSE_PROJECT (default aegis).
set -euo pipefail
cd "$(dirname "$0")/.."

key="${AEGIS_BACKUP_KEY_FILE:-}"
out_dir="${1:-backups}"
project="${AEGIS_COMPOSE_PROJECT:-aegis}"
COMPOSE=(docker compose -p "$project")

die() { echo "backup: $*" >&2; exit 1; }
[[ -n "$key" ]] || die "set AEGIS_BACKUP_KEY_FILE to the passphrase file"
[[ -s "$key" ]] || die "key file $key is missing or empty"
# Owner-only: no group or other permission bits at all (600 or 400).
(( (8#$(stat -c '%a' "$key") & 8#077) == 0 )) || die "key file $key must be owner-only; chmod 600 it"
[[ "$(stat -c '%u' "$key")" == "$(id -u)" ]] || die "key file $key must be owned by the user running the backup"
command -v gpg >/dev/null || die "gpg is required"

umask 077
mkdir -p "$out_dir"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
# Reserve a unique base name for this run (mktemp creates it exclusively), so concurrent
# backups never share a path. Both artifacts are written under .partial names and are
# published with no-clobber renames only after both writes succeeded. Cleanup removes
# only this run's files.
reservation="$(mktemp "$out_dir/aegis-$stamp-XXXXXXXX")"
base="$reservation"
dump="$base.dump.gpg"
manifest="$base.json"
dump_part="$dump.partial"
manifest_part="$manifest.partial"
gnupg_home="$(mktemp -d)"
trap 'rm -rf "$gnupg_home"; rm -f "$dump_part" "$manifest_part" "$reservation"' EXIT

psql_tA() { "${COMPOSE[@]}" exec -T -u postgres postgres psql -X -U postgres -d aegis -tAc "$1"; }

started="$(date +%s.%N)"
# Submitted report bytes awaiting processing are never backed up (docs/api/REPORTS.md,
# ADR-0003): the table's definition is dumped, its rows are not.
"${COMPOSE[@]}" exec -T -u postgres postgres pg_dump -U postgres -d aegis --format=custom \
  --exclude-table-data=aegis.report_pending_payloads \
  | GNUPGHOME="$gnupg_home" gpg --batch --quiet --no-tty --pinentry-mode loopback \
      --passphrase-file "$key" --symmetric --cipher-algo AES256 \
      --s2k-digest-algo SHA512 --s2k-count 65011712 --output "$dump_part"
finished="$(date +%s.%N)"

# Counts are taken right after the dump. On a quiet instance (or with the API stopped)
# they match the dump exactly; under concurrent writes they are indicative only.
revision="$(psql_tA 'SELECT version_num FROM aegis.alembic_version')"
server_version="$(psql_tA 'SHOW server_version')"
counts="$(psql_tA "SELECT json_object_agg(table_name, n ORDER BY table_name) FROM (
  SELECT table_name, (xpath('/row/n/text()', query_to_xml(
    format('SELECT count(*) AS n FROM %I.%I', table_schema, table_name), false, true, '')))[1]::text::bigint AS n
  FROM information_schema.tables
  WHERE table_schema = 'aegis' AND table_type = 'BASE TABLE') t")"
[[ -s "$dump_part" ]] || die "encrypted dump is empty"
sha="$(sha256sum "$dump_part" | cut -d' ' -f1)"
bytes="$(stat -c '%s' "$dump_part")"
seconds="$(awk -v a="$started" -v b="$finished" 'BEGIN { printf "%.2f", b - a }')"

jq -n --arg file "$(basename "$dump")" --arg sha "$sha" --argjson bytes "$bytes" \
  --arg created "$stamp" --arg revision "$revision" --arg pg "$server_version" \
  --argjson counts "$counts" --argjson seconds "$seconds" \
  '{format: "aegis-backup/1", file: $file, sha256: $sha, bytes: $bytes,
    created_utc: $created, dump_seconds: $seconds, schema_revision: $revision,
    postgres_version: $pg, encryption: "gpg symmetric AES256", row_counts: $counts}' \
  > "$manifest_part"

# Publish: the dump first, then the manifest. A manifest therefore only ever exists
# next to a complete dump; `mv -n` never replaces another run's file.
[[ ! -e "$dump" && ! -e "$manifest" ]] || die "refusing to overwrite $dump or $manifest"
mv -n "$dump_part" "$dump"
mv -n "$manifest_part" "$manifest"
[[ -f "$dump" && -f "$manifest" && ! -e "$dump_part" && ! -e "$manifest_part" ]] || die "publishing the backup failed"

echo "backup: wrote $dump ($bytes bytes, ${seconds}s) and $manifest"
