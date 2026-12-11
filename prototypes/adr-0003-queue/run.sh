#!/usr/bin/env bash
# ADR-0003 prototype runner (PO-023/PO-024: P2-01, P2-03, P2-05).
#
# Provisions two disposable containers that only this run owns (PostgreSQL 18 and
# RabbitMQ 4.2, pinned by digest, published on random loopback ports), runs the
# safety self-check, the restore-and-resubmission check and REPEATS runs of each
# variant per scenario. On exit (success, failure or SIGINT/SIGTERM) it removes
# only the containers carrying this run's label together with their anonymous
# volumes, verifies they are gone, and fails if they are not.
#
#   prototypes/adr-0003-queue/run.sh [OUT_DIR]
#
#   REPEATS=3        runs per variant and scenario
#   PROFILE=full     full | quick (one small scenario, used by cleanup-check.sh)
#   ALLOW_DIRTY=0    refuse to run from a working tree with uncommitted changes
#   CLEANUP_FAULT=0  test hook: report cleanup failure (exit 4) after removing
#
# Exit status is non-zero if the self-check, any run or the cleanup fails.
set -euo pipefail
cd "$(dirname "$0")"

PG_IMAGE="postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328"
MQ_IMAGE="rabbitmq:4.2-alpine@sha256:260a1a45e055e8481ca5665bc4468e94b094200f6a58f11e3be0839adf702011"
PSYCOPG="psycopg[binary]==3.3.10"
PIKA="pika==1.5.1"
REPEATS="${REPEATS:-3}"
PROFILE="${PROFILE:-full}"
hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }

# Source revision and dirty state, taken before anything is written.
REV="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
CHANGED="$(git status --porcelain 2>/dev/null | wc -l)"
if [[ "$CHANGED" == 0 ]]; then DIRTY=no; else DIRTY="yes ($CHANGED paths)"; fi
if [[ "$DIRTY" != no && "${ALLOW_DIRTY:-0}" != 1 ]]; then
  echo "working tree has uncommitted changes; commit first or set ALLOW_DIRTY=1" >&2
  git status --porcelain >&2
  exit 1
fi
export BENCH_REVISION="$REV" BENCH_DIRTY="$DIRTY"

OUT="${1:-$(mktemp -d /tmp/adr3-bench.XXXXXX)}"
mkdir -p "$OUT"

RUN="adr3-$(hex 6)"
LABEL="aegis.bench.run=$RUN"
existing="$(docker ps -aq --filter "label=$LABEL")" || { echo "cannot query Docker" >&2; exit 1; }
[[ -z "$existing" ]] || { echo "containers labelled $LABEL already exist" >&2; exit 1; }
for name in "$RUN-pg" "$RUN-mq"; do
  if docker container inspect "$name" >/dev/null 2>&1; then echo "$name exists" >&2; exit 1; fi
done

