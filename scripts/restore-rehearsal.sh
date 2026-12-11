#!/usr/bin/env bash
# WP-006 / AC-09: timed backup and isolated restore rehearsal with synthetic data.
#
#   scripts/restore-rehearsal.sh
#
# 1. Starts a source stack (project aegis-rh-<run>-src, API on 127.0.0.1:8010) with a
#    controlled DNS responder, and loads synthetic data through the operator CLI and the
#    API: an instance admin, two tenants with admins and a viewer, a denied (audited)
#    action, and a domain verified through the real "servers" resolver adapter.
#    Report intake (WP-008-03, synthetic): one report applied by the worker and one
#    left pending, so the backup runs while report bytes await processing.
# 2. Takes an encrypted backup with scripts/backup.sh and a throwaway key, then destroys
#    the source stack and its volume (total loss of the core data).
# 3. Restores into a separate project (aegis-rh-<run>-restore, API on :8011) with
#    scripts/restore.sh and verifies: schema revision, row counts against the manifest,
#    readiness, application role attributes, forced RLS, sign-in with restored
#    credentials, tenant separation for memberships and domains, the restored domain
#    verification, revoked restored sessions, the audit trail, and that no password or
#    challenge value appears in logs, audit details or the restored database. Reports:
#    the pending bytes are not in the restored database, restore.sh parked that report,
#    identical resubmission requeues it exactly once and the worker applies it.
# 4. Writes timed evidence (Markdown) to $AEGIS_EVIDENCE_DIR (default ./backups/evidence).
#
# Set AEGIS_BUILD_CA_FILE when building behind a TLS-intercepting proxy, AEGIS_SKIP_BUILD=1
# to reuse an existing aegis-backend:local image, KEEP_STACK=1 to keep the restored stack.
set -euo pipefail
cd "$(dirname "$0")/.."

# Unique project names per run: cleanup only ever removes what this run created.
run_id="$(date -u +%Y%m%d%H%M%S)-$RANDOM"
SRC="aegis-rh-$run_id-src"
DST="aegis-rh-$run_id-restore"
# The source stack adds a controlled DNS responder (scripts/rehearsal/compose.dns.yaml).
SRC_COMPOSE=(docker compose -p "$SRC" -f compose.yaml -f scripts/rehearsal/compose.dns.yaml)
SRC_PORT=8010
DST_PORT=8011
work="$(mktemp -d)"
export AEGIS_REHEARSAL_DNS_DIR="$work/dns"
evidence_dir="${AEGIS_EVIDENCE_DIR:-backups/evidence}"
failures=0
log()  { printf '\n== %s\n' "$*"; }
pass() { printf 'PASS  %s\n' "$*"; results+=("PASS $*"); }
fail() { printf 'FAIL  %s\n' "$*"; results+=("FAIL $*"); failures=$((failures + 1)); }
results=()

cleanup() {
  [[ "${created_override:-0}" == "1" ]] && rm -f compose.override.yaml
  "${SRC_COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  if [[ "${KEEP_STACK:-0}" != "1" ]]; then
    docker compose -p "$DST" down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

rand() { head -c 18 /dev/urandom | base64 | tr -d '/+='; }
cli() { # project port stdin args...
  local project="$1" port="$2" input="$3"; shift 3
  local compose=(docker compose -p "$project")
  [[ "$project" == "$SRC" ]] && compose=("${SRC_COMPOSE[@]}")
  printf '%s' "$input" | AEGIS_API_PORT="$port" "${compose[@]}" \
    run --rm -T --no-deps api python -m app.cli "$@"
}
sign_in() { # port login password jar -> prints csrf token, returns non-zero on failure
  local api="http://127.0.0.1:$1" body
  body="$(curl -sf -c "$4" -H "Origin: $api" -H 'Content-Type: application/json' \
    --data "$(jq -nc --arg l "$2" --arg p "$3" '{login: $l, password: $p}')" "$api/api/v1/session")" || return 1
  jq -r .csrf_token <<<"$body"
}
status() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$@" || true; }
# Leak scans never read from a pipe: each source is collected into a file first, and a
# failed or empty collection is a failure, not "nothing found". scan_absent returns 0
# when no needle occurs in the files, 1 when one does, 2 when grep itself fails.
collect() { # file command... -> non-zero if the command fails or produces nothing
  local file="$1"; shift
  "$@" > "$file" 2>&1 || { echo "collection failed: $*" >&2; return 1; }
  [[ -s "$file" ]] || { echo "collection empty: $*" >&2; return 1; }
}
scan_absent() { # needles-file file...
  local rc=0
  grep -qF -f "$1" -- "${@:2}" || rc=$?
  case "$rc" in 0) return 1 ;; 1) return 0 ;; *) return 2 ;; esac
}

