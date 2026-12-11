#!/usr/bin/env bash
# WP-008-11: the reports worker's health policy on a disposable Compose stack.
#
# Synthetic only (development environment, report intake enabled). Verifies:
#   1. `up --wait` with the reports profile succeeds: the worker becomes healthy through
#      its heartbeat check, not the image's HTTP check (the PO-031 failure)
#   2. the worker's effective health check is the heartbeat command
#   3. the heartbeat stays fresh while idle, and the check fails without one
#   4. a stop drains the loop: exit code 0 within the grace period, "report_worker_stopped"
# Tears the stack down afterwards unless KEEP_STACK=1. Expects the aegis-backend:local
# image (set AEGIS_SKIP_BUILD=1 to reuse it; AEGIS_BUILD_CA_FILE as in compose-smoke.sh).
set -euo pipefail
cd "$(dirname "$0")/../.."

PROJECT="${AEGIS_WORKER_HEALTH_PROJECT:-aegis-worker-health}"
export AEGIS_ENVIRONMENT=development AEGIS_REPORT_INTAKE_ENABLED=true
export AEGIS_API_PORT="${AEGIS_API_PORT:-8010}"
COMPOSE=(docker compose -p "$PROJECT" --profile reports)
failures=0

log()  { printf '\n== %s\n' "$*"; }
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failures=$((failures + 1)); }

cleanup() {
  if [[ "${KEEP_STACK:-0}" != "1" ]]; then
    "${COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

log "clean start (reports profile)"
scripts/generate-dev-secrets.sh
"${COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
if [[ "${AEGIS_SKIP_BUILD:-0}" != "1" ]]; then
  if [[ -n "${AEGIS_BUILD_CA_FILE:-}" ]]; then
    docker build --secret "id=build_ca,src=$AEGIS_BUILD_CA_FILE" \
      --build-context frontend=frontend -t aegis-backend:local backend
  else
    "${COMPOSE[@]}" build api
  fi
fi
if "${COMPOSE[@]}" up -d --wait --wait-timeout 180 postgres api worker; then
  pass "up --wait with the worker succeeded"
else
  fail "up --wait with the worker failed"
fi

worker_id="$("${COMPOSE[@]}" ps -q worker)"
status="$(docker inspect -f '{{.State.Health.Status}}' "$worker_id")"
[[ "$status" == "healthy" ]] && pass "worker health: healthy" || fail "worker health: $status"
check="$(docker inspect -f '{{json .Config.Healthcheck.Test}}' "$worker_id")"
[[ "$check" == '["CMD","python","-m","app.reports.worker","--health"]' ]] \
  && pass "worker uses the heartbeat check" || fail "worker health check: $check"
api_check="$(docker inspect -f '{{json .Config.Healthcheck.Test}}' "$("${COMPOSE[@]}" ps -q api)")"
grep -q 'health/live' <<<"$api_check" && pass "API keeps its HTTP liveness check" || fail "API health check: $api_check"

log "heartbeat"
first="$("${COMPOSE[@]}" exec -T worker stat -c %Y /tmp/aegis-worker.heartbeat)"
sleep 3
second="$("${COMPOSE[@]}" exec -T worker stat -c %Y /tmp/aegis-worker.heartbeat)"
(( second > first )) && pass "idle loop refreshes the heartbeat ($first -> $second)" || fail "heartbeat not refreshed ($first -> $second)"
"${COMPOSE[@]}" exec -T worker python -m app.reports.worker --health && pass "health command passes" || fail "health command failed"
# A heartbeat that does not exist (a loop that never ran) fails the check. Staleness
# against the lease-based limit is covered by tests/integration/test_report_worker.py.
if "${COMPOSE[@]}" exec -T -e AEGIS_REPORT_WORKER_HEARTBEAT_FILE=/tmp/never-written worker \
    python -m app.reports.worker --health 2>/dev/null; then
  fail "health passed without a heartbeat"
else
  pass "health fails without a heartbeat"
fi

log "stop drains the loop"
started=$SECONDS
"${COMPOSE[@]}" stop worker >/dev/null
elapsed=$((SECONDS - started))
code="$(docker inspect -f '{{.State.ExitCode}}' "$worker_id")"
[[ "$code" == "0" ]] && pass "worker exited 0 after SIGTERM" || fail "worker exit code $code"
(( elapsed < 25 )) && pass "stopped within the grace period (${elapsed}s)" || fail "stop took ${elapsed}s"
"${COMPOSE[@]}" logs --no-color worker | grep -q '"report_worker_stopped"' \
  && pass "worker logged report_worker_stopped" || fail "no report_worker_stopped log"

if (( failures > 0 )); then
  log "worker health FAILED ($failures failure(s))"
  "${COMPOSE[@]}" logs --no-color --tail 50 worker || true
  exit 1
fi
log "worker health PASSED"
