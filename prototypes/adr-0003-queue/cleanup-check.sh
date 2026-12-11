#!/usr/bin/env bash
# P2-01 (PO-024): prove run.sh removes only its own containers and volumes, on a
# successful run and on an interrupted (SIGTERM) run, and that a failed cleanup
# makes the run fail.
#
# Creates an unrelated container with a named and an anonymous volume, snapshots
# every Docker container and volume, runs run.sh (PROFILE=quick) to completion,
# then starts it again and interrupts it mid-run. After each run the container
# and volume sets must equal the snapshot exactly: nothing of the run is left and
# nothing unrelated is gone. Removes only the unrelated resources it created.
#
#   prototypes/adr-0003-queue/cleanup-check.sh [OUT_DIR]
set -euo pipefail
cd "$(dirname "$0")"
OUT="${1:-$(mktemp -d /tmp/adr3-cleanup.XXXXXX)}"
mkdir -p "$OUT"
LOG="$OUT/cleanup-check.txt"
: > "$LOG"
PG_IMAGE="postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328"
TAG="adr3-unrelated-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"

remove_unrelated() {
  docker rm -f -v "$TAG" >/dev/null 2>&1 || true
  docker volume rm "$TAG-vol" >/dev/null 2>&1 || true
}
trap remove_unrelated EXIT

docker volume create --label "aegis.cleanup-check=$TAG" "$TAG-vol" >/dev/null
docker run -d --name "$TAG" --label "aegis.cleanup-check=$TAG" --entrypoint sleep \
  -v "$TAG-vol:/data" -v /anon "$PG_IMAGE" infinity >/dev/null

containers() { docker ps -aq --no-trunc | sort; }
volumes() { docker volume ls -q | sort; }
containers > "$OUT/containers.before"
volumes > "$OUT/volumes.before"

failures=0
pass() { printf 'PASS  %s\n' "$*" | tee -a "$LOG"; }
fail() { printf 'FAIL  %s\n' "$*" | tee -a "$LOG"; failures=$((failures + 1)); }
compare() { # label
  containers > "$OUT/containers.after-$1"
  volumes > "$OUT/volumes.after-$1"
  if diff -u "$OUT/containers.before" "$OUT/containers.after-$1" >> "$LOG"; then
    pass "$1: container set unchanged (run's removed, unrelated present)"
  else fail "$1: container set changed"; fi
  if diff -u "$OUT/volumes.before" "$OUT/volumes.after-$1" >> "$LOG"; then
    pass "$1: volume set unchanged (run's anonymous volumes removed, unrelated present)"
  else fail "$1: volume set changed"; fi
  [[ "$(docker inspect -f '{{.State.Running}}' "$TAG")" == true ]] \
    && pass "$1: unrelated container still running" || fail "$1: unrelated container stopped"
}

echo "== successful run"
rc=0; PROFILE=quick REPEATS=1 ALLOW_DIRTY="${ALLOW_DIRTY:-0}" ./run.sh "$OUT/success" > "$OUT/success.log" 2>&1 || rc=$?
[[ "$rc" == 0 ]] && pass "successful run exit 0" || fail "successful run exit $rc (see success.log)"
grep -q '^cleanup: removed 2 containers and [1-9][0-9]* anonymous volumes' "$OUT/success/cleanup.txt" \
  && pass "successful run reported its cleanup: $(head -n1 "$OUT/success/cleanup.txt")" \
  || fail "successful run cleanup not reported"
compare success

echo "== interrupted run"
PROFILE=quick REPEATS=1 ALLOW_DIRTY="${ALLOW_DIRTY:-0}" ./run.sh "$OUT/interrupted" > "$OUT/interrupted.log" 2>&1 &
pid=$!
for _ in $(seq 1 120); do
  grep -q '^== self-check' "$OUT/interrupted.log" 2>/dev/null && break
  sleep 1
done
running="$(docker ps -q --filter label=aegis.bench.run | wc -l)"
[[ "$running" == 2 ]] && pass "interrupted run had its 2 containers up when signalled" \
  || fail "interrupted run had $running containers when signalled"
kill -TERM "$pid"
rc=0; wait "$pid" || rc=$?
[[ "$rc" == 143 ]] && pass "interrupted run exit 143 (SIGTERM)" || fail "interrupted run exit $rc"
grep -q '^cleanup: removed 2 containers' "$OUT/interrupted/cleanup.txt" \
  && pass "interrupted run reported its cleanup: $(head -n1 "$OUT/interrupted/cleanup.txt")" \
  || fail "interrupted run cleanup not reported"
compare interrupted

echo "== cleanup failure is propagated"
rc=0; CLEANUP_FAULT=1 PROFILE=quick REPEATS=1 ALLOW_DIRTY="${ALLOW_DIRTY:-0}" ./run.sh "$OUT/fault" > "$OUT/fault.log" 2>&1 || rc=$?
[[ "$rc" == 4 ]] && pass "run whose cleanup fails exits 4" || fail "run whose cleanup fails exited $rc"
grep -q '^cleanup FAILED' "$OUT/fault/cleanup.txt" && pass "cleanup failure recorded in cleanup.txt" || fail "cleanup failure not recorded"
compare fault

echo "== failures: $failures"
exit "$failures"
