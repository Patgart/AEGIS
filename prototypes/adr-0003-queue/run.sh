#!/usr/bin/env bash
# ADR-0003 prototype runner (PO-023, P2-01 and P2-03).
#
# Provisions two disposable containers that only this run owns (PostgreSQL 18 and
# RabbitMQ 4.2, pinned by digest, published on random loopback ports), runs the
# safety self-check, then REPEATS runs of each variant per scenario, and removes
# only the containers carrying this run's label. Nothing pre-existing is used.
#
#   prototypes/adr-0003-queue/run.sh [OUT_DIR]      (REPEATS=3 by default)
#
# Exit status is non-zero if the self-check or any benchmark run fails.
set -euo pipefail
cd "$(dirname "$0")"

PG_IMAGE="postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328"
MQ_IMAGE="rabbitmq:4.2-alpine@sha256:260a1a45e055e8481ca5665bc4468e94b094200f6a58f11e3be0839adf702011"
PSYCOPG="psycopg[binary]==3.3.10"
PIKA="pika==1.5.1"
REPEATS="${REPEATS:-3}"
OUT="${1:-$(mktemp -d /tmp/adr3-bench.XXXXXX)}"
mkdir -p "$OUT"

RUN="adr3-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
LABEL="aegis.bench.run=$RUN"
existing="$(docker ps -aq --filter "label=$LABEL")" || { echo "cannot query Docker" >&2; exit 1; }
[[ -z "$existing" ]] || { echo "containers labelled $LABEL already exist" >&2; exit 1; }
for name in "$RUN-pg" "$RUN-mq"; do
  if docker container inspect "$name" >/dev/null 2>&1; then echo "$name exists" >&2; exit 1; fi
done

owned=0
cleanup() {
  [[ "$owned" == 1 ]] || return 0
  ids="$(docker ps -aq --filter "label=$LABEL")" || return 0
  [[ -z "$ids" ]] || docker rm -f $ids >/dev/null
}
trap cleanup EXIT
owned=1

PGPW="$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')"
MQPW="$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')"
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
PG="postgresql://postgres:$PGPW@$(docker port "$RUN-pg" 5432/tcp | head -n1)/postgres"
MQ="amqp://bench:$MQPW@$(docker port "$RUN-mq" 5672/tcp | head -n1)/%2F"
bench() { uv run -q --no-project --with "$PSYCOPG" --with "$PIKA" python -W ignore bench.py "$@"; }
psql_c() { docker exec "$RUN-pg" psql -U postgres -tAc "$1"; }
mqctl() { docker exec "$RUN-mq" rabbitmqctl -q "$@"; }

{
  echo "run: $RUN"
  echo "revision: $(git rev-parse HEAD 2>/dev/null || echo unknown)"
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
uv run -q --no-project --with "$PIKA" python - "$MQ" <<'PY'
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
scenario burst2k-cost20 --reports 2000 --cost 20 --workers 4
scenario burst20k-cost2 --reports 20000 --cost 2 --workers 8
echo "== results in $OUT (failures: $failures)"
exit "$failures"