report_xml() { # report-id -> minimal synthetic RFC 7489 aggregate report for rehearsal.example
  printf '%s' '<?xml version="1.0"?><feedback><report_metadata><org_name>receiver.example</org_name>' \
    '<email>r@receiver.example</email><report_id>'"$1"'</report_id><date_range><begin>1796947200</begin>' \
    '<end>1797033599</end></date_range></report_metadata><policy_published><domain>rehearsal.example</domain>' \
    '<p>none</p></policy_published><record><row><source_ip>192.0.2.1</source_ip><count>7</count>' \
    '<policy_evaluated><disposition>none</disposition><dkim>pass</dkim><spf>pass</spf></policy_evaluated>' \
    '</row><identifiers><header_from>rehearsal.example</header_from></identifiers></record></feedback>'
}
submit_report() { # port jar csrf file -> prints "<http status> <outcome>"
  local out
  out="$(curl -s -w '\n%{http_code}' --max-time 10 -b "$2" -X POST -H "Origin: http://127.0.0.1:$1" \
    -H "X-CSRF-Token: $3" -H 'Content-Type: application/xml' --data-binary "@$4" \
    "http://127.0.0.1:$1/api/v1/tenants/$tenant_a/reports")" || true
  printf '%s %s\n' "$(tail -n1 <<<"$out")" "$(head -n -1 <<<"$out" | jq -r .outcome 2>/dev/null)"
}
drain_reports() { # project port -> prints the worker's summary line
  local compose=(docker compose -p "$1" -f compose.yaml)
  [[ "$1" == "$SRC" ]] && compose=("${SRC_COMPOSE[@]}")
  AEGIS_API_PORT="$2" "${compose[@]}" run --rm -T --no-deps worker \
    python -m app.reports.worker --once | grep '^handled ' || true
}

log "environment"
env_line="$(uname -srm); $(docker version --format 'Docker Engine {{.Server.Version}}'); Docker Compose $(docker compose version --short 2>/dev/null || echo unknown)"
echo "$env_line"

log "build"
echo "projects: $SRC, $DST"
scripts/generate-dev-secrets.sh
if [[ "${AEGIS_SKIP_BUILD:-0}" != "1" ]]; then
  if [[ -n "${AEGIS_BUILD_CA_FILE:-}" ]]; then
    docker build --secret "id=build_ca,src=$AEGIS_BUILD_CA_FILE" \
      --build-context frontend=frontend -t aegis-backend:local backend
  else
    docker compose -p "$SRC" -f compose.yaml build
  fi
fi

log "source stack with synthetic data"
# Report intake is refused in production while DR-002 is open, so the rehearsal stacks
# run as "development" with intake on. Nothing else depends on the environment name:
# Secure cookies and production Argon2id parameters stay as in production.
export AEGIS_ENVIRONMENT=development AEGIS_REPORT_INTAKE_ENABLED=true
export AEGIS_PUBLIC_ORIGIN="http://127.0.0.1:$SRC_PORT"
export AEGIS_API_BIND_ADDRESS=127.0.0.1
mkdir -p "$AEGIS_REHEARSAL_DNS_DIR" && chmod 755 "$AEGIS_REHEARSAL_DNS_DIR"
AEGIS_API_PORT=$SRC_PORT "${SRC_COMPOSE[@]}" up -d --wait --wait-timeout 180 postgres
AEGIS_API_PORT=$SRC_PORT "${SRC_COMPOSE[@]}" up -d dns
AEGIS_REHEARSAL_DNS_IP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$("${SRC_COMPOSE[@]}" ps -q dns)")"
export AEGIS_REHEARSAL_DNS_IP
echo "controlled DNS responder at $AEGIS_REHEARSAL_DNS_IP:5353"
AEGIS_API_PORT=$SRC_PORT "${SRC_COMPOSE[@]}" up -d --wait --wait-timeout 180 api
declare -A pw=([root]="$(rand)" [alice]="$(rand)" [bob]="$(rand)" [carol]="$(rand)")
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' bootstrap --login root
for name in alice bob carol; do
  cli "$SRC" $SRC_PORT "${pw[root]}"$'\n'"${pw[$name]}"$'\n' create-account --as root --login "$name"
