#!/usr/bin/env bash
# DISPOSABLE WP-001 DISCOVERY PROBE RUNNER - not product tooling.
# Replays the discovery probes from a clean checkout into a scratch directory.
# Usage: AEGIS_PROBE_DISPOSABLE=1 replay.sh <evidence-dir-in-clean-checkout> <scratch-dir> <log-dir>
# Requires: docker (engine + compose), python3 with pip, uv, a Node 26 binary in $NODE26_BIN
# (directory containing node/npm/npx), network access to PyPI and the npm registry.
# Synthetic data only. Containers get no route to the internet (internal network).
#
# Safety (F-006/F-008, COORD-20261214-PO-004/PO-005): run only on a disposable Docker host. The runner
#  - refuses to start unless AEGIS_PROBE_DISPOSABLE=1 is set;
#  - refuses if a required tool is missing, the Docker daemon or Compose plugin is unreachable,
#    or any Docker inventory command fails (failure is never read as "no resources");
#  - uses a unique Compose project per run (aegisprobe-<epoch>-<pid>-<random>, or
#    AEGIS_PROBE_PROJECT if given) and only ever tears down that project;
#  - refuses if any container, volume or network already carries that project label;
#  - refuses scratch/log paths that exist and are non-empty, are symlinks, are "/" or $HOME,
#    or lie inside the checkout.
# All refusals happen before any Docker resource is created or removed.
set -u
refuse(){ echo "REFUSED: $*" >&2; exit 64; }
[ "$#" -eq 3 ] || refuse "usage: AEGIS_PROBE_DISPOSABLE=1 $0 <evidence-dir> <scratch-dir> <log-dir>"
[ "${AEGIS_PROBE_DISPOSABLE:-}" = "1" ] || refuse "set AEGIS_PROBE_DISPOSABLE=1 to confirm this Docker host is disposable"
[ -d "$1" ] || refuse "evidence dir not found: $1"
EV=$(cd "$1" && pwd -P)
REPO_ROOT=$(git -C "$EV" rev-parse --show-toplevel 2>/dev/null) || refuse "evidence dir is not inside a git checkout"
check_out_dir(){
  local d=$1 abs parent
  [ -L "$d" ] && refuse "$d is a symlink"
  parent=$(dirname -- "$d"); [ -d "$parent" ] || refuse "parent of $d does not exist"
  parent=$(cd "$parent" && pwd -P); abs="${parent%/}/$(basename -- "$d")"
  local home; home=$(cd "$HOME" 2>/dev/null && pwd -P || printf '%s' "$HOME")
  case "$abs" in /|/.|/..|"$home"|"$HOME") refuse "unsafe path $abs";; esac
  case "$abs/" in "$REPO_ROOT"/*) refuse "$abs is inside the checkout $REPO_ROOT";; esac
  if [ -e "$abs" ]; then
    [ -d "$abs" ] || refuse "$abs exists and is not a directory"
    [ -z "$(ls -A "$abs")" ] || refuse "$abs exists and is not empty"
  fi
  printf '%s' "$abs"
}
SCR=$(check_out_dir "$2") || exit 64
LOGS=$(check_out_dir "$3") || exit 64
[ "$SCR" != "$LOGS" ] || refuse "scratch and log dirs must differ"
PROJECT=${AEGIS_PROBE_PROJECT:-aegisprobe-$(date +%s)-$$-$RANDOM}
[[ "$PROJECT" =~ ^aegisprobe-[a-z0-9-]+$ ]] || refuse "project name must match ^aegisprobe-[a-z0-9-]+$"
# Prerequisites (F-008): every tool the run needs must be present and working before anything
# is created. A failed check refuses; it never falls through to the run.
for tool in docker python3 pip uv curl timeout; do
  command -v "$tool" >/dev/null 2>&1 || refuse "required tool not found: $tool"
done
[ -n "${NODE26_BIN:-}" ] && [ -x "$NODE26_BIN/node" ] && [ -x "$NODE26_BIN/npm" ] \
  || refuse "NODE26_BIN must name a directory containing node and npm"
docker info --format '{{.ServerVersion}}' >/dev/null 2>&1 || refuse "Docker daemon not reachable (docker info failed)"
docker compose version >/dev/null 2>&1 || refuse "docker compose plugin not available"
# Inventory (F-006/F-008): the run's Compose project must not own any container, volume or
# network yet. An inventory command that fails is treated as "unknown", never as "empty".
for kind in container volume network; do
  if [ "$kind" = container ]; then found=$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT")
  else found=$(docker "$kind" ls -q --filter "label=com.docker.compose.project=$PROJECT"); fi
  rc=$?
  [ "$rc" -eq 0 ] || refuse "docker $kind inventory failed (exit $rc); cannot prove project $PROJECT is unused"
  [ -z "$found" ] || refuse "existing $kind(s) already use Compose project $PROJECT: $(echo $found | tr '\n' ' ')"
done
# From here on, everything labelled with $PROJECT was created by this run. Every Compose call
# passes -p "$PROJECT" explicitly, so teardown (down -v) can only reach this run's resources;
# the compose file's own "name: aegisprobe" is never used.
compose(){ docker compose -p "$PROJECT" "$@"; }
mkdir -p "$SCR" "$LOGS"
export COMPOSE_PROJECT_NAME=$PROJECT
echo "Compose project for this run: $PROJECT"
LOG=/dev/null
section(){ LOG="$LOGS/$1.log"; : > "$LOG"; echo "### $1 — started $(date -u +%FT%TZ)" | tee -a "$LOG"; }
step(){ local t; t=$(date -u +%FT%TZ); echo "--- [$t] \$ $*" >> "$LOG"; "$@" >> "$LOG" 2>&1; local rc=$?; echo "--- exit=$rc" >> "$LOG"; echo "[$t] exit=$rc :: $*"; return 0; }
note(){ echo "# $*" | tee -a "$LOG"; }

section 00-environment
step git -C "$EV" rev-parse HEAD
step git -C "$EV" status --porcelain
step uname -a
step docker version --format '{{.Server.Version}} / client {{.Client.Version}}'
step docker compose version
step python3 -V
step uv --version
step "$NODE26_BIN/node" -v
for i in python:3.14-slim postgres:18 valkey/valkey:9 caddy:2; do step docker image inspect "$i" --format '{{.RepoTags}} {{index .RepoDigests 0}}'; done

# ---------- backend: Django 6.1 and 5.2 LTS on the same Python 3.14 / DRF tuple ----------
BK="$SCR/backend"; rm -rf "$BK"; cp -r "$EV/probe-backend" "$BK"
ST="$SCR/stack"; rm -rf "$ST"; mkdir -p "$ST"
cp "$EV/probe-stack/compose.probe.yaml.txt" "$ST/compose.yaml"
cp "$EV/probe-stack/compose.proxy.probe.yaml.txt" "$ST/compose.proxy.yaml"
cp "$EV/probe-stack/Caddyfile" "$ST/Caddyfile"
dc(){ compose -f "$ST/compose.yaml" "$@"; }

for V in django61:requirements.lock.probe django52:requirements-django52.lock.probe; do
  TAG=${V%%:*}; LOCK=${V#*:}; export PROBE_TAG=$TAG
  section "10-backend-$TAG"
  step sha256sum "$BK/$LOCK"
  step pip download --no-deps --only-binary=:all: --platform manylinux_2_34_x86_64 --platform manylinux_2_28_x86_64 \
       --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 --python-version 3.14 --require-hashes \
       -r "$BK/$LOCK" -d "$BK/wheels-$TAG"
  step docker build -f "$BK/Dockerfile.probe" -t "aegis-probe-py:$TAG" --build-arg WHEELS="wheels-$TAG" --build-arg LOCK="$LOCK" "$BK"
  step docker image inspect "aegis-probe-py:$TAG" --format '{{.Id}}'
  step dc up -d --wait db broker
  step dc run --rm --no-deps -T app python -c "import sys,django,rest_framework,celery,kombu,redis,psycopg,drf_spectacular as s;print(sys.version.split()[0],django.__version__,rest_framework.__version__,celery.__version__,kombu.__version__,redis.__version__,psycopg.__version__,s.__version__)"
  step dc run --rm -T app python manage.py check
  step dc run --rm -T app python manage.py check --deploy
  step dc run --rm -T app python manage.py migrate --noinput
  step dc run --rm -T app python manage.py makemigrations --check --dry-run
  step dc run --rm -T app python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yaml
  step dc up -d --wait app
  sleep 3
  step dc exec -T app python -c "import urllib.request as u;print(u.urlopen('http://127.0.0.1:8000/api/v1/ping').read())"
  step dc down -v
  section "11-pip-audit-$TAG"
  [ -x "$SCR/auditenv/bin/pip-audit" ] || { uv venv -q "$SCR/auditenv" && VIRTUAL_ENV="$SCR/auditenv" uv pip install -q pip-audit==2.10.1; }
  step "$SCR/auditenv/bin/pip-audit" --version
  step "$SCR/auditenv/bin/pip-audit" --require-hashes --disable-pip -s pypi -r "$BK/$LOCK"
done

# ---------- Celery / Valkey behaviour (Django 6.1 tuple) ----------
export PROBE_TAG=django61
section 20-celery
E=(-e DJANGO_SETTINGS_MODULE=probeproj.settings -v "$BK/enqueue.py:/app/enqueue.py:ro" -v "$BK/report.py:/app/report.py:ro")
VK=(dc exec -T broker valkey-cli --no-auth-warning -a probe-only-broker-pass)
step dc up -d --wait db broker
step dc run --rm -T app python manage.py migrate --noinput
note "Broker auth: unauthenticated PING inside the broker container and from the backend network"
step dc exec -T broker valkey-cli ping
step dc run --rm --no-deps -T app python -c "import redis;print(redis.Redis(host='broker').ping())"
export VIS_TIMEOUT=15
step dc up -d --wait worker
note "T1 sequential enqueue/consume of 50 jobs"
step dc run --rm -T "${E[@]}" app python enqueue.py t1 50 0; sleep 8
step dc run --rm -T "${E[@]}" app python report.py t1
note "T2 sequential re-delivery of the same 50 keys after completion (not a concurrency test)"
step dc run --rm -T "${E[@]}" app python enqueue.py t1 50 0; sleep 8
step dc run --rm -T "${E[@]}" app python report.py t1
note "T3 SIGKILL worker mid-task: acks_late, reject_on_worker_lost, prefetch 1, visibility_timeout=15s, task sleep 25s"
step dc run --rm -T "${E[@]}" app python enqueue.py t3 2 25; sleep 6
step dc run --rm -T "${E[@]}" app python report.py t3
step dc kill -s SIGKILL worker
step "${VK[@]}" hlen unacked
step dc up -d worker
for s in 30 60 90 120 150 180; do sleep 30; note "T3 poll at +${s}s after restart"; step dc run --rm -T "${E[@]}" app python report.py t3; step "${VK[@]}" hlen unacked; done
step dc logs -t --no-log-prefix worker
note "T4 broker restart with 20 queued messages (AOF), worker stopped"
step dc stop worker
step dc run --rm -T "${E[@]}" app python enqueue.py t4 20 0
step "${VK[@]}" llen celery
step dc restart broker; sleep 3
step "${VK[@]}" llen celery
step dc up -d --wait worker; sleep 8
step dc run --rm -T "${E[@]}" app python report.py t4
note "T5 broker data loss (FLUSHALL) with 10 queued jobs; no reconciliation exists in the probe"
step dc stop worker
step dc run --rm -T "${E[@]}" app python enqueue.py t5 10 0
step "${VK[@]}" flushall
step dc up -d --wait worker; sleep 6
step dc run --rm -T "${E[@]}" app python report.py t5
note "T6 Beat with a 5 s probe schedule, worker running, 22 s window"
export PROBE_BEAT=1
step dc up -d --wait --force-recreate worker
step timeout 22 docker compose -p "$PROJECT" -f "$ST/compose.yaml" run --rm -T app celery -A probeproj beat --schedule /tmp/celerybeat-schedule --loglevel INFO
sleep 3
step dc run --rm -T "${E[@]}" app python report.py beat-tick
unset PROBE_BEAT
note "T7 idle memory snapshot (descriptive only)"
step docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'
note "Effective rendered topology"
step compose -f "$ST/compose.yaml" -f "$ST/compose.proxy.yaml" config

# ---------- Caddy TLS front ----------
section 30-proxy
for v in caddydata:/data caddyconfig:/config; do docker volume create --label "com.docker.compose.project=$PROJECT" "${PROJECT}_${v%%:*}" >/dev/null; docker run --rm -v "${PROJECT}_$v" busybox chown -R 10002:10002 "${v#*:}"; done
step compose -f "$ST/compose.yaml" -f "$ST/compose.proxy.yaml" up -d --wait app proxy
sleep 4
step compose -f "$ST/compose.yaml" -f "$ST/compose.proxy.yaml" cp proxy:/data/caddy/pki/authorities/local/root.crt "$SCR/caddy-root.crt"
step curl -sS --noproxy '*' --cacert "$SCR/caddy-root.crt" --resolve aegis.test:8443:127.0.0.1 https://aegis.test:8443/api/v1/ping -D -
note "Negative check: system trust store only (expected exit 60)"
step curl -sS --noproxy '*' --resolve aegis.test:8443:127.0.0.1 https://aegis.test:8443/ -o /dev/null
step compose -f "$ST/compose.yaml" -f "$ST/compose.proxy.yaml" exec -T proxy id
step compose -f "$ST/compose.yaml" -f "$ST/compose.proxy.yaml" down -v

# ---------- Frontend on Node 26 ----------
section 40-frontend
FE="$SCR/frontend"; rm -rf "$FE"; cp -r "$EV/probe-frontend" "$FE"
mv "$FE/package.json.probe" "$FE/package.json"; mv "$FE/package-lock.json.probe" "$FE/package-lock.json"
export PATH="$NODE26_BIN:$PATH"; cd "$FE" || exit 1
step node -v
step npm -v
step sha256sum package-lock.json
step npm ci --no-fund
step npx tsc -v
step npx tsc -b
step npx vite build
step npx vitest run
step npx eslint .
step npm audit --omit=dev
step npm ls --all --omit=dev
note "Variant: TypeScript 7.0.2 (expected: tsc/build/test pass, typescript-eslint refuses)"
step npm i -D -E typescript@7.0.2 --no-audit --no-fund
step npx tsc -v
step npx tsc -b
step npx vite build
step npx vitest run
step npx eslint .
echo "### replay finished $(date -u +%FT%TZ)" | tee -a "$LOG"
