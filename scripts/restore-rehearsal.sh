#!/usr/bin/env bash
# WP-006 / AC-09: timed backup and isolated restore rehearsal with synthetic data.
#
#   scripts/restore-rehearsal.sh
#
# 1. Starts a source stack (project aegis-rehearsal-src, API on 127.0.0.1:8010) and
#    loads synthetic data through the operator CLI and the API: an instance admin, two
#    tenants with admins and a viewer, and a denied (audited) action.
# 2. Takes an encrypted backup with scripts/backup.sh and a throwaway key, then destroys
#    the source stack and its volume (total loss of the core data).
# 3. Restores into a separate project (aegis-rehearsal-restore, API on :8011) with
#    scripts/restore.sh and verifies: schema revision, row counts against the manifest,
#    readiness, application role attributes, sign-in with restored credentials, tenant
#    separation, revoked restored sessions and the audit trail.
# 4. Writes timed evidence (Markdown) to $AEGIS_EVIDENCE_DIR (default ./backups/evidence).
#
# Set AEGIS_BUILD_CA_FILE when building behind a TLS-intercepting proxy, AEGIS_SKIP_BUILD=1
# to reuse an existing aegis-backend:local image, KEEP_STACK=1 to keep the restored stack.
set -euo pipefail
cd "$(dirname "$0")/.."

SRC=aegis-rehearsal-src
DST=aegis-rehearsal-restore
SRC_PORT=8010
DST_PORT=8011
work="$(mktemp -d)"
evidence_dir="${AEGIS_EVIDENCE_DIR:-backups/evidence}"
failures=0
log()  { printf '\n== %s\n' "$*"; }
pass() { printf 'PASS  %s\n' "$*"; results+=("PASS $*"); }
fail() { printf 'FAIL  %s\n' "$*"; results+=("FAIL $*"); failures=$((failures + 1)); }
results=()