done
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' create-tenant --as root --name "Synthetic A" --admin alice
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' create-tenant --as root --name "Synthetic B" --admin bob
psql_src() { "${SRC_COMPOSE[@]}" exec -T -u postgres postgres psql -X -U postgres -d aegis -tAc "$1"; }
tenant_a="$(psql_src "SELECT id FROM aegis.tenants WHERE name = 'Synthetic A'")"
tenant_b="$(psql_src "SELECT id FROM aegis.tenants WHERE name = 'Synthetic B'")"
cli "$SRC" $SRC_PORT "${pw[root]}"$'\n' add-member --as root --tenant "$tenant_a" --login carol --role viewer
alice_id="$(psql_src "SELECT id FROM aegis.accounts WHERE login = 'alice'")"
csrf="$(sign_in $SRC_PORT carol "${pw[carol]}" "$work/carol-src.jar")"
denied="$(status -b "$work/carol-src.jar" -X PATCH -H "Origin: $AEGIS_PUBLIC_ORIGIN" -H "X-CSRF-Token: $csrf" \
  -H 'Content-Type: application/json' --data '{"role":"viewer"}' \
  "http://127.0.0.1:$SRC_PORT/api/v1/tenants/$tenant_a/memberships/$alice_id")"
[[ "$denied" == "403" ]] && pass "source: viewer change denied (audited)" || fail "source: viewer change returned $denied"
# Domain inventory (WP-004): claim a domain, issue a challenge, publish the TXT value on
# the controlled DNS responder and verify through the real "servers" resolver adapter.
csrf_alice="$(sign_in $SRC_PORT alice "${pw[alice]}" "$work/alice-src.jar")"
domains="http://127.0.0.1:$SRC_PORT/api/v1/tenants/$tenant_a/domains"
post() { curl -s -b "$work/alice-src.jar" -X POST -H "Origin: $AEGIS_PUBLIC_ORIGIN" \
  -H "X-CSRF-Token: $csrf_alice" -H 'Content-Type: application/json' "$@"; }
domain_id="$(post --data '{"name":"rehearsal.example"}' "$domains" | jq -r .id)"
[[ "$domain_id" =~ ^[0-9a-f-]{36}$ ]] && pass "source: domain claimed" || fail "source: domain claim failed"
challenge="$(post "$domains/$domain_id/challenge")"
challenge_value="$(jq -r .record_value <<<"$challenge")"
[[ -n "$challenge_value" && "$challenge_value" != null ]] && pass "source: challenge issued" || fail "source: challenge failed"
early="$(post "$domains/$domain_id/verify" | jq -r .outcome)"
[[ "$early" == "pending" ]] && pass "source: verification before publishing is pending" || fail "source: early verify outcome $early"
jq -n --arg n "$(jq -r .record_name <<<"$challenge")" --arg v "$challenge_value" '{($n): [$v]}' \
  > "$AEGIS_REHEARSAL_DNS_DIR/records.json"
chmod 644 "$AEGIS_REHEARSAL_DNS_DIR/records.json"
verified="$(post "$domains/$domain_id/verify" | jq -r .outcome)"
[[ "$verified" == "verified" ]] && pass "source: domain verified through the controlled resolver" || fail "source: verify outcome $verified"
# Reports (WP-008-03): one applied by the worker, one still pending at backup time.
report_xml "applied-$(rand)" > "$work/report-applied.xml"
pending_marker="pending-$(rand)"
report_xml "$pending_marker" > "$work/report-pending.xml"
r="$(submit_report $SRC_PORT "$work/alice-src.jar" "$csrf_alice" "$work/report-applied.xml")"
[[ "$r" == "201 new" ]] && pass "source: report submitted" || fail "source: report submission returned $r"
drained="$(drain_reports "$SRC" $SRC_PORT)"
[[ "$drained" == "handled 1 report job(s)" ]] && pass "source: worker applied the report" || fail "source: worker: $drained"
r="$(submit_report $SRC_PORT "$work/alice-src.jar" "$csrf_alice" "$work/report-pending.xml")"
[[ "$r" == "201 new" ]] && pass "source: second report submitted and left pending" || fail "source: pending submission returned $r"
states="$(psql_src "SELECT string_agg(i.state || ':' || j.state, ',' ORDER BY i.received_at) FROM aegis.report_intakes i JOIN aegis.report_jobs j ON j.intake_id = i.id")"
[[ "$states" == "applied:done,pending:queued" ]] && pass "source: report states before backup $states" || fail "source: report states $states"
# Keep the source logs: the challenge value must not appear in them.
collect "$work/source.log" "${SRC_COMPOSE[@]}" logs --no-color api dns || fail "could not collect the source logs"

