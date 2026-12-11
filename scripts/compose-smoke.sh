#!/usr/bin/env bash
# WP-001 / AC-01 foundation smoke test for the Compose core profile.
#
# Starts the stack from a clean volume, then verifies:
#   1. migration completes and readiness becomes healthy
#   2. a second migration run exits 0 and leaves exactly one current revision
#   3. PostgreSQL publishes no host port; the API binds to loopback only
#   4. the API runs as a non-root user, and runtime/migrator identities are separate
#   5. with PostgreSQL stopped, readiness returns 503 while liveness stays 200
#   6. after PostgreSQL restarts, readiness recovers without restarting the API
#   7. operator bootstrap runs once, sign-in issues a session, mutations need CSRF
#      (WP-003, AC-03 subset)
#   8. a tenant admin creates a domain and a challenge; with no resolver configured,
#      verification answers 503 dns_unavailable (WP-004)
#   9. the built UI is served at the API origin root with fingerprinted, immutable
#      assets, and unknown API paths still return the JSON error envelope
# Tears the stack and its volume down afterwards unless KEEP_STACK=1.
set -euo pipefail
cd "$(dirname "$0")/.."

API="http://127.0.0.1:${AEGIS_API_PORT:-8000}"
COMPOSE=(docker compose -p "${AEGIS_SMOKE_PROJECT:-aegis-smoke}")
failures=0

log()  { printf '\n== %s\n' "$*"; }
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failures=$((failures + 1)); }
status_of() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$API$1" || true; }

wait_for_status() { # path expected timeout_seconds
  local deadline=$((SECONDS + $3)) code
  while (( SECONDS < deadline )); do
    code="$(status_of "$1")"
    [[ "$code" == "$2" ]] && return 0
    sleep 1
  done
  return 1
}