cleanup() {
  docker compose -p "$SRC" down --volumes --remove-orphans >/dev/null 2>&1 || true
  if [[ "${KEEP_STACK:-0}" != "1" ]]; then
    docker compose -p "$DST" down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

rand() { head -c 18 /dev/urandom | base64 | tr -d '/+='; }
cli() { # project port stdin args...
  local project="$1" port="$2" input="$3"; shift 3
  printf '%s' "$input" | AEGIS_API_PORT="$port" docker compose -p "$project" \
    run --rm -T --no-deps api python -m app.cli "$@"
}
sign_in() { # port login password jar -> prints csrf token, returns non-zero on failure
  local api="http://127.0.0.1:$1" body
  body="$(curl -sf -c "$4" -H "Origin: $api" -H 'Content-Type: application/json' \
    --data "$(jq -nc --arg l "$2" --arg p "$3" '{login: $l, password: $p}')" "$api/api/v1/session")" || return 1
  jq -r .csrf_token <<<"$body"
}
status() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$@" || true; }

log "environment"
env_line="$(uname -srm); $(docker version --format 'Docker Engine {{.Server.Version}}'); Docker Compose $(docker compose version --short 2>/dev/null || echo unknown)"
echo "$env_line"

log "build"
scripts/generate-dev-secrets.sh
docker compose -p "$SRC" down --volumes --remove-orphans >/dev/null 2>&1 || true
docker compose -p "$DST" down --volumes --remove-orphans >/dev/null 2>&1 || true
if [[ "${AEGIS_SKIP_BUILD:-0}" != "1" ]]; then
  if [[ -n "${AEGIS_BUILD_CA_FILE:-}" ]]; then
    docker build --secret "id=build_ca,src=$AEGIS_BUILD_CA_FILE" \
      --build-context frontend=frontend -t aegis-backend:local backend
  else
    docker compose -p "$SRC" build
  fi
fi

log "source stack with synthetic data"
export AEGIS_PUBLIC_ORIGIN="http://127.0.0.1:$SRC_PORT"
AEGIS_API_PORT=$SRC_PORT docker compose -p "$SRC" up -d --wait --wait-timeout 180 postgres api
declare -A pw=([root]="$(rand)" [alice]="$(rand)" [bob]="$(rand)" [carol]="$(rand)")
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' bootstrap --login root
for name in alice bob carol; do
  cli "$SRC" $SRC_PORT "${pw[root]}"$'\n'"${pw[$name]}"$'\n' create-account --as root --login "$name"
done
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' create-tenant --as root --name "Synthetic A" --admin alice
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' create-tenant --as root --name "Synthetic B" --admin bob
psql_src() { docker compose -p "$SRC" exec -T -u postgres postgres psql -X -U postgres -d aegis -tAc "$1"; }
tenant_a="$(psql_src "SELECT id FROM aegis.tenants WHERE name = 'Synthetic A'")"
tenant_b="$(psql_src "SELECT id FROM aegis.tenants WHERE name = 'Synthetic B'")"
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' add-member --as root --tenant "$tenant_a" --login carol --role viewer
alice_id="$(psql_src "SELECT id FROM aegis.accounts WHERE login = 'alice'")"
csrf="$(sign_in $SRC_PORT carol "${pw[carol]}" "$work/carol-src.jar")"
denied="$(status -b "$work/carol-src.jar" -X PATCH -H "Origin: $AEGIS_PUBLIC_ORIGIN" -H "X-CSRF-Token: $csrf" \
  -H 'Content-Type: application/json' --data '{"role":"viewer"}' \
  "http://127.0.0.1:$SRC_PORT/api/v1/tenants/$tenant_a/memberships/$alice_id")"
[[ "$denied" == "403" ]] && pass "source: viewer change denied (audited)" || fail "source: viewer change returned $denied"
# Domain inventory (WP-004): claim, challenge and a verification attempt. No resolver is
# configured in the rehearsal, so the attempt ends in 503 dns_unavailable (audited).
csrf_alice="$(sign_in $SRC_PORT alice "${pw[alice]}" "$work/alice-src.jar")"
domains="http://127.0.0.1:$SRC_PORT/api/v1/tenants/$tenant_a/domains"
post() { curl -s -b "$work/alice-src.jar" -X POST -H "Origin: $AEGIS_PUBLIC_ORIGIN" \
  -H "X-CSRF-Token: $csrf_alice" -H 'Content-Type: application/json' "$@"; }
domain_id="$(post --data '{"name":"rehearsal.example"}' "$domains" | jq -r .id)"
[[ "$domain_id" =~ ^[0-9a-f-]{36}$ ]] && pass "source: domain claimed" || fail "source: domain claim failed"
challenge="$(post -o /dev/null -w '%{http_code}' "$domains/$domain_id/challenge")"
[[ "$challenge" == "201" ]] && pass "source: challenge issued" || fail "source: challenge returned $challenge"
verify="$(post -o /dev/null -w '%{http_code}' "$domains/$domain_id/verify")"
[[ "$verify" == "503" ]] && pass "source: verification without resolver 503 (audited)" || fail "source: verify returned $verify"

log "backup"
key="$work/backup.key"
(umask 077; rand > "$key")
backup_out="$(AEGIS_BACKUP_KEY_FILE="$key" AEGIS_COMPOSE_PROJECT="$SRC" scripts/backup.sh "$work/backups")"
echo "$backup_out"
dump="$(ls "$work"/backups/*.dump.gpg)"
manifest="${dump%.dump.gpg}.json"
jq . "$manifest"
if head -c 5 "$dump" | grep -q PGDMP; then fail "backup is not encrypted"; else pass "backup is encrypted (no PGDMP header)"; fi
if strings "$dump" | grep -qE 'Synthetic A|argon2'; then fail "plaintext found in backup"; else pass "no plaintext in backup"; fi

log "simulated loss of the source"
docker compose -p "$SRC" down --volumes --remove-orphans
pass "source stack and volume destroyed"

log "restore into isolated project"
restore_out="$(AEGIS_BACKUP_KEY_FILE="$key" AEGIS_COMPOSE_PROJECT="$DST" AEGIS_API_PORT=$DST_PORT \
  AEGIS_PUBLIC_ORIGIN="http://127.0.0.1:$DST_PORT" scripts/restore.sh "$dump")"
echo "$restore_out"
restore_seconds="$(sed -n 's/^restore_seconds=//p' <<<"$restore_out")"
ready_seconds="$(sed -n 's/^ready_seconds=//p' <<<"$restore_out")"
export AEGIS_PUBLIC_ORIGIN="http://127.0.0.1:$DST_PORT"
API="http://127.0.0.1:$DST_PORT"
psql_dst() { docker compose -p "$DST" exec -T -u postgres postgres psql -X -U postgres -d aegis -tAc "$1"; }

log "verification"
[[ "$(status "$API/health/ready")" == "200" ]] && pass "restored readiness 200" || fail "restored readiness not 200"
rev="$(psql_dst 'SELECT version_num FROM aegis.alembic_version')"
[[ "$rev" == "$(jq -r .schema_revision "$manifest")" ]] && pass "schema revision $rev preserved (migration no-op)" || fail "revision $rev differs from manifest"
for table in $(jq -r '.row_counts | keys[]' "$manifest"); do
  want="$(jq -r --arg t "$table" '.row_counts[$t]' "$manifest")"
  [[ "$table" == "audit_events" ]] && want=$((want + 1))  # + instance.restored
  got="$(psql_dst "SELECT count(*) FROM aegis.\"$table\"")"
  [[ "$got" == "$want" ]] && pass "rows $table = $got" || fail "rows $table = $got, expected $want"