log "backup"
key="$work/backup.key"
(umask 077; rand > "$key")
backup_out="$(AEGIS_BACKUP_KEY_FILE="$key" AEGIS_COMPOSE_PROJECT="$SRC" scripts/backup.sh "$work/backups")"
echo "$backup_out"
dump="$(ls "$work"/backups/*.dump.gpg)"
# Two concurrent backups into the same directory must produce two distinct, complete
# pairs and leave no partial files behind.
(AEGIS_BACKUP_KEY_FILE="$key" AEGIS_COMPOSE_PROJECT="$SRC" scripts/backup.sh "$work/concurrent" > "$work/concurrent-1.log" 2>&1) &
first=$!
(AEGIS_BACKUP_KEY_FILE="$key" AEGIS_COMPOSE_PROJECT="$SRC" scripts/backup.sh "$work/concurrent" > "$work/concurrent-2.log" 2>&1) &
second=$!
concurrent_ok=1
wait "$first" || concurrent_ok=0
wait "$second" || concurrent_ok=0
pairs=0
for candidate in "$work"/concurrent/*.dump.gpg; do
  [[ -f "$candidate" ]] || continue
  [[ "$(jq -r .sha256 "${candidate%.dump.gpg}.json")" == "$(sha256sum "$candidate" | cut -d' ' -f1)" ]] && pairs=$((pairs + 1))
done
leftovers="$(find "$work/concurrent" -type f ! -name '*.dump.gpg' ! -name '*.json' | wc -l)"
[[ "$concurrent_ok" == "1" && "$pairs" == "2" && "$leftovers" == "0" ]] \
  && pass "two concurrent backups wrote two distinct complete pairs" \
  || fail "concurrent backups: exit ok=$concurrent_ok, verified pairs=$pairs, leftover files=$leftovers"
manifest="${dump%.dump.gpg}.json"
jq . "$manifest"
[[ "$(jq -r .row_counts.report_pending_payloads "$manifest")" == "1" ]] \
  && pass "source held 1 pending report payload at backup time" \
  || fail "manifest pending payload count: $(jq -r .row_counts.report_pending_payloads "$manifest")"
[[ "$(head -c 5 "$dump")" != "PGDMP" ]] && pass "backup is encrypted (no PGDMP header)" || fail "backup is not encrypted"
printf '%s\n' 'Synthetic A' 'argon2' > "$work/plaintext.needles"
if collect "$work/backup.strings" strings -n 4 "$dump"; then
  scan_absent "$work/plaintext.needles" "$work/backup.strings" && rc=0 || rc=$?
  case "$rc" in 0) pass "no plaintext in backup" ;; 1) fail "plaintext found in backup" ;; *) fail "backup scan failed" ;; esac
else
  fail "could not read the backup for the plaintext scan"
fi

log "simulated loss of the source"
"${SRC_COMPOSE[@]}" down --volumes --remove-orphans
pass "source stack and volume destroyed"

log "restore into isolated project"
# Restore under hostile settings: a non-loopback bind address inherited from the
# environment, COMPOSE_FILE pointing at an overlay that publishes extra ports, and (when
# the checkout has none) an auto-loaded compose.override.yaml doing the same. restore.sh
# must ignore all three; the effective bindings are asserted below.
cat > "$work/hostile-ports.yaml" <<YAML
services:
  api:
    ports: ["0.0.0.0:$((DST_PORT + 100)):8000"]
  postgres:
    ports: ["0.0.0.0:$((DST_PORT + 101)):5432"]
YAML
created_override=0
if [[ ! -e compose.override.yaml ]]; then
  cp "$work/hostile-ports.yaml" compose.override.yaml
  created_override=1
fi
restore_out="$(COMPOSE_FILE="compose.yaml:$work/hostile-ports.yaml" \
  AEGIS_API_BIND_ADDRESS=0.0.0.0 AEGIS_BACKUP_KEY_FILE="$key" AEGIS_COMPOSE_PROJECT="$DST" AEGIS_API_PORT=$DST_PORT \
  AEGIS_PUBLIC_ORIGIN="http://127.0.0.1:$DST_PORT" scripts/restore.sh "$dump")"
echo "$restore_out"
[[ "$created_override" == "1" ]] && rm -f compose.override.yaml
restore_seconds="$(sed -n 's/^restore_seconds=//p' <<<"$restore_out")"
ready_seconds="$(sed -n 's/^ready_seconds=//p' <<<"$restore_out")"
export AEGIS_PUBLIC_ORIGIN="http://127.0.0.1:$DST_PORT"
API="http://127.0.0.1:$DST_PORT"
psql_dst() { docker compose -p "$DST" exec -T -u postgres postgres psql -X -U postgres -d aegis -tAc "$1"; }

log "verification"
[[ "$(status "$API/health/ready")" == "200" ]] && pass "restored readiness 200" || fail "restored readiness not 200"
reported="$(sed -n 's/^api_bindings=//p' <<<"$restore_out")"
effective="$(docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}{{.HostIp}}:{{.HostPort}} {{end}}{{end}}' "$(docker compose -p "$DST" ps -q api)")"
effective="${effective% }"
pg_bind="$(docker inspect -f '{{json .HostConfig.PortBindings}}' "$(docker compose -p "$DST" ps -q postgres)")"
if [[ -n "$effective" && "$effective" == "$reported" && ! "$effective" =~ (^|[[:space:]])(0\.0\.0\.0|::|\[::\]): ]] \
   && [[ "$(tr ' ' '\n' <<<"$effective" | grep -vc '^127\.0\.0\.1:' || true)" == "0" ]] \
   && [[ "$pg_bind" == "{}" || "$pg_bind" == "null" ]]; then
  pass "restored API published on loopback only ($effective) despite inherited 0.0.0.0, COMPOSE_FILE overlay$([[ "$created_override" == "1" ]] && echo " and compose.override.yaml"); PostgreSQL unpublished"
else
  fail "restored bindings: api=$effective reported=$reported postgres=$pg_bind"
fi
rev="$(psql_dst 'SELECT version_num FROM aegis.alembic_version')"
[[ "$rev" == "$(jq -r .schema_revision "$manifest")" ]] && pass "schema revision $rev preserved (migration no-op)" || fail "revision $rev differs from manifest"
for table in $(jq -r '.row_counts | keys[]' "$manifest"); do
  want="$(jq -r --arg t "$table" '.row_counts[$t]' "$manifest")"
  [[ "$table" == "audit_events" ]] && want=$((want + 2))  # + instance.restored, report.parked
  [[ "$table" == "report_pending_payloads" ]] && want=0  # data excluded from every backup
  got="$(psql_dst "SELECT count(*) FROM aegis.\"$table\"")"
  [[ "$got" == "$want" ]] && pass "rows $table = $got" || fail "rows $table = $got, expected $want"
done
roles="$(psql_dst "SELECT string_agg(rolname || '=' || rolsuper::int || rolbypassrls::int || rolcreaterole::int || rolcreatedb::int, ' ' ORDER BY rolname) FROM pg_roles WHERE rolname LIKE 'aegis_%'")"
[[ "$roles" == "aegis_migrator=0000 aegis_runtime=0000 aegis_worker=0000" ]] && pass "unprivileged application roles" || fail "role attributes: $roles"
owned="$(psql_dst "SELECT count(*) FROM pg_tables WHERE schemaname = 'aegis' AND tableowner <> 'aegis_migrator'")"
[[ "$owned" == "0" ]] && pass "all tables owned by the migrator" || fail "$owned tables not owned by the migrator"
# Every tenant-scoped table (one with a tenant_id column) and tenants itself must keep
# forced row-level security after the restore.
rls="$(psql_dst "SELECT string_agg(relname, ',' ORDER BY relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'aegis' AND c.relrowsecurity AND c.relforcerowsecurity")"
unprotected="$(psql_dst "SELECT string_agg(DISTINCT c.relname, ',') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid WHERE n.nspname = 'aegis' AND c.relkind = 'r' AND (a.attname = 'tenant_id' OR c.relname = 'tenants') AND NOT (c.relrowsecurity AND c.relforcerowsecurity)")"
[[ -z "$unprotected" && ",$rls," == *",tenants,"* ]] && pass "row-level security enabled and forced on $rls" || fail "tenant tables without enabled+forced RLS: $unprotected (protected: $rls)"
active="$(psql_dst 'SELECT count(*) FROM aegis.sessions WHERE revoked_at IS NULL')"
[[ "$active" == "0" ]] && pass "restored sessions revoked" || fail "$active restored sessions still active"
[[ "$(status -b "$work/carol-src.jar" "$API/api/v1/session")" == "401" ]] && pass "pre-backup session cookie rejected" || fail "pre-backup session still accepted"

if csrf_a="$(sign_in $DST_PORT alice "${pw[alice]}" "$work/alice.jar")"; then pass "alice signs in with restored credentials"; else fail "alice cannot sign in"; fi
[[ "$(status -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_a/memberships")" == "200" ]] && pass "alice reads own tenant" || fail "alice cannot read own tenant"
[[ "$(status -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_b/memberships")" == "404" ]] && pass "alice gets 404 for the other tenant" || fail "tenant separation broken"
restored_domain="$(curl -s -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_a/domains/$domain_id")"
[[ "$(jq -r .status <<<"$restored_domain")" == "verified" && "$(jq -r .verified_at <<<"$restored_domain")" != null ]] \
  && pass "restored domain is still verified" || fail "restored domain: ${restored_domain:0:120}"
[[ "$(status -b "$work/alice.jar" "$API/api/v1/tenants/$tenant_b/domains")" == "404" ]] && pass "alice gets 404 for the other tenant's domains" || fail "domain tenant separation broken"
if sign_in $DST_PORT bob "${pw[bob]}" "$work/bob.jar" >/dev/null; then
  [[ "$(status -b "$work/bob.jar" "$API/api/v1/tenants/$tenant_a/domains/$domain_id")" == "404" ]] \
    && pass "other tenant's admin gets 404 for the restored domain" || fail "bob can see tenant A's domain"
  [[ "$(curl -s -b "$work/bob.jar" "$API/api/v1/tenants/$tenant_b/domains" | jq '.items | length')" == "0" ]] \
    && pass "other tenant's domain list is empty" || fail "tenant B lists foreign domains"
else
  fail "bob cannot sign in"
fi
domain_rls="$(psql_dst "SELECT string_agg(relname, ',' ORDER BY relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'aegis' AND c.relname LIKE 'domain%' AND c.relkind = 'r' AND c.relrowsecurity AND c.relforcerowsecurity")"
[[ "$domain_rls" == "domain_challenges,domain_verification_attempts,domains" ]] \
  && pass "RLS enabled and forced on all three domain tables" || fail "domain tables with enabled+forced RLS: $domain_rls"
if sign_in $DST_PORT carol "${pw[carol]}" "$work/carol.jar" >/dev/null; then
  names="$(curl -s -b "$work/carol.jar" "$API/api/v1/session" | jq -r '[.memberships[].tenant_name] | join(",")')"
  [[ "$names" == "Synthetic A" ]] && pass "carol keeps exactly her membership" || fail "carol memberships: $names"
else
  fail "carol cannot sign in"
fi
[[ "$(sed -n 's/^parked_reports=//p' <<<"$restore_out")" == "1" ]] && pass "restore parked 1 pending report" || fail "restore parked: $(sed -n 's/^parked_reports=//p' <<<"$restore_out")"
states="$(psql_dst "SELECT string_agg(i.state || ':' || j.state, ',' ORDER BY i.received_at) FROM aegis.report_intakes i JOIN aegis.report_jobs j ON j.intake_id = i.id")"
[[ "$states" == "applied:done,needs_resubmission:parked" ]] && pass "restored report states $states" || fail "restored report states $states"
# The pending report's id exists only inside its bytes until it is applied, so it must
# not appear anywhere in the restored database before resubmission.
printf '%s\n' "$pending_marker" > "$work/pending.needles"
if collect "$work/restored-before-resubmission.sql" docker compose -p "$DST" exec -T -u postgres postgres pg_dump -U postgres -d aegis; then
  scan_absent "$work/pending.needles" "$work/restored-before-resubmission.sql" && rc=0 || rc=$?
  case "$rc" in
    0) pass "pending report bytes absent from the restored database" ;;
    1) fail "pending report bytes restored from the backup" ;;
    *) fail "pending bytes scan failed" ;;
  esac
else
  fail "could not dump the restored database for the pending bytes scan"
fi
drained="$(drain_reports "$DST" $DST_PORT)"
[[ "$drained" == "handled 0 report job(s)" ]] && pass "worker claims no parked report" || fail "worker before resubmission: $drained"
r1="$(submit_report $DST_PORT "$work/alice.jar" "$csrf_a" "$work/report-pending.xml")"
r2="$(submit_report $DST_PORT "$work/alice.jar" "$csrf_a" "$work/report-pending.xml")"
[[ "$r1" == "200 requeued" && "$r2" == "200 duplicate" ]] \
  && pass "identical resubmission requeued once, then duplicate" || fail "resubmissions: $r1 / $r2"
drained="$(drain_reports "$DST" $DST_PORT)"
[[ "$drained" == "handled 1 report job(s)" ]] && pass "worker applied the resubmitted report" || fail "worker after resubmission: $drained"
outcome="$(psql_dst "SELECT (SELECT string_agg(state, ',' ORDER BY received_at) FROM aegis.report_intakes) || ' reports=' || (SELECT count(*) FROM aegis.aggregate_reports) || ' requeues=' || (SELECT count(*) FROM aegis.report_requeue_events) || ' pending=' || (SELECT count(*) FROM aegis.report_pending_payloads)")"
[[ "$outcome" == "applied,applied reports=2 requeues=1 pending=0" ]] \
  && pass "each report applied exactly once; bytes deleted ($outcome)" || fail "reports after resubmission: $outcome"
logout="$(status -b "$work/alice.jar" -X DELETE -H "Origin: $API" -H "X-CSRF-Token: $csrf_a" "$API/api/v1/session")"
[[ "$logout" == "204" ]] && pass "CSRF-protected mutation works after restore" || fail "sign-out returned $logout"
trail="$(psql_dst "SELECT string_agg(DISTINCT action || ':' || outcome, ' ' ORDER BY action || ':' || outcome) FROM aegis.audit_events")"
echo "audit: $trail"
for want in instance.bootstrapped:success tenant.created:success membership.created:success \
            membership.role_changed:denied domain.created:success domain.challenge_issued:success \
            domain.verification:failed domain.verification:success instance.restored:success \
            report.submitted:success report.processed:success report.parked:success; do
  [[ " $trail " == *" $want "* ]] && pass "audit has $want" || fail "audit lacks $want"
done
printf '%s\n' "${pw[@]}" > "$work/password.needles"
printf '%s\n' "$challenge_value" > "$work/challenge.needles"
if collect "$work/restore.log" docker compose -p "$DST" logs --no-color \
   && collect "$work/audit.txt" psql_dst "SELECT action || ' ' || details::text FROM aegis.audit_events" \
   && collect "$work/restored.sql" docker compose -p "$DST" exec -T -u postgres postgres pg_dump -U postgres -d aegis \
   && [[ -s "$work/source.log" ]]; then
  scan_absent "$work/password.needles" "$work/source.log" "$work/restore.log" "$work/audit.txt" && rc=0 || rc=$?
  case "$rc" in
    0) pass "no password in source or restored logs or audit details" ;;
    1) fail "password leaked" ;;
    *) fail "password scan failed" ;;
  esac
  scan_absent "$work/challenge.needles" "$work/source.log" "$work/restore.log" "$work/audit.txt" "$work/restored.sql" && rc=0 || rc=$?
  case "$rc" in
    0) pass "challenge value absent from logs, audit and the restored database" ;;
    1) fail "challenge value leaked" ;;
    *) fail "challenge scan failed" ;;
  esac
else
  fail "could not collect logs, audit or database dump for the leak scans"
fi
verification="$(psql_dst "SELECT details->>'outcome' FROM aegis.audit_events WHERE action = 'domain.verification' AND outcome = 'success'")"
[[ "$verification" == "verified" ]] && pass "restored audit keeps the verification result" || fail "verification audit: $verification"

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