cleanup() {
  if [[ "${KEEP_STACK:-0}" != "1" ]]; then
    "${COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

log "environment"
uname -srm
docker version --format 'Docker Engine {{.Server.Version}}'
docker compose version

log "clean start"
scripts/generate-dev-secrets.sh
"${COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
if [[ -n "${AEGIS_BUILD_CA_FILE:-}" ]]; then
  # Builds behind a TLS-intercepting proxy: pass its CA as a BuildKit secret.
  docker build --secret "id=build_ca,src=$AEGIS_BUILD_CA_FILE" \
    --build-context frontend=frontend -t aegis-backend:local backend
else
  "${COMPOSE[@]}" build
fi
"${COMPOSE[@]}" up -d --wait --wait-timeout 180 postgres api

if wait_for_status /health/ready 200 60; then pass "readiness 200 after first start"; else fail "readiness not 200 after start"; fi
[[ "$(status_of /health/live)" == "200" ]] && pass "liveness 200" || fail "liveness not 200"

log "repeat migration"
if "${COMPOSE[@]}" run --rm --no-deps migrate; then pass "second migration exited 0"; else fail "second migration failed"; fi
revisions="$("${COMPOSE[@]}" exec -T -u postgres postgres psql -U postgres -d aegis -tAc 'SELECT count(*) || '"'"':'"'"' || string_agg(version_num, '"'"','"'"') FROM aegis.alembic_version')"
echo "alembic_version: $revisions"
[[ "$revisions" == 1:* ]] && pass "exactly one current revision" || fail "unexpected revisions: $revisions"

log "port inventory"
published="$(docker ps --filter "label=com.docker.compose.project=${AEGIS_SMOKE_PROJECT:-aegis-smoke}" --format '{{.Names}} {{.Ports}}')"
echo "$published"
pg_ports="$(docker inspect -f '{{json .HostConfig.PortBindings}}' "$("${COMPOSE[@]}" ps -q postgres)")"
[[ "$pg_ports" == "{}" || "$pg_ports" == "null" ]] && pass "postgres publishes no host port" || fail "postgres port bindings: $pg_ports"
api_bind="$("${COMPOSE[@]}" port api 8000)"
[[ "$api_bind" == 127.0.0.1:* ]] && pass "api bound to loopback ($api_bind)" || fail "api bind is $api_bind"
if grep -E '0\.0\.0\.0:|\[::\]:' <<<"$published"; then fail "a port is published on all interfaces"; else pass "no port on all interfaces"; fi

log "identities"
api_uid="$("${COMPOSE[@]}" exec -T api id -u)"
[[ "$api_uid" != "0" ]] && pass "api runs as uid $api_uid" || fail "api runs as root"
api_db_user="$("${COMPOSE[@]}" exec -T api printenv AEGIS_DB_USER)"
[[ "$api_db_user" == "aegis_runtime" ]] && pass "api uses runtime role" || fail "api uses $api_db_user"
if "${COMPOSE[@]}" exec -T api test -e /run/secrets/aegis_db_migrator_password; then
  fail "api can see migrator secret"
else
  pass "api has no migrator secret"
fi
if "${COMPOSE[@]}" exec -T api test -e /run/secrets/aegis_db_worker_password; then
  fail "api can see worker secret"
else
  pass "api has no worker secret"
fi
roles="$("${COMPOSE[@]}" exec -T -u postgres postgres psql -U postgres -d aegis -tAc \
  "SELECT string_agg(rolname || '=' || rolsuper::int || rolbypassrls::int || rolcreaterole::int || rolcreatedb::int, ' ' ORDER BY rolname) FROM pg_roles WHERE rolname LIKE 'aegis_%'")"
echo "roles (super,bypassrls,createrole,createdb): $roles"
[[ "$roles" == "aegis_migrator=0000 aegis_runtime=0000 aegis_worker=0000" ]] && pass "unprivileged application roles" || fail "role attributes: $roles"
# WP-008-08: only the worker role may run the cross-tenant report worker functions.
worker_fns="$("${COMPOSE[@]}" exec -T -u postgres postgres psql -U postgres -d aegis -tAc \
  "SELECT string_agg(r || ':' || has_function_privilege(r, f, 'EXECUTE')::int, ' ' ORDER BY r, f) FROM unnest(ARRAY['aegis_runtime', 'aegis_worker']) r, unnest(ARRAY['aegis.report_job_claim(text,int)', 'aegis.report_expiry_lock(int,int)', 'aegis.report_pending_overdue(int)']) f")"
[[ "$worker_fns" == "aegis_runtime:0 aegis_runtime:0 aegis_runtime:0 aegis_worker:1 aegis_worker:1 aegis_worker:1" ]] \
  && pass "only the worker role executes the report worker functions" || fail "worker function privileges: $worker_fns"

log "database outage"
"${COMPOSE[@]}" stop postgres
if wait_for_status /health/ready 503 30; then pass "readiness 503 while postgres stopped"; else fail "readiness did not fail"; fi
[[ "$(status_of /health/live)" == "200" ]] && pass "liveness stays 200 during outage" || fail "liveness failed during outage"
body="$(curl -s --max-time 5 "$API/health/ready" || true)"
[[ "$body" == '{"status":"not_ready"}' ]] && pass "readiness body is generic" || fail "readiness body: $body"

log "recovery"
"${COMPOSE[@]}" start postgres
if wait_for_status /health/ready 200 60; then pass "readiness recovers after postgres restart"; else fail "readiness did not recover"; fi
api_restarts="$(docker inspect -f '{{.RestartCount}}' "$("${COMPOSE[@]}" ps -q api)")"
[[ "$api_restarts" == "0" ]] && pass "api was not restarted" || fail "api restarted $api_restarts times"

log "identity (WP-003)"
admin_pw="smoke-$(head -c 12 /dev/urandom | base64 | tr -d '/+=')"
if printf '%s\n' "$admin_pw" | "${COMPOSE[@]}" run --rm -T --no-deps api python -m app.cli bootstrap --login smoke-admin; then
  pass "bootstrap created instance admin"
else
  fail "bootstrap failed"
fi
set +e
printf '%s\n' "$admin_pw" | "${COMPOSE[@]}" run --rm -T --no-deps api python -m app.cli bootstrap --login other >/dev/null 2>&1
second=$?
set -e
[[ "$second" == "3" ]] && pass "second bootstrap refused (exit 3)" || fail "second bootstrap exit $second"
jar="$(mktemp)"
login_code="$(curl -s -o /tmp/aegis-smoke-login.json -w '%{http_code}' -c "$jar" -H "Origin: $API" \
  -H 'Content-Type: application/json' --data "{\"login\":\"smoke-admin\",\"password\":\"$admin_pw\"}" "$API/api/v1/session")"
[[ "$login_code" == "200" ]] && pass "sign-in 200" || fail "sign-in returned $login_code"
grep -q '__Host-aegis_session' "$jar" && pass "session cookie uses __Host- prefix" || fail "session cookie missing"
session_code="$(curl -s -o /dev/null -w '%{http_code}' -b "$jar" "$API/api/v1/session")"
[[ "$session_code" == "200" ]] && pass "GET /api/v1/session with cookie 200" || fail "session lookup $session_code"
nocsrf="$(curl -s -o /dev/null -w '%{http_code}' -b "$jar" -X DELETE -H "Origin: $API" "$API/api/v1/session")"
[[ "$nocsrf" == "403" ]] && pass "sign-out without CSRF token 403" || fail "sign-out without CSRF returned $nocsrf"
csrf="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["csrf_token"])' /tmp/aegis-smoke-login.json)"
logout="$(curl -s -o /dev/null -w '%{http_code}' -b "$jar" -X DELETE -H "Origin: $API" -H "X-CSRF-Token: $csrf" "$API/api/v1/session")"
[[ "$logout" == "204" ]] && pass "sign-out with CSRF token 204" || fail "sign-out returned $logout"
after="$(curl -s -o /dev/null -w '%{http_code}' -b "$jar" "$API/api/v1/session")"
[[ "$after" == "401" ]] && pass "revoked session 401" || fail "revoked session returned $after"
rm -f "$jar" /tmp/aegis-smoke-login.json
# PO-012: the session must be committed before the sign-in response, so a request sent
# immediately after it through the deployed listener always sees the session.
immediate_fail=0
for _ in $(seq 1 25); do
  jar="$(mktemp)"
  curl -s -o /dev/null -c "$jar" -H "Origin: $API" -H 'Content-Type: application/json' \
    --data "{\"login\":\"smoke-admin\",\"password\":\"$admin_pw\"}" "$API/api/v1/session"
  [[ "$(curl -s -o /dev/null -w '%{http_code}' -b "$jar" "$API/api/v1/session")" == "200" ]] || immediate_fail=$((immediate_fail + 1))
  rm -f "$jar"
done
[[ "$immediate_fail" == "0" ]] && pass "25 sign-ins each followed immediately by an authenticated request" || fail "$immediate_fail of 25 immediate follow-up requests were not authenticated"
# Argon2id holds 64 MiB per verification: parallel sign-ins must not exhaust the
# API memory limit (found while measuring AC-10). Distinct logins avoid the lockout.
restarts_before="$(docker inspect -f '{{.RestartCount}}' "$("${COMPOSE[@]}" ps -q api)")"
for i in $(seq 1 12); do
  curl -s -o /dev/null --max-time 60 -H "Origin: $API" -H 'Content-Type: application/json' \
    --data "{\"login\":\"burst-$i\",\"password\":\"not-the-password-$i\"}" "$API/api/v1/session" &
done
wait
restarts_after="$(docker inspect -f '{{.RestartCount}}' "$("${COMPOSE[@]}" ps -q api)")"
oom="$(docker inspect -f '{{.State.OOMKilled}}' "$("${COMPOSE[@]}" ps -q api)")"
[[ "$restarts_after" == "$restarts_before" && "$oom" == "false" && "$(status_of /health/ready)" == "200" ]] \
  && pass "12 parallel sign-ins: API not restarted or OOM-killed, still ready" \
  || fail "parallel sign-ins: restarts $restarts_before -> $restarts_after, OOMKilled=$oom"
if "${COMPOSE[@]}" logs --no-color api | grep -qF "$admin_pw"; then fail "password found in API logs"; else pass "password absent from API logs"; fi

log "domains (WP-004)"
tenant_out="$(printf '%s\n' "$admin_pw" | "${COMPOSE[@]}" run --rm -T --no-deps api python -m app.cli create-tenant --as smoke-admin --name Smoke --admin smoke-admin)"
tenant_id="$(grep -oE '[0-9a-f-]{36}' <<<"$tenant_out" | head -n 1)"
[[ -n "$tenant_id" ]] && pass "tenant created" || fail "tenant creation: $tenant_out"
jar="$(mktemp)"
curl -s -o /tmp/aegis-smoke-login.json -c "$jar" -H "Origin: $API" -H 'Content-Type: application/json' \
  --data "{\"login\":\"smoke-admin\",\"password\":\"$admin_pw\"}" "$API/api/v1/session" >/dev/null
csrf="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["csrf_token"])' /tmp/aegis-smoke-login.json)"
dom="$(curl -s -b "$jar" -H "Origin: $API" -H "X-CSRF-Token: $csrf" -H 'Content-Type: application/json' \
  --data '{"name":"Smoke.Example."}' "$API/api/v1/tenants/$tenant_id/domains")"
domain_id="$(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); print(d["id"] if d.get("name")=="smoke.example" else "")' "$dom" 2>/dev/null || true)"
[[ -n "$domain_id" ]] && pass "domain created and normalized" || fail "domain create: ${dom:0:120}"
ch_code="$(curl -s -o /dev/null -w '%{http_code}' -b "$jar" -X POST -H "Origin: $API" -H "X-CSRF-Token: $csrf" "$API/api/v1/tenants/$tenant_id/domains/$domain_id/challenge")"
[[ "$ch_code" == "201" ]] && pass "challenge issued" || fail "challenge returned $ch_code"
verify="$(curl -s -w ' %{http_code}' -b "$jar" -X POST -H "Origin: $API" -H "X-CSRF-Token: $csrf" "$API/api/v1/tenants/$tenant_id/domains/$domain_id/verify")"
grep -q '"code":"dns_unavailable"' <<<"$verify" && [[ "$verify" == *" 503" ]] \
  && pass "no resolver configured: verify answers 503 dns_unavailable" || fail "verify: ${verify:0:120}"
rm -f "$jar" /tmp/aegis-smoke-login.json

log "user interface (WP-002 integration)"
ui_headers="$(mktemp)"
ui_code="$(curl -s -D "$ui_headers" -o /tmp/aegis-smoke-index.html -w '%{http_code}' "$API/")"
[[ "$ui_code" == "200" ]] && pass "UI root 200" || fail "UI root returned $ui_code"
grep -qi '^content-type: text/html' "$ui_headers" && pass "UI root is HTML" || fail "UI root content type"
grep -qi '^content-security-policy: .*frame-ancestors' "$ui_headers" && pass "UI root sends CSP" || fail "UI root has no CSP"
asset="$(grep -oE '/assets/[A-Za-z0-9._-]+\.js' /tmp/aegis-smoke-index.html | head -n 1)"
if [[ -n "$asset" ]]; then
  asset_headers="$(curl -s -D - -o /dev/null "$API$asset")"
  grep -q '^HTTP/[0-9.]* 200' <<<"$asset_headers" && pass "UI asset $asset 200" || fail "UI asset $asset not 200"
  grep -qi '^cache-control: .*immutable' <<<"$asset_headers" && pass "UI asset is immutable" || fail "UI asset cache headers"
else
  fail "no fingerprinted script in index.html"
fi
api404="$(curl -s "$API/api/v1/does-not-exist")"
grep -q '"code":"not_found"' <<<"$api404" && pass "unknown API path keeps JSON 404" || fail "unknown API path returned: ${api404:0:80}"
rm -f "$ui_headers" /tmp/aegis-smoke-index.html

log "api log sample (structured JSON)"
"${COMPOSE[@]}" logs --no-color --tail 5 api

if (( failures > 0 )); then
  log "smoke FAILED ($failures failure(s))"
  "${COMPOSE[@]}" logs --no-color --tail 50 || true
  exit 1
fi
log "smoke PASSED"