done
roles="$(psql_dst "SELECT string_agg(rolname || '=' || rolsuper::int || rolbypassrls::int || rolcreaterole::int || rolcreatedb::int, ' ' ORDER BY rolname) FROM pg_roles WHERE rolname LIKE 'aegis_%'")"
[[ "$roles" == "aegis_migrator=0000 aegis_runtime=0000" ]] && pass "unprivileged application roles" || fail "role attributes: $roles"
owned="$(psql_dst "SELECT count(*) FROM pg_tables WHERE schemaname = 'aegis' AND tableowner <> 'aegis_migrator'")"
[[ "$owned" == "0" ]] && pass "all tables owned by the migrator" || fail "$owned tables not owned by the migrator"
# Every tenant-scoped table (one with a tenant_id column) and tenants itself must keep
# forced row-level security after the restore.
rls="$(psql_dst "SELECT string_agg(relname, ',' ORDER BY relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'aegis' AND c.relforcerowsecurity")"
unprotected="$(psql_dst "SELECT string_agg(DISTINCT c.relname, ',') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid WHERE n.nspname = 'aegis' AND c.relkind = 'r' AND (a.attname = 'tenant_id' OR c.relname = 'tenants') AND NOT c.relforcerowsecurity")"
[[ -z "$unprotected" && ",$rls," == *",tenants,"* ]] && pass "forced row-level security on $rls" || fail "tenant tables without forced RLS: $unprotected (forced: $rls)"
active="$(psql_dst 'SELECT count(*) FROM aegis.sessions WHERE revoked_at IS NULL')"
[[ "$active" == "0" ]] && pass "restored sessions revoked" || fail "$active restored sessions still active"
[[ "$(status -b "$work/carol-src.jar" "$API/api/v1/session")" == "401" ]] && pass "pre-backup session cookie rejected" || fail "pre-backup session still accepted"

if csrf_a="$(sign_in $DST_PORT alice "${pw[alice]}" "$work/alice.jar")"; then pass "alice signs in with restored credentials"; else fail "alice cannot sign in"; fi
[[ "$(status -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_a/memberships")" == "200" ]] && pass "alice reads own tenant" || fail "alice cannot read own tenant"
[[ "$(status -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_b/memberships")" == "404" ]] && pass "alice gets 404 for the other tenant" || fail "tenant separation broken"
[[ "$(status -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_a/domains")" == "200" ]] && pass "alice reads own domains" || fail "alice cannot read own domains"
[[ "$(status -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_b/domains")" == "404" ]] && pass "alice gets 404 for the other tenant's domains" || fail "domain tenant separation broken"
if sign_in $DST_PORT carol "${pw[carol]}" "$work/carol.jar" >/dev/null; then
  names="$(curl -s -b "$work/carol.jar" "$API/api/v1/session" | jq -r '[.memberships[].tenant_name] | join(",")')"
  [[ "$names" == "Synthetic A" ]] && pass "carol keeps exactly her membership" || fail "carol memberships: $names"
else
  fail "carol cannot sign in"
fi
logout="$(status -b "$work/alice.jar" -X DELETE -H "Origin: $API" -H "X-CSRF-Token: $csrf_a" "$API/api/v1/session")"
[[ "$logout" == "204" ]] && pass "CSRF-protected mutation works after restore" || fail "sign-out returned $logout"
trail="$(psql_dst "SELECT string_agg(DISTINCT action || ':' || outcome, ' ' ORDER BY action || ':' || outcome) FROM aegis.audit_events")"
echo "audit: $trail"
for want in instance.bootstrapped:success tenant.created:success membership.created:success \
            membership.role_changed:denied domain.created:success domain.challenge_issued:success \
            domain.verification:failed instance.restored:success; do
  [[ " $trail " == *" $want "* ]] && pass "audit has $want" || fail "audit lacks $want"
done
leak=0
for secret in "${pw[@]}"; do
  docker compose -p "$DST" logs --no-color api | grep -qF "$secret" && leak=1
  psql_dst "SELECT details::text FROM aegis.audit_events" | grep -qF "$secret" && leak=1
done
[[ "$leak" == "0" ]] && pass "no password in audit details or API logs" || fail "password leaked"

log "evidence"
mkdir -p "$evidence_dir"
evidence="$evidence_dir/restore-rehearsal-$(date -u +%Y%m%dT%H%M%SZ).md"
{
  echo "# AEGIS restore rehearsal $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "- Environment: $env_line"
  echo "- Commit: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "- Schema revision: $(jq -r .schema_revision "$manifest"); PostgreSQL $(jq -r .postgres_version "$manifest")"
  echo "- Backup: $(jq -r .bytes "$manifest") bytes encrypted, pg_dump+gpg $(jq -r .dump_seconds "$manifest") s"
  echo "- Restore (decrypt + pg_restore, single transaction): ${restore_seconds} s"
  echo "- Restore start to API readiness 200: ${ready_seconds} s"
  echo "- Downtime model: the restored instance is unavailable until readiness; the source was destroyed before restore"
  echo "- Row counts: $(jq -c .row_counts "$manifest")"
  echo
  echo "## Checks"
  printf -- '- %s\n' "${results[@]}"
} > "$evidence"
cat "$evidence"

if (( failures > 0 )); then
  log "rehearsal FAILED ($failures failure(s))"
  docker compose -p "$DST" logs --no-color --tail 50 || true
  exit 1
fi
log "rehearsal PASSED"