# Cleanup: only containers with this run's label, with their anonymous volumes.
owned=0
cleanup() {
  [[ "$owned" == 1 ]] || return 0
  local ids vols left v
  ids="$(docker ps -aq --filter "label=$LABEL")" || { echo "cleanup: cannot list run containers" >&2; return 1; }
  [[ -n "$ids" ]] || { echo "cleanup: no containers to remove"; return 0; }
  # shellcheck disable=SC2086
  vols="$(docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}' $ids)" \
    || { echo "cleanup: cannot inspect run containers" >&2; return 1; }
  if [[ "${CLEANUP_FAULT:-0}" == 1 ]]; then # test hook for cleanup-check.sh: remove, then report failure
    # shellcheck disable=SC2086
    docker rm -f -v $ids >/dev/null; echo "cleanup: injected failure" >&2; return 1
  fi
  # shellcheck disable=SC2086
  docker rm -f -v $ids >/dev/null || { echo "cleanup: docker rm failed" >&2; return 1; }
  left="$(docker ps -aq --filter "label=$LABEL")" || return 1
  [[ -z "$left" ]] || { echo "cleanup: containers left: $left" >&2; return 1; }
  for v in $vols; do
    if docker volume inspect "$v" >/dev/null 2>&1; then echo "cleanup: volume left: $v" >&2; return 1; fi
  done
  echo "cleanup: removed $(wc -w <<<"$ids") containers and $(wc -w <<<"$vols") anonymous volumes of $RUN"
}
finish() {
  local rc=$?
  trap - EXIT INT TERM
  if ! cleanup 2>&1 | tee "$OUT/cleanup.txt" >&2 || ! grep -q '^cleanup: \(removed\|no containers\)' "$OUT/cleanup.txt"; then
    echo "cleanup FAILED" | tee -a "$OUT/cleanup.txt" >&2
    [[ "$rc" != 0 ]] || rc=4
  fi
  exit "$rc"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
owned=1

PGPW="$(hex 12)"
MQPW="$(hex 12)"
docker run -d --name "$RUN-pg" --label "$LABEL" --cpus 2 --memory 1g \
  -e POSTGRES_PASSWORD="$PGPW" -p 127.0.0.1::5432 "$PG_IMAGE" >/dev/null
docker run -d --name "$RUN-mq" --label "$LABEL" --cpus 1 --memory 512m \
  -p 127.0.0.1::5672 "$MQ_IMAGE" >/dev/null
for _ in $(seq 1 60); do
  docker exec "$RUN-pg" pg_isready -U postgres -h 127.0.0.1 >/dev/null 2>&1 \
    && docker exec "$RUN-mq" rabbitmq-diagnostics -q check_running >/dev/null 2>&1 && break
  sleep 2
done
docker exec "$RUN-mq" rabbitmqctl add_user bench "$MQPW" >/dev/null
docker exec "$RUN-mq" rabbitmqctl set_permissions -p / bench ".*" ".*" ".*" >/dev/null
PG_HOSTPORT="$(docker port "$RUN-pg" 5432/tcp | head -n1)"
PG="postgresql://postgres:$PGPW@$PG_HOSTPORT/postgres"
MQ="amqp://bench:$MQPW@$(docker port "$RUN-mq" 5672/tcp | head -n1)/%2F"
bench() { uv run -q --no-project --with "$PSYCOPG" --with "$PIKA" python -W ignore bench.py "$@"; }
psql_c() { docker exec -e PGOPTIONS="-c client_min_messages=warning" "$RUN-pg" psql -U postgres -v ON_ERROR_STOP=1 -tAc "$1"; }
mqctl() { docker exec "$RUN-mq" rabbitmqctl -q "$@"; }

{
  echo "run: $RUN"
  echo "revision: $REV"
  echo "dirty: $DIRTY"
  echo "profile: $PROFILE, repeats: $REPEATS"
  echo "host: $(uname -srm), $(nproc) CPUs, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo)"
  echo "docker: $(docker version --format '{{.Server.Version}}')"
  echo "postgres: $PG_IMAGE, --cpus 2 --memory 1g, $(psql_c 'SHOW server_version')"
  echo "rabbitmq: $MQ_IMAGE, --cpus 1 --memory 512m, $(mqctl version)"
  echo "clients: $PSYCOPG, $PIKA, $(uv run -q --no-project python --version)"
} | tee "$OUT/environment.txt"

failures=0
pass() { printf 'PASS  %s\n' "$*" | tee -a "$OUT/self-check.txt"; }
fail() { printf 'FAIL  %s\n' "$*" | tee -a "$OUT/self-check.txt"; failures=$((failures + 1)); }

echo "== self-check (unsafe targets refused, unrelated resources survive)"
psql_c "CREATE TABLE public.keep_me (x int); INSERT INTO public.keep_me VALUES (1);" >/dev/null
bench pg --pg "$PG" --reports 50 --workers 2 --cost 1 >/dev/null || fail "small pg run failed"
uv run -q --no-project --with "$PIKA" python -W ignore - "$MQ" <<'PY'
import sys, pika
c = pika.BlockingConnection(pika.URLParameters(sys.argv[1]))
c.channel().queue_declare("reports", durable=True)  # an unrelated, pre-existing queue
c.close()
PY
bench rabbit --pg "$PG" --amqp "$MQ" --reports 50 --workers 2 --cost 1 >/dev/null || fail "small rabbit run failed"
[[ "$(psql_c 'SELECT count(*) FROM public.keep_me')" == 1 ]] && pass "unrelated table survives" || fail "unrelated table changed"
mqctl list_queues name | grep -qx reports && pass "unrelated queue 'reports' survives" || fail "unrelated queue removed"
[[ "$(psql_c "SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'bench\_%'")" == 0 ]] \
  && pass "no bench schema left after runs" || fail "bench schema left behind"
mqctl list_queues name | grep -q '^bench\.' && fail "bench queue left behind" || pass "no bench queue left after runs"
rc=0; out="$(bench pg --pg "${PG/127.0.0.1/192.0.2.10}")" || rc=$?
[[ "$rc" == 3 && "$out" == *refused* ]] && pass "non-loopback target refused (exit 3)" || fail "non-loopback target: exit $rc"
psql_c "CREATE SCHEMA aegis" >/dev/null
rc=0; out="$(bench pg --pg "$PG")" || rc=$?
[[ "$rc" == 3 && "$out" == *AEGIS* ]] && pass "AEGIS-like database refused before setup (exit 3)" || fail "AEGIS-like database: exit $rc"
[[ "$(psql_c "SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'bench\_%'")" == 0 ]] \
  && pass "refused run created nothing" || fail "refused run created a schema"
psql_c "DROP SCHEMA aegis" >/dev/null

# P2-05: back up with pending bytes excluded, restore into a fresh database,
# park the byte-less intakes, resubmit concurrently, verify one requeue and one
# effect each. Source schema and restore database are this run's and dropped.
echo "== restore and resubmission ($REPEATS repeats)"
restore_case() { # index
  local i="$1" prep="$OUT/restore-prepare-$i.json" ver="$OUT/restore-verify-$i.json" rc=0 schema db
  bench restore-prepare --pg "$PG" --reports 400 > "$prep" || { echo "FAIL  restore #$i: prepare"; failures=$((failures + 1)); return; }
  schema="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["schema"])' "$prep")"
  [[ "$schema" =~ ^bench_[0-9a-f]{12}$ ]] || { echo "FAIL  restore #$i: schema"; failures=$((failures + 1)); return; }
  db="restore_${schema#bench_}"
  docker exec "$RUN-pg" pg_dump -U postgres -n "$schema" \
    --exclude-table-data="$schema.pending_payload" -Fc -f "/tmp/$schema.dump"
  docker exec "$RUN-pg" pg_restore -l "/tmp/$schema.dump" > "$OUT/restore-toc-$i.txt"
  if grep -q 'TABLE DATA .* pending_payload' "$OUT/restore-toc-$i.txt"; then
    echo "FAIL  restore #$i: backup holds pending_payload data"; failures=$((failures + 1))
  fi
  psql_c "CREATE DATABASE $db" >/dev/null
  docker exec "$RUN-pg" pg_restore -U postgres -d "$db" --exit-on-error "/tmp/$schema.dump"
  bench restore-verify --pg "postgresql://postgres:$PGPW@$PG_HOSTPORT/$db" --schema "$schema" \
    --reports 400 --workers 4 --clients 8 --cost 2 > "$ver" || rc=$?
  if [[ "$rc" == 0 ]]; then echo "ok    restore #$i"; else echo "FAIL  restore #$i (exit $rc)"; failures=$((failures + 1)); fi
  psql_c "DROP DATABASE $db" >/dev/null
  psql_c "DROP SCHEMA \"$schema\" CASCADE" >/dev/null
  docker exec "$RUN-pg" rm -f "/tmp/$schema.dump"
}
for i in $(seq 1 "$REPEATS"); do restore_case "$i"; done

echo "== benchmark runs ($REPEATS repeats)"
scenario() { # name args...
  local name="$1"; shift
  for mode in pg rabbit; do
    for i in $(seq 1 "$REPEATS"); do
      local file="$OUT/$name-$mode-$i.json" rc=0
      bench "$mode" --pg "$PG" --amqp "$MQ" "$@" > "$file" || rc=$?
      if [[ "$rc" == 0 ]]; then echo "ok    $name $mode #$i"; else echo "FAIL  $name $mode #$i (exit $rc)"; failures=$((failures + 1)); fi
    done
  done
}
if [[ "$PROFILE" == quick ]]; then
  scenario quick --reports 200 --cost 1 --workers 4
else
  scenario burst2k-cost20 --reports 2000 --cost 20 --workers 4
  scenario burst20k-cost2 --reports 20000 --cost 2 --workers 8
fi
echo "== results in $OUT (failures: $failures)"
exit "$failures"
