#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# AEGIS WP-002 deployment regression suite (ADR-033). Builds the product image, signs it and
# the synthetic fixture releases with a per-run test key, and drives aegisctl exactly as an
# operator would: install, upgrades, failed updates, serialization, interruption, refusal of
# bad evidence, verified restore, both proxy modes, all certificate sources, IPv6, the identity
# proxy-peer fixture (section 86, test profile), SBOM and scan.
#
# Usage: AEGIS_TEST_DISPOSABLE=1 run-deployment-tests.sh <new-work-dir> <new-log-dir>
#   AEGIS_TEST_PSYCOPG=system|binary  image variant (default system; binary only for development
#                                     hosts without the Debian archive; not release evidence)
#   AEGIS_TEST_IPV6=1|0               dual-stack installation section (default 1)
#   AEGIS_TEST_SCAN=1|0               SBOM and vulnerability scan section (default 1)
#   AEGIS_TEST_STOP_AFTER=35|37|38|99 35: only sections 00-35 (build, verification, install,
#                                     upgrade, principals, containers), then teardown; for bounded
#                                     runs such as the PostgreSQL major-version comparison; 37: also
#                                     the API pre-registration preview (test-only overlay); 38: also
#                                     the packaged frontend and default routes (default 99)
#   AEGIS_TEST_FRONTEND_DIST=<dir>    REQUIRED: the frontend build (frontend/dist) that 10-build packs
#                                     into the app image (deploy/release/build-image.sh)
#   AEGIS_TEST_PREVIOUS_PRODUCT=<dir>  DEC-085: a worktree of the accepted pre-integration product
#                                     (4b7d1b2, the base of PR #9) with its frontend built (npm ci &&
#                                     npm run build); groups all and identity build its image with
#                                     its own build-image.sh and sign it with its own bundle as the
#                                     previous release that section 88 upgrades from.
#                                     Unset: section 88 fails at its first upgrade step (never a pass)
#   AEGIS_TEST_BROWSER_ROOT=<dir>     section 38 browser checks: the runtime staged by
#                                     deploy/tests/browser/stage-browser.sh (pinned Chromium, Node.js,
#                                     Playwright); with AEGIS_TEST_BROWSER_USER=<unprivileged account>.
#                                     Unset: browser checks NOT RUN (recorded as info)
#   AEGIS_TEST_GROUP=all|core|identity|scan  F-100 (PO-013): run one independent group of a full run
#                                     (default all = every section). Every group runs 00, 10, 15, 20
#                                     (environment, build, release verification, main installation) and
#                                     99 (teardown); core adds 25-86 and 95, identity adds 87 and 88,
#                                     scan adds 90. Each group is a complete run on its own disposable
#                                     host; the union of the three groups is the full run (requires
#                                     AEGIS_TEST_STOP_AFTER=99). deploy.yml runs the three in parallel.
# Runtime images (DEC-057): every release is app-only (aegis-release/1); PostgreSQL, Caddy and
# BusyBox are the official Docker Hub images pinned by digest in deploy/bundle/compose.yaml, and
# aegisctl pulls them. Section 95 removes every image and repeats the installation on a clean host.
# Requires a DISPOSABLE Docker host (root), docker compose, python3 with pip, uv, openssl, curl,
# ssh-keygen. Synthetic data, keys and CAs only; the only external endpoints are the pinned image
# registries, PyPI, the Debian archive (system variant) and the Grype database (scan).
# Every step has an expected exit status (=N, !0 or ~ informational); mismatches are collected
# in <log-dir>/expectations.txt and make the run exit 1.
set -u
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO=$(cd "$HERE/../.." && pwd -P)
refuse(){ echo "REFUSED: $*" >&2; exit 64; }
[ "$#" -eq 2 ] || refuse "usage: AEGIS_TEST_DISPOSABLE=1 $0 <new-work-dir> <new-log-dir>"
[ "${AEGIS_TEST_DISPOSABLE:-}" = 1 ] || refuse "set AEGIS_TEST_DISPOSABLE=1 to confirm this Docker host is disposable"
[ "$(id -u)" = 0 ] || refuse "run as root (aegisctl sets secret file ownership)"
VARIANT=${AEGIS_TEST_PSYCOPG:-system}; case "$VARIANT" in system|binary) ;; *) refuse "AEGIS_TEST_PSYCOPG must be system or binary" ;; esac
for t in docker python3 openssl curl ssh-keygen uv timeout; do command -v "$t" >/dev/null 2>&1 || refuse "required tool not found: $t"; done
docker info >/dev/null 2>&1 || refuse "Docker daemon not reachable"
for d in "$1" "$2"; do [ ! -e "$d" ] || refuse "$d must not exist"; case "$(realpath -m "$d")" in "$REPO"|"$REPO"/*) refuse "$d must be outside the checkout" ;; esac; done
mkdir -p "$1" "$2"; WORK=$(cd "$1" && pwd -P); LOGS=$(cd "$2" && pwd -P)
# Work and log directories (synthetic keys, secrets, candidate contexts) are root-only: the
# unprivileged browser account of section 38 (F-035) cannot read them.
chmod 0700 "$WORK" "$LOGS"
RUN_ID=$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')
PROJECT="aegistest$RUN_ID"; PROJECT6="aegistest6$RUN_ID"
[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT")" ] || refuse "project $PROJECT already exists"
echo "Compose projects for this run: $PROJECT $PROJECT6"

NGINX_IMAGE=nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de
# shellcheck source=deploy/security/scanners.env
. "$REPO/deploy/security/scanners.env"   # SYFT_IMAGE, GRYPE_IMAGE
pin_of(){ sed -n "/^  $1:/,/^  [a-z]/s/^    image: //p" "$REPO/deploy/bundle/compose.yaml"; }
DB_REF=$(pin_of db); PROXY_REF=$(pin_of proxy); PI_REF=$(pin_of proxy-init)   # product runtime pins
CADDY_IMAGE=$PROXY_REF   # test fixtures (Caddyfile adaptation, local ACME CA) use the product's Caddy
DIST=${AEGIS_TEST_FRONTEND_DIST:-}; [ -n "$DIST" ] && [ -f "$DIST/index.html" ] || refuse "AEGIS_TEST_FRONTEND_DIST must name the frontend build (frontend/dist)"
DIST=$(cd "$DIST" && pwd -P)
STOP_AFTER=${AEGIS_TEST_STOP_AFTER:-99}; case "$STOP_AFTER" in 35|37|38|99) ;; *) refuse "AEGIS_TEST_STOP_AFTER must be 35, 37, 38 or 99" ;; esac
GROUP=${AEGIS_TEST_GROUP:-all}; case "$GROUP" in all|core|identity|scan) ;; *) refuse "AEGIS_TEST_GROUP must be all, core, identity or scan" ;; esac
[ "$GROUP" = all ] || [ "$STOP_AFTER" = 99 ] || refuse "AEGIS_TEST_GROUP=$GROUP needs AEGIS_TEST_STOP_AFTER=99"
in_group(){ [ "$GROUP" = all ] || [ "$GROUP" = "$1" ]; }  # in_group <group>: the next sections belong to it
H="$WORK/home"; REL="$WORK/releases"; SCR="$WORK/scratch"; PORT=8443; OPORT=9443; PORT6=8444
APP_TAG="aegis-app-test:$RUN_ID"; OPERATOR="$PROJECT-operator-proxy"; ACMECA="$PROJECT-acme-ca"
mkdir -p "$SCR"
LOG=/dev/null
section(){ LOG="$LOGS/$1.log"; : > "$LOG"; echo "### $1 — started $(date -u +%FT%TZ)" | tee -a "$LOG"; }
step(){ local want="=0" t rc v; case "$1" in =*|'!0'|'~') want=$1; shift ;; esac
  t=$(date -u +%FT%TZ); echo "--- [$t] \$ $*" >> "$LOG"; "$@" >> "$LOG" 2>&1; rc=$?
  case "$want" in '~') v=info ;; '!0') [ "$rc" -ne 0 ] && v=ok || v=MISMATCH ;; *) [ "$rc" -eq "${want#=}" ] && v=ok || v=MISMATCH ;; esac
  echo "--- exit=$rc expected=$want $v" >> "$LOG"; echo "[$t] exit=$rc expected=$want $v :: $*"
  [ "$v" != MISMATCH ] || echo "$(basename "$LOG" .log): exit=$rc expected=$want :: $*" >> "$LOGS/expectations.txt"; return 0; }
note(){ echo "# $*" | tee -a "$LOG"; }
expect_in_log(){ # expect_in_log <pattern>: the current section log must contain the pattern in command
  # OUTPUT; the suite's own lines (step command lines, exit lines, earlier found/missing) never count
  grep -vE -- '^(--- |found: |missing: )' "$LOG" | grep -qE -- "$1" && echo "found: $1" || { echo "missing: $1"; return 1; }; }
# aegisctl as the operator runs it: the copy extracted from the verified release bundle.
ctl(){ python3 "$WORK/bootstrap/aegisctl" --home "$H" "$@"; }
# ctlf <kill|stop>:<point> <args...>: aegisctl with a crash-test fault (SIGKILL exits 137)
ctlf(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$H" "$@"; }
ctl2(){ python3 "$WORK/bootstrap/aegisctl" --home "$WORK/home-twin" "$@"; }
marker_of(){ psql_q "select coalesce(outcome, '<open>') from aegis_ops.update_marker where update_id = '$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["update_id"])' "$H/state/journal.json" 2>/dev/null || echo none)'" "${1:-$(cur db)}"; }
# paused_add <source> <action>: release-add paused right after staging its copies; <action> runs; resume
paused_add(){ local src=$1 action=$2 pid rc
  AEGIS_TEST_FAULT=stop:staged python3 "$WORK/bootstrap/aegisctl" --home "$H" release-add "$src" & pid=$!
  for _ in $(seq 1 200); do [ "$(ps -o stat= -p "$pid" 2>/dev/null | cut -c1)" = T ] && break; sleep 0.1; done
  echo "release-add paused after staging: state $(ps -o stat= -p "$pid")"
  "$action"; kill -CONT "$pid"; wait "$pid"; rc=$?; return "$rc"; }
tamper_staged(){ local d; d=$(ls -d "$H"/releases/.add.*); echo "tampering staged copy $d/image.tar"; printf 'x' >> "$d/image.tar"; }
tamper_source(){ echo "tampering source $SCR/rel-src/image.tar after staging"; printf 'x' >> "$SCR/rel-src/image.tar"; }
# swap_release <release> <registered-dir>: replace a registered release directory (operator error or tampering)
swap_release(){ mv "$H/releases/$1" "$SCR/$1.registered"; cp -a "$2" "$H/releases/$1"; echo "swapped $1"; }
unswap_release(){ rm -rf "$H/releases/$1"; mv "$SCR/$1.registered" "$H/releases/$1"; echo "restored $1"; }
# sqlite_maps <container>: no gunicorn process of the running app has libsqlite3 or the _sqlite3 extension mapped
# (SEC-009 applicability of the FTS5 findings CVE-2026-154739/154740, which need SQL execution on an SQLite connection);
# positive control: the same check sees the library in its own process once sqlite3 is imported
sqlite_maps(){ docker inspect "$1" --format 'container {{.Name}} image {{.Image}} fixture={{index .Config.Labels "org.aegis.test-fixture"}} version={{index .Config.Labels "org.opencontainers.image.version"}}'
  docker exec "$1" python -I -c '
import glob, os
checked, hits = [], []
for maps in sorted(glob.glob("/proc/[0-9]*/maps")):
    pid = maps.split("/")[2]
    if int(pid) == os.getpid():
        continue
    try:
        with open(maps) as fh: data = fh.read()
        with open(f"/proc/{pid}/cmdline", "rb") as fh: cmd = fh.read().replace(b"\0", b" ").decode(errors="replace").strip()
    except OSError:
        continue
    if "gunicorn" not in cmd:
        continue
    checked.append(pid)
    if "libsqlite3" in data or "_sqlite3" in data:
        hits.append((pid, cmd))
print(len(checked), "gunicorn processes checked; libsqlite3/_sqlite3 mapped in:", hits)
assert len(checked) >= 3 and not hits
import sqlite3  # positive control: the same check sees the library once it is loaded
with open("/proc/self/maps") as fh: assert "libsqlite3" in fh.read() and sqlite3.sqlite_version
print("control: libsqlite3 visible in this process after import sqlite3")
print("PASS: SQLite library not loaded by the running app")'; }
# F-105 (DEC-084): applicability probes of the SQLite FTS5 and Kerberos KDB High matches inside a container of an exact
# image (deploy/security/applicability-probe.py, positive controls included). The versions probed are the disposition
# rows' own (vulnerability-dispositions.json), so a version change breaks the proof and the disposition together.
F105_PROBE="$REPO/deploy/security/applicability-probe.py"
f105_versions(){ python3 -c 'import json,sys
rows=[d for d in json.load(open(sys.argv[1]))["dispositions"] if d["id"]==sys.argv[2]]
print(" ".join(sorted({(d["package"]+"="+d["version"]) if sys.argv[3]=="pkg" else d["version"] for d in rows})))' "$REPO/deploy/security/vulnerability-dispositions.json" "$@"; }
# f105_running <container>: both probes in the running app (after it has served requests)
f105_running(){ docker inspect "$1" --format 'container {{.Name}} image {{.Image}}'
  docker exec -i "$1" python -I -B - sqlite "$(f105_versions CVE-2026-159452 ver)" < "$F105_PROBE" || return 1
  # shellcheck disable=SC2046  # one argument per package=version
  docker exec -i "$1" python -I -B - kdb $(f105_versions CVE-2026-144715 pkg) < "$F105_PROBE"; }
# Metadata throttle evidence helpers (sections 37 and 38; F-042, F-043)
# gunicorn_workers <container> <n>: exactly one gunicorn master and <n> workers (its children) run in the container
gunicorn_workers(){ docker top "$1" -o pid,ppid,args | python3 -c '
import sys
rows = [l.split(None, 2) for l in sys.stdin.read().splitlines()[1:] if l.strip()]
g = [r for r in rows if len(r) == 3 and "gunicorn" in r[2]]
pids = {r[0] for r in g}
masters = [r[0] for r in g if r[1] not in pids]
workers = [r[0] for r in g if r[1] in pids]
print("gunicorn master", masters, "workers", workers)
sys.exit(0 if len(masters) == 1 and len(workers) == int(sys.argv[1]) else 1)' "$2"; }
# burst_to <name> <client function and burst arguments>: run a burst, keep its JSON summary as $SCR/burst-<name>.json
burst_to(){ local f="$SCR/burst-$1.json" rc; shift; "$@" > "$f"; rc=$?; cat "$f"; return "$rc"; }
# contrast <first> <second> <workers>: throttle-contrast.py on two kept bursts at the fixture rate 5/min
# (workers 1: identity proof, exhaustion then no 200 for the second source; workers 2: aggregate <= 2 x 5 only)
contrast(){ python3 -I "$HERE/throttle-contrast.py" "$SCR/burst-$1.json" "$SCR/burst-$2.json" --limit 5 --workers "$3"; }
# foreign_writer: a migrator client in a container that is not this installation's (aegisctl cannot
# stop it) and reconnects when its session is ended: resolve must refuse while it runs (F-015)
foreign_writer(){ docker run -d --name "$PROJECT-foreign-writer" --network "${PROJECT}_backend" --read-only \
  --tmpfs /tmp --env-file <(printf 'PGPASSWORD=%s\n' "$(cat "$H/secrets/db_migrator_password")") "$DB_REF" \
  sh -c "while :; do psql -X 'host=db dbname=$(cur db) user=aegis_migrator' -c 'select pg_sleep(900)'; sleep 0.2; done"; }
db_container(){ docker inspect "$PROJECT-db-1" --format '{{.Id}} {{.Image}}'; }
svc_image(){ # svc_image <service> <image-id> [project]: the service's running container uses that image
  local got; got=$(docker inspect "${3:-$PROJECT}-$1-1" --format '{{.Image}} {{.State.Status}}') || return 1
  echo "$1: $got (want $2)"; [ "${got% *}" = "$2" ] && [ "${got#* }" = running ]; }
# Storage compatibility (PO-014): a database written by the installed PostgreSQL image with a
# collation-sensitive B-tree index; after every database image change: same checksum setting,
# server build, locale settings and collation versions, amcheck of heap and indexes, no checksum failure.
STORAGE_DBS="'postgres','template1','aegis','zz_storage_check'"
storage_seed(){ psql_q "create database zz_storage_check" postgres && psql_q "create extension amcheck; create table t (id int primary key, s text not null, c text collate \"C\" not null); insert into t select g, (array['Äpfel','apfel','Zebra','zebra','é','e','ß','ss','-a','a-','Øre','ore',' x','x','İ','i'])[1 + g % 16] || ' ' || md5(g::text), md5(g::text) from generate_series(1, 20000) g; create index t_s on t (s); create index t_c on t (c); select count(*) from t" zz_storage_check; }
storage_state(){ psql_q "select 'data_checksums=' || current_setting('data_checksums'), 'server_version_num=' || current_setting('server_version_num'); select datname, datlocprovider, datcollate, datctype, coalesce(datcollversion, '-') from pg_database where datname in ($STORAGE_DBS) order by 1" zz_storage_check; }
storage_record(){ storage_state | tee "$1"; grep -qx 'data_checksums=on|server_version_num=[0-9]*' "$1"; }
storage_compare(){ diff "$1" <(storage_state) && echo "storage settings identical to $(basename "$1")"; }
storage_verify(){ local r
  r=$(psql_q "select bt_index_parent_check(i::regclass, true, true) from unnest(array['t_pkey','t_s','t_c']) i; select count(*) from verify_heapam('t'); select count(*) from t" zz_storage_check) || return 1
  echo "amcheck (heap, all indexes, heapallindexed, rootdescend): $(echo "$r" | tr '\n' ' ')"; [ "$(echo "$r" | grep -v '^$' | tr '\n' ' ')" = "0 20000 " ] || return 1
  r=$(psql_q "select datname || ' recorded ' || coalesce(datcollversion, '-') || ' actual ' || coalesce(pg_database_collation_actual_version(oid), '-') from pg_database where datcollversion is not null and datcollversion is distinct from pg_database_collation_actual_version(oid)" postgres) || return 1
  [ -z "$r" ] || { echo "collation version mismatch: $r"; return 1; }; echo "collation versions: recorded = actual for every database that records one (template0 records none)"
  r=$(psql_q "select coalesce(sum(checksum_failures), 0) from pg_stat_database" postgres) || return 1
  echo "checksum failures: $r"; [ "$r" = 0 ]; }
image_of(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["image_id"])' "$H/releases/$1/local.json"; }
# DC <home> <project> <release> <db> <compose args...>: compose with the same inputs aegisctl uses
# edge_env <home> <bundle>: the Compose variables aegisctl renders from the installation's edge plan
# (PO-006), computed by the bootstrap aegisctl's own code; nothing for a bundle without aegis_edge.py
edge_env(){ python3 - "$WORK/bootstrap/aegisctl" "$1" "$2" <<'PY'
import importlib.machinery, importlib.util, sys
from pathlib import Path
loader = importlib.machinery.SourceFileLoader("aegisctl_suite", sys.argv[1])
spec = importlib.util.spec_from_loader("aegisctl_suite", loader)
ctl = importlib.util.module_from_spec(spec); sys.modules["aegisctl_suite"] = ctl; loader.exec_module(ctl)
inst = ctl.Install(Path(sys.argv[2]))
cfg = {}
for line in inst.config_file.read_text().splitlines():
    key, sep, value = line.strip().partition("=")
    if sep and key.startswith("AEGIS_"):
        cfg[key] = value.strip()
cfg.setdefault("AEGIS_IPV6", "0")
for key, value in ctl.EDGE_DEFAULTS.items():
    cfg.setdefault(key, value)
edge = inst.edge_settings(Path(sys.argv[3]), cfg)
for key, value in sorted((edge or {}).get("env", {}).items()):
    print(f"{key}={value}")
PY
}
# net_rm <home>: F-091 / DEC-071: Compose (down) leaves the installation-owned networks in place;
# an uninstall removes the networks the installation recorded, by ID (operator guide)
net_rm(){ python3 - "$1/state/networks.json" <<'PY' | xargs -r docker network rm
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except FileNotFoundError:
    sys.exit(0)
for r in (d.get("networks", {}) if d.get("format") == 2 else d).values():
    print(r["id"])
PY
}
# net_records <home> <backend> <edge> <ingress>: the format 2 network records and their origins
net_records(){ python3 - "$@" <<'PY'
import json, sys
home, want = sys.argv[1], sys.argv[2:]
d = json.load(open(f"{home}/state/networks.json"))
r = d.get("networks", {})
for k in sorted(r):
    print(k, r[k]["id"][:12], r[k]["origin"], r[k].get("evidence", ""))
got = [r.get(k, {}).get("origin", "-") for k in ("backend", "edge", "ingress")]
print("pending:", sorted(d.get("pending", {})), "unverified:", sorted(d.get("unverified", {})))
sys.exit(0 if d.get("format") == 2 and got == want and not d.get("pending") else 1)
PY
}
DC(){ local home=$1 proj=$2 rel=$3 db=$4; shift 4
  local files=(-f "$home/releases/$rel/bundle/compose.yaml")
  grep -q '^AEGIS_IPV6=1' "$home/config/aegis.env" && files+=(-f "$home/releases/$rel/bundle/compose.ipv6.yaml")
  [ -f "$home/state/compose-networks.yaml" ] && files+=(-f "$home/state/compose-networks.yaml")   # F-091 / DEC-071 projection
  local cfg=(); mapfile -t cfg < <(grep -E '^AEGIS_[A-Z0-9_]+=' "$home/config/aegis.env" | grep -v '^AEGIS_RELAY_TRUSTED_CIDRS=')
  local edge=(); mapfile -t edge < <(edge_env "$home" "$home/releases/$rel/bundle")
  env "${cfg[@]}" "${edge[@]}" AEGIS_HOME="$home" AEGIS_BUNDLE="$home/releases/$rel/bundle" \
    AEGIS_APP_IMAGE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["image_id"])' "$home/releases/$rel/local.json")" \
    AEGIS_DB_NAME="$db" docker compose -p "$proj" --project-directory "$home" "${files[@]}" "$@"; }
D(){ DC "$H" "$PROJECT" "$@"; }
cur(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$H/state/current.json" "$1"; }
psql_q(){ docker exec -i "$PROJECT-db-1" psql -X -q -v ON_ERROR_STOP=1 -U aegis_bootstrap -d "${2:-$(cur db)}" -Atc "$1"; }
https_get(){ # https_get <ca> <path> [curl args]: through the published proxy port
  local ca=$1 p=$2; shift 2
  curl -sS --fail-with-body --noproxy '*' --cacert "$ca" --resolve "aegis.test:$PORT:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$PORT$p"; }
# shell_and_meta: the running app serves the packaged shell (strict CSP) and GET /api/v1/meta, and
# not a protected operation (COORD-20261219-PO-002), through the published proxy port
shell_and_meta(){ local out
  out=$(https_get "$SCR/server-ca.pem" /settings -D -) || return 1
  echo "$out" | grep -iE '^(HTTP/|content-type|content-security-policy)'
  grep -qi "^content-security-policy: default-src 'none'" <<< "$out" && grep -q '<div id="root">' <<< "$out" || return 1
  https_get "$SCR/server-ca.pem" /api/v1/meta || return 1
  [ "$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORT:127.0.0.1" -o /dev/null -w '%{http_code}' "https://aegis.test:$PORT/api/v1/jobs")" = 404 ] \
    && echo "PASS shell and metadata served; protected /api/v1/jobs 404"; }
manage_rt(){ local rel=$1 db=$2; shift 2; D "$rel" "$db" run --rm -T --no-deps app python /app/manage.py "$@"; }
gate_raw(){ # gate_raw <mode> <release-image> <db> <record-file> <digest>: the selected artifacts are the recorded ones
  local sel; sel=$(python3 -c 'import json,sys
try:
    r = json.load(open(sys.argv[1]))
    print(json.dumps({k: {f: r[k][f] for f in ("release", "signed_image_id", "image_id", "release_sha256")} for k in ("previous", "target")}))
except Exception:
    print("{}")' "$4")
  D "$2" "$3" run --rm -T --no-deps app python /app/manage.py release_gate --mode "$1" --record-sha256 "$5" --selected "$sel" < "$4"; }
evidence_of(){ ls -td "$H"/evidence/*/ | sed -n "${1}p" | sed 's:/$::'; }  # 1 = newest update
journal_step(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["step"])' "$H/state/journal.json" 2>/dev/null; }
# F-021 evidence: every docker invocation of a traced command is recorded through a PATH shim, so
# the suite shows whether runtime images were pulled through Compose or by any other docker call.
REAL_DOCKER=$(command -v docker); mkdir -p "$SCR/shim"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\nexec "%s" "$@"\n' "$SCR/docker-calls.log" "$REAL_DOCKER" > "$SCR/shim/docker"; chmod 755 "$SCR/shim/docker"
traced(){ local rc; : > "$SCR/docker-calls.log"; PATH="$SCR/shim:$PATH" "$@"; rc=$?
  echo "docker calls made:"; sed 's/^/  docker /' "$SCR/docker-calls.log"; return "$rc"; }
compose_pulled(){ # compose_pulled <service...>: the traced command pulled exactly these services through Compose, nothing else
  grep -E "^compose -p .* pull --quiet --policy missing $*\$" "$SCR/docker-calls.log" || { echo "no Compose pull of exactly: $*"; return 1; }
  [ "$(grep -cE '(^| )pull( |$)' "$SCR/docker-calls.log")" = 1 ] || { echo "another pull call was made"; return 1; }
  echo "runtime images pulled only through Compose: $*"; }
no_pull(){ ! grep -E '(^| )pull( |$)' "$SCR/docker-calls.log" && echo "no pull call of any kind"; }
# Registry block (DEC-057 tests): Docker Hub names resolve to an unreachable address. This holds only
# if the daemon resolves the registry itself (no daemon proxy), and a pull must then fail because
# the registry is unreachable, not for another reason (e.g. rate limiting). The daemon's Go resolver
# re-reads /etc/hosts only after its 5-second cache expires, hence the waits.
blocked_pull(){ local out rc; out=$(timeout 120 docker pull "docker.io/library/busybox:1.36" 2>&1); rc=$?; echo "$out"
  [ "$rc" -ne 0 ] && echo "$out" | grep -qE '127\.0\.0\.9|connection refused|no such host|dial tcp' && echo "pull failed: registry unreachable"; }
registry_block(){ local p; p=$(docker info --format '{{.HTTPProxy}}{{.HTTPSProxy}}'); echo "daemon proxy: ${p:-none}"; [ -z "$p" ] || return 1
  cp -p /etc/hosts "$SCR/hosts.orig"
  printf '%s\n' '# aegis-test: no registry' '127.0.0.9 registry-1.docker.io auth.docker.io index.docker.io docker.io production.cloudflare.docker.com' >> /etc/hosts
  sleep 6; blocked_pull; }
registry_unblock(){ cat "$SCR/hosts.orig" > /etc/hosts && rm "$SCR/hosts.orig" && sleep 6 && echo "registry reachable again"; }
SPOOF=(-H 'X-Aegis-Client-Ip: 203.0.113.67' -H 'X-Forwarded-For: 203.0.113.66' -H 'X-Forwarded-Proto: http' -H 'X-Forwarded-Host: evil.test'
       -H 'Forwarded: for=203.0.113.66;proto=http;host=evil.test' -H 'X-Real-IP: 203.0.113.66' -H 'X-Forwarded-Port: 80')
check_whoami(){ python3 - "$@" <<'PY'
import ipaddress, json, sys
raw = open(sys.argv[1]).read().rsplit(" http=", 1)
status, body = raw[1].strip(), json.loads(raw[0])
h = body["headers"]; bad = []
if status != "200": bad.append("status " + status)
if body["secure_request"] is not True: bad.append("request not secure")
if body["host"].split(":")[0] != "aegis.test": bad.append("host " + body["host"])
if h["HTTP_X_FORWARDED_PROTO"] != "https": bad.append("X-Forwarded-Proto %r" % h["HTTP_X_FORWARDED_PROTO"])
if "203.0.113.66" in (h["HTTP_X_FORWARDED_FOR"] or ""): bad.append("client X-Forwarded-For passed through")
if (h["HTTP_X_FORWARDED_HOST"] or "aegis.test").split(":")[0] != "aegis.test": bad.append("X-Forwarded-Host %r" % h["HTTP_X_FORWARDED_HOST"])
for k in ("HTTP_FORWARDED", "HTTP_X_REAL_IP", "HTTP_X_FORWARDED_PORT"):
    if h[k] is not None: bad.append(k + " passed through")
# PO-006 (ADR-034 D7): Caddy replaces any client X-Aegis-Client-Ip with exactly one address; the
# app's TCP peer is Caddy's planned edge address; [3]: the client address Caddy must have set
cip = h.get("HTTP_X_AEGIS_CLIENT_IP")
try:
    ok_ip = cip is not None and str(ipaddress.ip_address(cip)) == cip
except ValueError:
    ok_ip = False
if not ok_ip: bad.append("X-Aegis-Client-Ip %r is not one address" % cip)
if cip == "203.0.113.67": bad.append("client X-Aegis-Client-Ip passed through")
if len(sys.argv) > 2 and body["remote_addr"] != sys.argv[2]: bad.append("app peer %r, planned %r" % (body["remote_addr"], sys.argv[2]))
if len(sys.argv) > 3 and cip != sys.argv[3]: bad.append("client address %r, expected %r" % (cip, sys.argv[3]))
print(json.dumps(body)); print("PASS header sanitisation" if not bad else "FAIL " + "; ".join(bad)); sys.exit(1 if bad else 0)
PY
}
egress_checks_db(){ # the database image has no Python: shell checks
  step D "$(cur release)" "$(cur db)" exec -T db sh -c "cat /proc/net/route; ! awk 'NR>1 && \$2==\"00000000\"' /proc/net/route | grep -q ."
  step D "$(cur release)" "$(cur db)" exec -T db sh -c "[ ! -e /proc/net/ipv6_route ] || { cat /proc/net/ipv6_route; ! awk '\$1==\"00000000000000000000000000000000\" && \$2==\"00\" && \$10!=\"lo\"' /proc/net/ipv6_route | grep -q .; }"
  step '!0' D "$(cur release)" "$(cur db)" exec -T db getent hosts pypi.org
  step '!0' D "$(cur release)" "$(cur db)" exec -T db timeout 5 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443'
}
egress_checks(){ # egress_checks <service>: no default route (v4/v6), no external DNS, no outbound TCP
  step D "$(cur release)" "$(cur db)" exec -T "$1" python3 - "$1" < "$HERE/route-check.py"
  step '!0' D "$(cur release)" "$(cur db)" exec -T "$1" python3 -c "import socket;socket.getaddrinfo('pypi.org',443)"
  step '!0' D "$(cur release)" "$(cur db)" exec -T "$1" python3 -c "import socket;socket.create_connection(('1.1.1.1',443),timeout=5)"
  step '!0' D "$(cur release)" "$(cur db)" exec -T "$1" python3 -c "import socket;socket.create_connection(('2606:4700:4700::1111',443),timeout=5)"
}
set_config(){ # set_config KEY VALUE (operator edits the settings file)
  python3 - "$H/config/aegis.env" "$1" "$2" <<'PY'
import sys
path, key, value = sys.argv[1:]
lines = [l for l in open(path).read().splitlines() if not l.startswith(key + "=")]
if value != "-":
    lines.append(f"{key}={value}")
open(path, "w").write("\n".join(lines) + "\n")
PY
}
inspect_containers(){ # inspect_containers <project>: hardening of every container of the project
  python3 - "$1" <<'PY'
import json, subprocess, sys
proj = sys.argv[1]
ids = subprocess.run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={proj}"], capture_output=True, text=True, check=True).stdout.split()
data = json.loads(subprocess.run(["docker", "inspect", *ids], capture_output=True, text=True, check=True).stdout)
fail = 0
for c in sorted(data, key=lambda c: c["Config"]["Labels"].get("com.docker.compose.service", "")):
    svc = c["Config"]["Labels"].get("com.docker.compose.service")
    if c["Config"]["Labels"].get("com.docker.compose.oneoff") == "True":
        continue
    hc = c["HostConfig"]
    mounts = [m.get("Source", "") + "->" + m["Destination"] for m in c["Mounts"]]
    ports = {k: v for k, v in (c["NetworkSettings"]["Ports"] or {}).items() if v}
    row = dict(service=svc, state=c["State"]["Status"], user=c["Config"]["User"] or "<image default>", privileged=hc["Privileged"],
               readonly_rootfs=hc["ReadonlyRootfs"], cap_drop=hc["CapDrop"], cap_add=hc["CapAdd"], security_opt=hc["SecurityOpt"],
               sysctls=hc.get("Sysctls"), published=ports, networks=sorted((c["NetworkSettings"]["Networks"] or {}).keys()),
               docker_sock=any("docker.sock" in m for m in mounts), mounts=mounts)
    print(json.dumps(row))
    bad = []
    if hc["Privileged"]: bad.append("privileged")
    if not hc["ReadonlyRootfs"]: bad.append("writable rootfs")
    if hc["CapDrop"] != ["ALL"]: bad.append("cap_drop")
    if (hc["CapAdd"] or []) and (svc != "proxy-init" or (hc["CapAdd"] or []) not in (["CHOWN"], ["CAP_CHOWN"])): bad.append("cap_add")
    if "no-new-privileges:true" not in (hc["SecurityOpt"] or []): bad.append("no-new-privileges")
    if row["docker_sock"]: bad.append("docker socket")
    if svc != "proxy-init" and row["user"] in ("", "<image default>", "0", "0:0", "root"): bad.append("root user")
    if svc != "proxy" and ports: bad.append("published port")
    if hc.get("PidMode") == "host" or hc.get("NetworkMode") == "host" or hc.get("IpcMode") == "host": bad.append("host namespace")
    print(("PASS " if not bad else "FAIL ") + svc + (": " + ", ".join(bad) if bad else ""))
    fail |= bool(bad)
sys.exit(fail)
PY
}

section 00-environment
step git -C "$REPO" rev-parse HEAD
step '~' git -C "$REPO" status --porcelain
step uname -a
step docker version --format '{{.Server.Version}} / client {{.Client.Version}} / {{.Server.Os}}/{{.Server.Arch}}'
step docker info --format 'storage={{.Driver}} {{.DriverStatus}} ipv6-iptables={{.SecurityOptions}}'
step docker compose version
step openssl version
step ssh -V
step python3 --version
note "Psycopg variant: $VARIANT; stop after section: $STOP_AFTER; section group: $GROUP"
note "Product runtime pins: db $DB_REF proxy $PROXY_REF proxy-init $PI_REF"
for i in "$NGINX_IMAGE" "$CADDY_IMAGE" "$SYFT_IMAGE" "$GRYPE_IMAGE"; do
  step bash -c "docker image inspect '$i' >/dev/null 2>&1 && echo 'present locally' || docker pull -q '$i'"
done

section 10-build
note "Frontend build packed into the app image: $DIST"
step env AEGIS_FRONTEND_DIST="$DIST" bash "$REPO/deploy/release/build-image.sh" "$SCR/context" "$APP_TAG" "$VARIANT"
note "Frontend identity recorded with the image (F-037): lock file, staged bundle manifest and the shipped component fragment"
step python3 -I "$REPO/deploy/release/frontend-sbom.py" digests "$SCR/context/frontend" "$REPO/frontend/package-lock.json"
step bash -c "sha256sum '$REPO/frontend/package-lock.json' '$SCR/context/frontend.cdx.json'; python3 -c 'import json,sys;[print(c[\"purl\"],c[\"licenses\"][0][\"license\"][\"id\"]) for c in json.load(open(sys.argv[1]))[\"components\"]]' '$SCR/context/frontend.cdx.json'"
docker image inspect "$APP_TAG" >/dev/null 2>&1 || { echo "ABORT: product image was not built" | tee -a "$LOG"; echo "10-build: image build failed" >> "$LOGS/expectations.txt"; exit 1; }
step docker image inspect "$APP_TAG" --format 'id={{.Id}} user={{.Config.User}} size={{.Size}} platform={{.Os}}/{{.Architecture}} labels={{json .Config.Labels}}'
note "Layer inventory (COORD-20261220-PO-002): per-layer digest, file bytes, timestamp-free listing digest, per-directory totals"
LI_BASE=$(sed -n 's/^ARG BASE=//p' "$REPO/deploy/image/Dockerfile")
note "Base image for the delta (BuildKit does not keep it in the image store; pulled by its pinned digest)"
step bash -c "docker image inspect '$LI_BASE' >/dev/null 2>&1 || docker pull -q '$LI_BASE'"
note "Engine cross-checks (F-040, F-041): (1) strict round trip: the saved archive, loaded into an isolated empty engine store, must export exactly the layer-derived filesystem (no exception); (2) build host: docker export on the build host must match too, except one bound difference at etc/group- (layers keep the base image's etc/group-, the host holds the base image's etc/group; any other value, absence or path fails). Subtree digests cover app/ and opt/venv/; the full listing goes to app-rootfs-manifest.txt"
step bash -c "docker save '$APP_TAG' -o '$SCR/li-app.tar' && sha256sum '$SCR/li-app.tar'"
step bash -c "cid=\$(docker create --network none '$APP_TAG') && docker export \"\$cid\" -o '$SCR/li-host.tar'; rc=\$?; docker rm \"\$cid\" >/dev/null; [ \$rc = 0 ] && sha256sum '$SCR/li-host.tar'"
step env AEGIS_TEST_DISPOSABLE=1 bash "$REPO/deploy/tests/clean-store-export.sh" "$SCR/li-app.tar" "$(docker image inspect --format '{{.Id}}' "$APP_TAG")" "$SCR/li-clean.tar" "$SCR"
step bash -c "docker save '$LI_BASE' -o '$SCR/li-base.tar' && python3 -I '$REPO/deploy/tests/layer-inventory.py' 3 --base '$SCR/li-base.tar' --skip opt/venv/,app/ --export '$SCR/li-clean.tar' --host-export '$SCR/li-host.tar' --stale-backup etc/group-:etc/group --manifest '$LOGS/app-rootfs-manifest.txt' < '$SCR/li-app.tar'; rc=\$?; rm -f '$SCR/li-base.tar' '$SCR/li-host.tar' '$SCR/li-clean.tar' '$SCR/li-app.tar'; exit \$rc"
step docker run --rm --network none "$APP_TAG" python -c "import django,psycopg,gunicorn,sys;print(sys.version.split()[0],django.__version__,psycopg.__version__,'impl='+psycopg.pq.__impl__,'libpq='+str(psycopg.pq.version()),gunicorn.__version__)"
LIBPQ_WANT="=0"; [ "$VARIANT" = system ] || LIBPQ_WANT='!0'
note "System libpq: Debian package, linked libraries and notice file (release builds only)"
step "$LIBPQ_WANT" docker run --rm --network none "$APP_TAG" sh -c 'dpkg-query -W -f "\${Package} \${Version} \${Architecture} source=\${source:Package}/\${source:Version}\n" libpq5 && apt-mark showhold && for f in $(dpkg -L libpq5 | grep "libpq.so.5\."); do ldd "$f"; done && sha256sum /usr/share/doc/libpq5/copyright'
step "$LIBPQ_WANT" docker run --rm --network none "$APP_TAG" python -c "import importlib.util,sys;sys.exit(1 if importlib.util.find_spec('psycopg_binary') else 0)"
note "Explicit final-stage file list: no build inputs or package installers in the image"
step docker run --rm --network none "$APP_TAG" sh -c 'ls -AR /app | head -40; found=$(find / -xdev \( -name "*.whl" -o -name "requirements*.lock" -o -name Dockerfile -o -name libpq5.version -o -path /build -o -path "/opt/venv/bin/pip*" -o -path "/usr/local/bin/pip*" -o -path "/usr/local/lib/python3*/site-packages/pip" -o -path "/usr/local/lib/python3*/ensurepip" \) -print 2>/dev/null); if [ -n "$found" ]; then echo "FAIL build artifacts present:"; echo "$found"; exit 1; fi; echo "PASS no wheels, lock files, Dockerfile or pip in the image"'
note "F-031: the runtime notices ship in the image (root-owned, read-only), identical to the reviewed file, and match the installed licences (checked from the image's own copy)"
NOTICE_SHA=$(sha256sum "$REPO/backend/THIRD-PARTY-NOTICES.txt" | cut -d' ' -f1)
step docker run --rm --network none --read-only --cap-drop ALL --entrypoint sh "$APP_TAG" -c "stat -c '%n %U:%G %a %s' /app/THIRD-PARTY-NOTICES.txt && sha256sum /app/THIRD-PARTY-NOTICES.txt && [ \"\$(sha256sum /app/THIRD-PARTY-NOTICES.txt | cut -d' ' -f1)\" = '$NOTICE_SHA' ] && [ \"\$(stat -c '%U:%G %a' /app/THIRD-PARTY-NOTICES.txt)\" = 'root:root 444' ] && echo 'PASS notice digest $NOTICE_SHA (backend/THIRD-PARTY-NOTICES.txt)'"
step docker run --rm --network none --read-only --cap-drop ALL -v "$REPO/backend/apidev:/x/apidev:ro" -w /x \
     -e PYTHONPATH=/app/src:/x -e AEGIS_NOTICES_FILE=/app/THIRD-PARTY-NOTICES.txt --entrypoint python "$APP_TAG" -m apidev.notices --check
note "Per-run synthetic release key, an untrusted key, and the trusted-signers file"
step ssh-keygen -q -t ed25519 -N '' -C aegis-test-release -f "$SCR/release-key"
step ssh-keygen -q -t ed25519 -N '' -C untrusted -f "$SCR/untrusted-key"
echo "aegis-release $(cut -d' ' -f1,2 "$SCR/release-key.pub")" > "$SCR/allowed_signers"
DEVFLAG=(); [ "$VARIANT" = system ] || DEVFLAG=(--development)
step bash "$HERE/build-fixture-releases.sh" "$APP_TAG" "$REL" "$SCR/release-key" "${DEVFLAG[@]}"
PREVIOUS_REV=4b7d1b2605aec89f248357aeae621a0216899d62c4d6302970cfe52cad73c43e
if { [ "$GROUP" = all ] || [ "$GROUP" = identity ]; } && [ "$STOP_AFTER" = 99 ]; then
  note "DEC-085: the pre-integration product (accepted tree $PREVIOUS_REV, no identity) built by its own build-image.sh ($VARIANT) with its own frontend build, signed with its own bundle: the previous release of the section 88 upgrades"
  PREV_SRC=${AEGIS_TEST_PREVIOUS_PRODUCT:-}
  if [ -n "$PREV_SRC" ] && [ -f "$PREV_SRC/frontend/dist/index.html" ]; then
    step bash -c "r=\$(git -C '$PREV_SRC' rev-parse HEAD); echo \"previous product worktree at \$r\"; [ \"\$r\" = '$PREVIOUS_REV' ] && [ -z \"\$(git -C '$PREV_SRC' status --porcelain --untracked-files=no)\" ]"
    step env AEGIS_FRONTEND_DIST="$PREV_SRC/frontend/dist" bash "$PREV_SRC/deploy/release/build-image.sh" "$SCR/previous-context" "aegis-app:previous-$RUN_ID" "$VARIANT"
    PREVIOUS=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["release"])' "$PREV_SRC/backend/src/aegis/release_manifest.json")
    step bash "$REPO/deploy/release/build-release.sh" "aegis-app:previous-$RUN_ID" "$REL/$PREVIOUS" "$SCR/release-key" "${DEVFLAG[@]}" --bundle "$PREV_SRC/deploy/bundle"
    echo "$PREVIOUS" > "$REL/PREVIOUS_RELEASE"
    step rm -rf "${SCR:?}/previous-context"
  else
    note "NOT BUILT: AEGIS_TEST_PREVIOUS_PRODUCT does not name the built pre-integration worktree; section 88 fails at its first upgrade step"
  fi
fi
PRODUCT=$(cat "$REL/PRODUCT_RELEASE" 2>/dev/null || echo missing)
PREVIOUS=$(cat "$REL/PREVIOUS_RELEASE" 2>/dev/null || echo missing)
note "Product release: $PRODUCT; previous (pre-integration) release: $PREVIOUS"
note "DEC-057: the product release is app-only: exactly the signed manifest, its signature, the AEGIS app image and the bundle"
step bash -c "ls -A '$REL/$PRODUCT'; [ \"\$(ls -A '$REL/$PRODUCT' | tr '\n' ' ')\" = 'bundle.tar image.tar release.json release.json.sig ' ]"
step python3 - "$REL/$PRODUCT" <<'PY'
import json, sys, tarfile
d = sys.argv[1]
m = json.load(open(f"{d}/release.json"))
print("format", m["format"], "keys", sorted(m))
assert m["format"] == "aegis-release/1" and sorted(m) == ["artifact", "bundle", "development", "format", "image", "release"], m.keys()
with tarfile.open(f"{d}/image.tar") as tar:
    names = set(tar.getnames())
    entries = json.load(tar.extractfile("manifest.json"))
    print("image.tar images:", len(entries), "tags", [e.get("RepoTags") for e in entries])
    assert len(entries) == 1
    index = json.load(tar.extractfile("index.json")) if "index.json" in names else {"manifests": []}
    print("image.tar index manifests:", len(index["manifests"]))
    assert len(index["manifests"]) <= 1 and m["image"]["id"] in m["image"]["ids"]
with tarfile.open(f"{d}/bundle.tar") as tar:
    files = sorted(t.name for t in tar.getmembers() if t.isfile())
print("bundle files:", files)
assert all(f in ("compose.yaml", "compose.ipv6.yaml", "aegisctl", "aegis_edge.py") or f.startswith(("db-init/", "caddy/")) for f in files)
assert "aegis_edge.py" in files  # PO-006: the edge plan travels with the signed bundle
assert not any(f.endswith((".tar", ".tar.gz", ".tgz")) for f in files)
print("PASS app-only package: one AEGIS image, configuration and aegisctl; no third-party image or source archive")
PY
step bash -c "tar -xOf '$REL/$PRODUCT/bundle.tar' compose.yaml | grep -nE '^ +(image|pull_policy):'"
step bash -c "for r in '$REL'/*/release.json; do python3 -c 'import json,sys;m=json.load(open(sys.argv[1]));print(m[\"release\"],m[\"image\"][\"id\"],m[\"image\"][\"platform\"],m[\"image\"][\"sha256\"][:16],\"development\" if m[\"development\"] else \"\")' \"\$r\"; done"

section 15-release-verification
note "Bootstrap: the operator verifies the signed manifest and the bundle digest, then extracts aegisctl"
step ssh-keygen -Y verify -f "$SCR/allowed_signers" -I aegis-release -n aegis-release -s "$REL/$PRODUCT/release.json.sig" < "$REL/$PRODUCT/release.json"
mkdir -p "$WORK/bootstrap"
step python3 -c "import hashlib,json,sys;m=json.load(open('$REL/$PRODUCT/release.json'));d=hashlib.sha256(open('$REL/$PRODUCT/bundle.tar','rb').read()).hexdigest();print(d);sys.exit(0 if d==m['bundle']['sha256'] else 1)"
step tar -xf "$REL/$PRODUCT/bundle.tar" -C "$WORK/bootstrap" aegisctl
note "Initialise: integrated proxy with an operator-supplied certificate (synthetic CA)"
step ctl init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORT" --project "$PROJECT"
step ctl identity init  # DEC-085: the product mounts the identity key ring
step bash -c "grep -c '^AEGIS_IPV4_EDGE=' '$H/config/aegis.env' || echo 'default edge subnet (no setting written)'"
step stat -c '%n uid=%u mode=%a' "$H/secrets/aegis_secret_key" "$H/secrets/db_bootstrap_password" "$H/secrets/db_migrator_password" "$H/secrets/db_app_password" "$H/secrets/db_migrator_verifier" "$H/secrets/db_app_verifier" "$H/state" "$H/evidence" "$H/config/aegis.env"
note "Refused: a release signed by an untrusted key"
cp -r "$REL/f1" "$SCR/rel-untrusted"; rm "$SCR/rel-untrusted/release.json.sig"
ssh-keygen -q -Y sign -f "$SCR/untrusted-key" -n aegis-release "$SCR/rel-untrusted/release.json"
step "=5" ctl release-add "$SCR/rel-untrusted"; step expect_in_log "not from a trusted signer"
note "Refused: manifest edited after signing (different image id)"
cp -r "$REL/f1" "$SCR/rel-edited"; sed -i 's/"release": "f1"/"release": "f1x"/' "$SCR/rel-edited/release.json"
step "=5" ctl release-add "$SCR/rel-edited"
note "Refused: a correctly signed manifest with an altered image archive"
cp -r "$REL/f1" "$SCR/rel-image"; printf 'x' >> "$SCR/rel-image/image.tar"
step "=5" ctl release-add "$SCR/rel-image"; step expect_in_log "image archive does not match the signed digest"
note "Refused: altered deployment bundle"
cp -r "$REL/f1" "$SCR/rel-bundle"; printf 'x' >> "$SCR/rel-bundle/bundle.tar"
step "=5" ctl release-add "$SCR/rel-bundle"; step expect_in_log "deployment bundle does not match the signed digest"
note "Refused: signature made for another namespace"
cp -r "$REL/f1" "$SCR/rel-ns"; rm "$SCR/rel-ns/release.json.sig"
ssh-keygen -q -Y sign -f "$SCR/release-key" -n file "$SCR/rel-ns/release.json"
step "=5" ctl release-add "$SCR/rel-ns"
step bash -c "ls '$H/releases' | wc -l"
note "F-016: release-add verifies and loads only its own staged copies"
note "Refused: the staged copy changed after staging (paused at the staging point); nothing is loaded"
step "=5" paused_add "$REL/f1" tamper_staged; step expect_in_log "image archive does not match the signed digest"
step bash -c "r=\$(sed -n '/^tampering staged copy/,/REFUSED/{p;/REFUSED/q;}' '$LOG'); echo \"\$r\"; case \"\$r\" in *'loading it'*) exit 1 ;; esac; echo 'refused before docker load'"
step bash -c "! ls -d '$H'/releases/.add.* 2>/dev/null && ! test -e '$H/releases/f1' && echo 'no staging left, f1 not registered'"
note "Accepted: changing the source directory after staging has no effect (the staged, verified bytes are loaded)"
cp -r "$REL/f2" "$SCR/rel-src"
step paused_add "$SCR/rel-src" tamper_source
step python3 -c "import json,sys;m=json.load(open('$REL/f2/release.json'));l=json.load(open('$H/releases/f2/local.json'))['image_id'];print(l, m['image']['ids']);sys.exit(0 if l in m['image']['ids'] else 1)"
step stat -c '%n %U mode=%a' "$H/releases" "$H/releases/f2/release.json" "$H/releases/f2/bundle.tar"
note "DEC-057 refusals (validly re-signed copies of f1): runtime images must be official Docker Hub pins by digest"
CRAFT=(python3 "$HERE/craft-release.py" "$REL/f1")
DB_DIGEST=${DB_REF##*@}
craft_neg(){ # craft_neg <name> <expected message> <mutation...>: refused, nothing registered; PULLS=<services>:
  # the refusal came from the Compose pull of exactly those services, else no pull was attempted at all
  local name=$1 want=$2; shift 2
  step "${CRAFT[@]}" "$SCR/neg-$name" "$SCR/release-key" "$@"
  step "=5" traced ctl release-add "$SCR/neg-$name"; step expect_in_log "$want"
  if [ -n "${PULLS:-}" ]; then step compose_pulled "$PULLS"; else step no_pull; fi
  step bash -c "! ls -d '$H'/releases/.add.* '$H/releases/f1' 2>/dev/null && echo 'nothing staged or registered'"; }
craft_neg db-unpinned "service db image is not docker.io/library/postgres:<tag>@sha256:<digest>" service-ref db docker.io/library/postgres:18-trixie
craft_neg db-short-name "service db image is not docker.io/library/postgres" service-ref db "postgres:18-trixie@$DB_DIGEST"
craft_neg db-other-registry "service db image is not docker.io/library/postgres" service-ref db "ghcr.io/aegis-test/postgres:18-trixie@$DB_DIGEST"
craft_neg db-other-repo "service db image is not docker.io/library/postgres" service-ref db "docker.io/library/caddy:2@${PROXY_REF##*@}"
craft_neg proxy-local-id "service proxy image is not docker.io/library/caddy" service-ref proxy "$(docker image inspect "$APP_TAG" --format '{{.Id}}')"
craft_neg extra-image "uses an image that is not an approved pin: docker.io/library/nginx" extra-image "docker.io/library/nginx:1.29-alpine@${NGINX_IMAGE##*@}"
craft_neg pull-policy "service proxy-init lacks pull_policy: never" pull-policy proxy-init
craft_neg multi-format "unknown format 'aegis-release/2'" format aegis-release/2
craft_neg services "release manifest lists service images" services
note "Refused (F-021): a correctly pinned official reference whose digest the registry does not have; Compose's pull fails, nothing registered"
PULLS=db craft_neg db-absent-digest "db image docker.io/library/postgres:18-trixie@sha256:0{63}1 is not present and cannot be pulled through Compose" service-ref db "docker.io/library/postgres:18-trixie@sha256:$(printf '0%.0s' $(seq 63))1"
note "Refused (F-021): a wrong digest, the official Caddy digest under the PostgreSQL repository; not found locally or in the registry"
PULLS=db craft_neg db-wrong-digest "db image docker.io/library/postgres:18-trixie@${PROXY_REF##*@} is not present and cannot be pulled through Compose" service-ref db "docker.io/library/postgres:18-trixie@${PROXY_REF##*@}"
step bash -c "! docker image inspect 'docker.io/library/postgres@${PROXY_REF##*@}' >/dev/null 2>&1 && echo 'no PostgreSQL image under that digest on the host'"
step bash -c "! docker image inspect 'docker.io/library/postgres@sha256:$(printf '0%.0s' $(seq 63))1' >/dev/null 2>&1 && echo 'no such image on the host'"
note "Accepted: every genuine signed release; release-add has Compose pull each missing official runtime pin by digest"
for r in "$PRODUCT" f1 ffail fpartial fpartialfix fpartialbad fnonatomic fslow fdbpin; do step traced ctl release-add "$REL/$r"; done
step python3 - "$H/releases" "$DB_REF" "$PROXY_REF" "$PI_REF" <<'PY'
import json, pathlib, sys
home, db, proxy, pi = pathlib.Path(sys.argv[1]), *sys.argv[2:]
for rel in sorted(home.glob("*/local.json")):
    s = json.load(open(rel))["services"]
    print(rel.parent.name, {r: (e["ref"], e["id"][:19]) for r, e in s.items()})
    assert s["proxy"]["ref"] == proxy and s["proxy-init"]["ref"] == pi
    assert s["db"]["ref"] == db or rel.parent.name == "fdbpin"
PY
note "The pinned official images on the host: content digests as pinned"
step bash -c "for r in '$DB_REF' '$PROXY_REF' '$PI_REF' \"\$(cat '$REL/fdbpin.db-ref')\"; do docker image inspect \"\$r\" --format \"\$r -> id={{.Id}} platform={{.Os}}/{{.Architecture}} repodigests={{json .RepoDigests}}\" || exit 1; done"
DB_ID=$(docker image inspect "$DB_REF" --format '{{.Id}}'); PROXY_ID=$(docker image inspect "$PROXY_REF" --format '{{.Id}}')
DBPIN=$(docker image inspect "$(cat "$REL/fdbpin.db-ref")" --format '{{.Id}}')
note "Runtime image ids: db $DB_ID proxy $PROXY_ID; fdbpin db $DBPIN"
note "Twin releases (same names and migrations, other images) registered in a separate test home only"
step ctl2 init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --project "${PROJECT}twin" --ipv4-edge 10.174.93.0/24
for r in f2 fpartialfix; do step ctl2 release-add "$REL/$r-twin"; done
step python3 -c "import json;[print(r, json.load(open('$REL/'+r+'/release.json'))['image']['id']) for r in ('f2','f2-twin','fpartialfix','fpartialfix-twin')]"
note "Refused: installing or updating to a release that is not registered"
step "=5" ctl install not-a-release

section 20-install
note "Synthetic server CA and certificate for aegis.test (operator-supplied certificate source)"
newca(){ step openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj "/CN=$1" -keyout "$2.key" -out "$2.pem"; }
leaf(){ step openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$1" -keyout "$3.key" -out "$3.csr"
  printf '%s\n' "$4" > "$3.ext"; step openssl x509 -req -in "$3.csr" -CA "$2.pem" -CAkey "$2.key" -CAcreateserial -days 2 -extfile "$3.ext" -out "$3.pem"; }
newca "AEGIS test synthetic server CA" "$SCR/server-ca"
leaf aegis.test "$SCR/server-ca" "$SCR/server" $'subjectAltName=DNS:aegis.test\nextendedKeyUsage=serverAuth'
note "Refused: install without the configured certificate source"
step "=5" ctl install "$PRODUCT"; step expect_in_log "certificate source incomplete"
cp "$SCR/server.pem" "$H/certs/cert.pem"; cp "$SCR/server.key" "$H/certs/key.pem"; chown 10002:10002 "$H/certs/key.pem"; chmod 0400 "$H/certs/key.pem"
step ctl install "$PRODUCT"
step ctl status
step https_get "$SCR/server-ca.pem" /readyz -D -
note "COORD-20261219-PO-002: the installed product release serves the packaged shell and the metadata route"
step shell_and_meta
note "Negative: system trust store only (expected curl exit 60)"
# Retried only on a transport reset (curl 35), which is not a trust decision.
step "=60" bash -c "for i in 1 2 3; do curl -sS --noproxy '*' --resolve 'aegis.test:$PORT:127.0.0.1' 'https://aegis.test:$PORT/readyz' -o /dev/null; rc=\$?; [ \$rc -ne 35 ] && exit \$rc; sleep 1; done; exit \$rc"
step psql_q "select installation_id is not null, created_at is not null from aegis_ops.installation"
step psql_q "select app || '.' || name from aegis.django_migrations order by 1"
step "=5" ctl install "$PRODUCT"
note "The product release runs the pinned official images"
step svc_image db "$DB_ID"; step svc_image proxy "$PROXY_ID"
note "Storage baseline written by the pinned PostgreSQL image"
step storage_seed
step storage_record "$SCR/storage-official.txt"
step storage_verify

# browser_prepare: verify the staged browser and its account (F-035) and set BSTATE (run, unconfigured,
# uid-in-use), EXE, BROOT and BUSER. Section 38 calls it; the identity group calls it in section 88.
browser_prepare(){
  BROOT=${AEGIS_TEST_BROWSER_ROOT:-}; BUSER=${AEGIS_TEST_BROWSER_USER:-}; BSTATE=unconfigured
  if [ -n "$BROOT" ] && [ -n "$BUSER" ] && [ -f "$BROOT/manifest.txt" ]; then
    EXE=$(sed -n 's/^executable //p' "$BROOT/manifest.txt")
    step cat "$BROOT/manifest.txt"
    step bash -c "s=\$(sha256sum < '$EXE' | cut -d' ' -f1); echo \"executable sha256 \$s\"; [ \"\$s\" = \"\$(sed -n 's/^executable_sha256 //p' '$BROOT/manifest.txt')\" ] && echo 'unchanged since staging'"
    step bash -c "u=\$(id -u '$BUSER'); g=\$(id -nG '$BUSER'); echo \"$BUSER uid=\$u groups=\$g\"; [ \"\$u\" != 0 ] && ! echo \" \$g \" | grep -q ' docker '"
    step bash -c "find '$BROOT' ! -type l \\( -perm -o+w -o -perm -g+w -o ! -user root \\) -print | head -5 | grep . && exit 1; echo 'staged browser root-owned, not group/world-writable'"
    note "The browser account's UID is exclusive on this host: no process (host or container, e.g. PostgreSQL's UID 999)"
    note "runs under it before anything starts as that account, so it cannot signal or share identity with a fixture process"
    uid_exclusive(){ local u; u=$(id -u "$BUSER"); echo "$BUSER uid=$u"; ps -e -o uid=,pid=,comm= | awk -v u="$u" '$1 == u' | grep . && return 1
      echo "no process runs as uid $u"; }
    step uid_exclusive
    if uid_exclusive >/dev/null 2>&1; then BSTATE=run; else
      BSTATE=uid-in-use; note "NOT RUN: the browser account's UID is in use by another process; browser checks and handoff skipped"; fi
    unset -f uid_exclusive
  fi
}

if in_group core; then  # F-100: sections 25-38 (group core)
section 25-upgrade
note "Upgrades: stop writers, capture the bound record and verified backup, migrate first, cut over"
CAPTURE_DB=$(db_container); note "database container before the update (the backup is captured under it): $CAPTURE_DB"
step ctl update f1
EVF1=$(evidence_of 1); note "product-to-f1 update evidence: $EVF1"
step svc_image db "$DB_ID"; step svc_image proxy "$PROXY_ID"
note "Storage after the update: same settings and collation versions; heap and indexes verified"
step storage_compare "$SCR/storage-official.txt"
step storage_verify
step https_get "$SCR/server-ca.pem" /readyz
note "F-016: a registered release whose stored manifest or bundle changed is refused before use"
cp -p "$H/releases/f2/release.json" "$SCR/f2-release.json"; sed -i 's/"release": "f2"/"release": "f2" /' "$H/releases/f2/release.json"
step "=5" ctl update f2; step expect_in_log "not from a trusted signer"
cp -p "$SCR/f2-release.json" "$H/releases/f2/release.json"
cp -p "$H/releases/f2/bundle.tar" "$SCR/f2-bundle.tar"; printf 'x' >> "$H/releases/f2/bundle.tar"
step "=5" ctl update f2; step expect_in_log "deployment bundle does not match the signed digest"
cp -p "$SCR/f2-bundle.tar" "$H/releases/f2/bundle.tar"
step ctl status
step ctl update f2
step https_get "$SCR/server-ca.pem" /items
note "After the upgrades the shell and metadata route are still served (frontend ships with each image)"
step shell_and_meta
step psql_q "select app || '.' || name || ' ' || left(sha256, 12) from aegis.aegis_migration_integrity order by 1"
step psql_q "select update_id, outcome, record_sha256 is not null from aegis_ops.update_marker order by created_at"
EV=$(evidence_of 1)
step ls -l "$EV"
step python3 -c "import json;r=json.load(open('$EV/record.json'));print(json.dumps({k:r[k] for k in ('update_id','installation_id','database','consistency','backup')},indent=1));print('previous',r['previous']['release'],r['previous']['image_id'],'target',r['target']['release'],r['target']['image_id'])"
step bash -c "[ \"\$(sha256sum < '$EV/record.json' | cut -d' ' -f1)\" = \"\$(cat '$EV/record.sha256')\" ] && echo 'host digest matches' && [ \"\$(cat '$EV/record.sha256')\" = \"\$(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d aegis -Atc \"select record_sha256 from aegis_ops.update_marker where update_id = '\$(basename '$EV')'\")\" ] && echo 'database digest matches'"
note "Integrated mode: client-supplied forwarding headers are replaced or removed by Caddy"
https_get "$SCR/server-ca.pem" /whoami "${SPOOF[@]}" > "$SCR/whoami-integrated.txt" 2>&1
step check_whoami "$SCR/whoami-integrated.txt" 10.174.91.2

section 30-database-principals
step psql_q "select rolname, rolsuper, rolcreaterole, rolcreatedb, rolcanlogin, rolreplication, rolbypassrls, rolinherit, (select count(*) from pg_auth_members m where m.member = r.oid) as memberships, rolconfig from pg_roles r where rolname like 'aegis%' order by 1"
step psql_q "select datname, pg_get_userbyid(datdba), datacl from pg_database where datname like 'aegis%'"
step psql_q "select nspname, pg_get_userbyid(nspowner), nspacl from pg_namespace where nspname in ('aegis', 'aegis_ops', 'public') order by 1"
step psql_q "select line_number, type, database, user_name, address, auth_method from pg_hba_file_rules order by line_number"
note "Each service holds only its own database credential"
step D f2 aegis exec -T app ls /run/secrets
step D f2 aegis --profile jobs run --rm -T --no-deps migrate ls /run/secrets
step D f2 aegis exec -T db ls /run/secrets
note "Runtime and migration principals: privilege matrices"
step manage_rt f2 aegis role_check --as app --table fx_core_item
step D f2 aegis --profile jobs run --rm -T --no-deps migrate python /app/manage.py role_check --as migrator --table fx_core_item
note "F-018 (CVE-2026-6653, libxml2): the server parses XML only for SQL that asks for it (xml type input, XML functions); AEGIS has no xml-typed column or XML-using routine, and its code issues no XML SQL, so stored or submitted data is never parsed as XML by PostgreSQL. Adding either fails this check and is the review trigger"
step psql_q "select count(*) as xml_columns from information_schema.columns where table_schema in ('aegis', 'aegis_ops', 'public') and (data_type = 'xml' or udt_name = '_xml')"
step bash -c "n=\$(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d aegis -Atc \"select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname in ('aegis', 'aegis_ops', 'public') and (p.prosrc ~* '(xml|xpath)' or p.prorettype = 'xml'::regtype)\"); echo \"routines using XML: \$n\"; [ \"\$n\" = 0 ]"
step bash -c "[ \"\$(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d aegis -Atc \"select count(*) from information_schema.columns where table_schema in ('aegis', 'aegis_ops', 'public') and (data_type = 'xml' or udt_name = '_xml')\")\" = 0 ] && echo 'no xml-typed column'"
step bash -c "! grep -rniE \"\\bxml(parse|serialize|exists|table|agg|element|forest|_is_well_formed[a-z_]*)\\b|::xml\\b|\\bxpath(_exists)?\\(|query_to_xml|table_to_xml\" '$REPO/backend/src' && echo 'application code issues no XML SQL'"
note "Only the migration job changes the schema: the runtime role cannot migrate"
step '!0' manage_rt ffail aegis migrate --noinput
step psql_q "select count(*) as fx_fail_applied from aegis.django_migrations where app = 'fx_fail'"
note "The bootstrap superuser cannot log in over the network, even with its password"
step D f2 aegis run --rm -T --no-deps -v "$H/secrets/db_bootstrap_password:/tmp/bp:ro" --user 999:999 app python -c "import psycopg
try:
    psycopg.connect(host='db', dbname='aegis', user='aegis_bootstrap', password=open('/tmp/bp').read().strip(), connect_timeout=5)
    print('FAIL bootstrap superuser login over TCP succeeded'); raise SystemExit(1)
except psycopg.OperationalError as e:
    print('PASS refused:', str(e).strip().splitlines()[-1])"

section 35-containers-and-network
step inspect_containers "$PROJECT"
for n in backend edge ingress; do step docker network inspect "${PROJECT}_$n" --format "$n internal={{.Internal}} ipv6={{.EnableIPv6}}"; done
note "App and database egress boundary"
egress_checks app
egress_checks_db
step D f2 aegis port proxy 443
step '!0' bash -c "docker port '$PROJECT-db-1' | grep ."
step '!0' bash -c "docker port '$PROJECT-app-1' | grep ."
step '!0' timeout 5 bash -c "exec 3<>/dev/tcp/127.0.0.1/5432"
note "SQLite applicability (SEC-009): no gunicorn process of the running app of this installation (after serving"
note "readiness checks) has libsqlite3 or the _sqlite3 extension mapped. NOTE: this installation runs the fixture release"
note "f2 here (the product image plus a fixture package; fixture=true below). The same check on the exact product app"
note "image, bound by its image id, runs in section 38"
step sqlite_maps "$PROJECT-app-1"

if [ "$STOP_AFTER" -ge 37 ]; then
section 37-api-preview
note "PO-006 identity and limiter evidence for GET /api/v1/meta. TEST FIXTURE ONLY: a second, disposable installation"
note "of the product release; a test-only Compose overlay mounts backend/apidev and deploy/tests/fixtures/api-preview"
note "and selects their settings, adding only the diagnostic /__preview__/ident route. It pins AEGIS_PROXY_MODE=integrated"
note "so the app-side limiter stays on in every mode measured here; the product's relay behaviour is in section 38."
HA="$WORK/home-api"; PA="${PROJECT}api"; PORTA=8445; OPORTA=9445; OPERATORA="$PA-operator-proxy"
PREV="$SCR/api-preview"; CLIENT=(python3 "$PREV/client.py")
mkdir -p "$PREV"; cp -R "$REPO/backend/apidev" "$PREV/apidev"; cp -R "$HERE/fixtures/api-preview" "$PREV/fixture"
cp "$HERE/api-preview-client.py" "$PREV/client.py"; find "$PREV" -name __pycache__ -prune -exec rm -rf {} +; chmod -R a+rX "$PREV"
ca(){ python3 "$WORK/bootstrap/aegisctl" --home "$HA" "$@"; }
curA(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$HA/state/current.json" "$1"; }
DA(){ DC "$HA" "$PA" "$(curA release)" "$(curA db)" "$@"; }
# preview <rate|default> [workers]: recreate only the app with the overlay (fresh worker-local counters);
# workers: fixture AEGIS_WEB_WORKERS (unset: the image default, 2)
preview(){ { echo "services:"; echo "  app:"; echo "    environment:"
    echo "      DJANGO_SETTINGS_MODULE: api_preview_settings"; echo "      PYTHONPATH: /app/src:/preview:/preview/fixture"
    echo "      AEGIS_PROXY_MODE: integrated"
    [ "$1" = default ] || echo "      AEGIS_API_META_RATE: \"$1\""
    [ -z "${2:-}" ] || echo "      AEGIS_WEB_WORKERS: \"$2\""
    echo "    volumes:"; echo "      - $PREV/apidev:/preview/apidev:ro"; echo "      - $PREV/fixture:/preview/fixture:ro"; } > "$SCR/api-preview.yaml"
  cat "$SCR/api-preview.yaml"
  DA -f "$SCR/api-preview.yaml" up -d --no-deps --force-recreate --wait app && docker inspect "$PA-app-1" --format 'app env: {{range .Config.Env}}{{println .}}{{end}}' | grep -E 'DJANGO_SETTINGS_MODULE|AEGIS_API_META_RATE|AEGIS_PROXY_MODE|AEGIS_WEB_WORKERS|PYTHONPATH'; }
workersA(){ gunicorn_workers "$PA-app-1" "$1"; }
hostA(){ "${CLIENT[@]}" 127.0.0.1 "$PORTA" "$SCR/server-ca.pem" "$@"; }   # host clients through the published loopback port
relayA(){ "${CLIENT[@]}" 127.0.0.1 "$OPORTA" "$SCR/server-ca.pem" "$@"; } # public clients of the operator's proxy
# netA <name> <args>: an independent client on the ingress network. Each client is a long-running
# container (app image's Python, hardened) so concurrent clients keep distinct addresses.
netA(){ local n=$1; shift
  docker inspect "$PA-client-$n" >/dev/null 2>&1 || docker run -d --name "$PA-client-$n" --network "${PA}_ingress" --read-only \
    --cap-drop ALL --security-opt no-new-privileges:true -v "$PREV/client.py:/c/client.py:ro" -v "$SCR/server-ca.pem:/c/ca.pem:ro" \
    --entrypoint sleep "$APP_TAG" infinity >/dev/null || return 1
  docker exec "$PA-client-$n" python /c/client.py aegis.test 443 /c/ca.pem "$@"; }
field(){ python3 -c 'import json,sys;v=json.loads(open(sys.argv[1]).read().strip().splitlines()[-1])[sys.argv[2]];print(v[0] if isinstance(v,list) else v)' "$1" "$2"; }
same_ident(){ local a b; a=$(field "$1" throttle_idents); b=$(field "$2" throttle_idents); echo "identities: $a / $b"; [ "$a" = "$b" ]; }
retry_wait(){ local w; w=$(python3 -c 'import json,sys;print(max(int(v) for v in json.loads(open(sys.argv[1]).read().strip().splitlines()[-1])["retry_after_values"]))' "$1"); echo "waiting the largest Retry-After: ${w}s + 1"; sleep $((w + 1)); }
FIXRATE=5; FIXALLOWED="$FIXRATE:$((2 * FIXRATE))"   # two workers, worker-local counters: rate..2*rate

note "Installation: integrated proxy, operator-supplied certificate (synthetic CA), product release $PRODUCT"
step ca init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTA" --project "$PA" --ipv4-edge 10.174.94.0/24
step ca identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HA/certs/cert.pem"; cp "$SCR/server.key" "$HA/certs/key.pem"; chown 10002:10002 "$HA/certs/key.pem"; chmod 0400 "$HA/certs/key.pem"
step ca release-add "$REL/$PRODUCT"
step ca install "$PRODUCT"
step svc_image db "$DB_ID" "$PA"; step svc_image proxy "$PROXY_ID" "$PA"
step docker inspect "$PA-app-1" --format 'default image: {{.Config.Image}} env {{range .Config.Env}}{{if or (eq (slice . 0 7) "DJANGO_") (eq (slice . 0 10) "PYTHONPATH")}}{{.}} {{end}}{{end}}'
note "Default image (no overlay): the public metadata route is served; protected operations and fixture routes are not"
status_is(){ local got; got=$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -o /dev/null -w '%{http_code}' "https://aegis.test:$PORTA$2"); echo "GET $2: HTTP $got (want $1)"; [ "$got" = "$1" ]; }
step status_is 200 /api/v1/meta
step status_is 401 /api/v1/session   # DEC-085: identity's getCurrentSession, no session
step status_is 404 /api/v1/jobs
step status_is 404 /__preview__/ident
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORTA/readyz"

note "(A) Integrated mode, fixture rate ${FIXRATE}/min, two gunicorn workers (AEGIS_WEB_WORKERS default 2)"
step preview "${FIXRATE}/min"
step status_is 200 /api/v1/meta
step hostA ident --n 20
step hostA ident --n 5 "${SPOOF[@]/#-H/--header}"
note "Spoofed forwarding headers do not change the identity (host client, published loopback port)"
hostA ident --n 3 > "$SCR/id-host.json"; hostA ident --n 3 --header 'X-Forwarded-For: 203.0.113.66' --header 'X-Real-IP: 203.0.113.66' --header 'Forwarded: for=203.0.113.66' > "$SCR/id-host-spoof.json"
step cat "$SCR/id-host.json" "$SCR/id-host-spoof.json"; step same_ident "$SCR/id-host.json" "$SCR/id-host-spoof.json"
note "A second host client (source 127.0.0.2) presents the same identity: loopback clients of the published port share a bucket"
hostA ident --n 3 --source 127.0.0.2 > "$SCR/id-host2.json"; step cat "$SCR/id-host2.json"; step '~' same_ident "$SCR/id-host.json" "$SCR/id-host2.json"
note "Independent clients on the ingress network: each presents its own address"
step netA a ident --n 5 --expect-ident self
step netA b ident --n 5 --expect-ident self
note "F-043: two kinds of burst assertion. With the default two workers each worker counts on its own, so a burst can"
note "leave capacity in one of them: follow-up bursts are judged only against the documented AGGREGATE limit"
note "(at most 2 x 5 for one identity in the window, throttle-contrast.py --workers 2); the identity itself is shown by the"
note "ident checks above. With ONE worker (fixture AEGIS_WEB_WORKERS=1) exhaustion is verified first (exactly 5, then only"
note "429), so a follow-up must get no 200 at all: an IDENTITY proof (--workers 1). Every 429 is checked for the"
note "rate-limited problem and Retry-After 1..60 by the client"
note "Two workers: burst from client a: version-only 200s, then 429 rate-limited problems with Retry-After"
step burst_to a2 netA a burst --n 40 --expect-allowed "$FIXALLOWED"
note "Client a again with spoofed forwarding headers: aggregate only (residual capacity in the other worker is valid)"
step burst_to a2-spoof netA a burst --n 6 --header 'X-Forwarded-For: 203.0.113.66' --header 'X-Real-IP: 203.0.113.67' --header 'Forwarded: for=203.0.113.68'
step contrast a2 a2-spoof 2
note "Client b is unaffected by client a's bucket"
step netA b burst --n 40 --expect-allowed "$FIXALLOWED"
note "After the largest Retry-After, client a is allowed again"
step retry_wait "$SCR/burst-a2.json"
step netA a burst --n 1 --expect-allowed 1:1
note "Host client burst through the published port (all loopback host clients share this identity)"
step hostA burst --n 40 --expect-allowed "$FIXALLOWED"
step '~' hostA burst --n 3 --source 127.0.0.2 --expect-allowed 0:0

note "(A1) One worker: identity proofs after verified exhaustion, and a live negative control"
step preview "${FIXRATE}/min" 1
step workersA 1
step burst_to a1 netA a burst --n 40 --expect-allowed "$FIXRATE:$FIXRATE"
step burst_to a1-spoof netA a burst --n 6 --expect-allowed 0:0 --header 'X-Forwarded-For: 203.0.113.66' --header 'X-Real-IP: 203.0.113.67' --header 'Forwarded: for=203.0.113.68'
step contrast a1 a1-spoof 1
note "Negative control (identity regression): client b has its own address and key, so the same judgement must FAIL"
step burst_to b1 netA b burst --n 12 --expect-allowed "$FIXRATE:$FIXRATE"
step '!0' contrast a1 b1 1
note "Negative control (throttling absent): at a fixture rate of 1000/min nothing is limited, so both judgements must FAIL"
step preview 1000/min 1
step workersA 1
step burst_to a1-open netA a burst --n 40 --expect-allowed 40:40
step burst_to a1-open-spoof netA a burst --n 6 --expect-allowed 6:6 --header 'X-Forwarded-For: 203.0.113.66'
step '!0' contrast a1-open a1-open-spoof 1
step '!0' contrast a1-open a1-open-spoof 2

note "(B) Integrated mode, configured default (AEGIS_API_META_RATE unset: 60/min), two workers"
step preview default
step netA c burst --n 150 --expect-allowed 60:120
step hostA ident --n 20

note "(C) Relay mode: the operator's proxy (nginx fixture, mTLS client certificate) is the public endpoint"
step ca relay-credentials "$SCR/operator-credentials-api" --days 2
python3 "$WORK/bootstrap/aegisctl" --home "$HA" status >/dev/null 2>&1
python3 - "$HA/config/aegis.env" <<'PY'
import sys
p = sys.argv[1]
lines = [l for l in open(p).read().splitlines() if not l.startswith("AEGIS_PROXY_MODE=")] + ["AEGIS_PROXY_MODE=relay"]
open(p, "w").write("\n".join(lines) + "\n")
PY
step ca start
FIXA="$SCR/operator-fixture-api"; mkdir -p "$FIXA"
cp "$SCR/server.pem" "$FIXA/cert.pem"; cp "$SCR/server.key" "$FIXA/key.pem"; cp "$SCR/server-ca.pem" "$FIXA/ca.pem"
cp "$SCR/operator-credentials-api/client.pem" "$FIXA/operator-client.pem"; cp "$SCR/operator-credentials-api/client.key" "$FIXA/operator-client.key"
sed "s/RELAY_PORT/$PORTA/; s/127.0.0.1:9443/127.0.0.1:$OPORTA/" "$HERE/fixtures/operator-proxy/nginx.conf" > "$FIXA/nginx.conf"
chown -R 101:101 "$FIXA"; chmod 0400 "$FIXA"/*.key "$FIXA/key.pem"
step docker run -d --name "$OPERATORA" --network host --user 101:101 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
     --tmpfs /tmp:uid=101,gid=101 -v "$FIXA:/fixture:ro" --entrypoint nginx "$NGINX_IMAGE" -c /fixture/nginx.conf -g 'daemon off;'
sleep 2
step preview "${FIXRATE}/min"
note "Health with valid TLS through the operator proxy; the relay refuses clients without the operator certificate"
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$OPORTA:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$OPORTA/readyz"
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$OPORTA:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$OPORTA/livez"
step "=60" curl -sS --noproxy '*' --resolve "aegis.test:$OPORTA:127.0.0.1" -o /dev/null "https://aegis.test:$OPORTA/readyz"
step '!0' hostA ident --n 1
step '!0' netA d ident --n 1
note "Identity behind the relay: every public client presents the operator proxy's address (as Caddy sees it)"
relayA ident --n 20 > "$SCR/id-relay1.json"; relayA ident --n 3 --source 127.0.0.2 > "$SCR/id-relay2.json"
relayA ident --n 3 --source 127.0.0.3 --header 'X-Forwarded-For: 203.0.113.66' --header 'X-Real-IP: 203.0.113.66' --header 'Forwarded: for=203.0.113.66' > "$SCR/id-relay3.json"
step cat "$SCR/id-relay1.json" "$SCR/id-relay2.json" "$SCR/id-relay3.json"
step same_ident "$SCR/id-relay1.json" "$SCR/id-relay2.json"; step same_ident "$SCR/id-relay1.json" "$SCR/id-relay3.json"
note "The operator client certificate with spoofed headers directly at the relay port: same proxy-chosen identity rules"
step hostA ident --n 3 --cert "$FIXA/operator-client.pem" --key "$FIXA/operator-client.key" --header 'X-Forwarded-For: 203.0.113.66'
note "Independent public clients share one bucket behind the relay. Two workers: aggregate only (identity: ident above)"
step burst_to r2 relayA burst --n 40 --expect-allowed "$FIXALLOWED"
step burst_to r2-b relayA burst --n 6 --source 127.0.0.2
step burst_to r2-c relayA burst --n 6 --source 127.0.0.3 --header 'X-Forwarded-For: 203.0.113.66'
step contrast r2 r2-b 2
step contrast r2 r2-c 2
note "One worker: identity proof behind the relay after verified exhaustion (second and third public client get no 200)"
step preview "${FIXRATE}/min" 1
step workersA 1
step burst_to r1 relayA burst --n 40 --expect-allowed "$FIXRATE:$FIXRATE"
step burst_to r1-b relayA burst --n 6 --source 127.0.0.2 --expect-allowed 0:0
step burst_to r1-c relayA burst --n 6 --source 127.0.0.3 --expect-allowed 0:0 --header 'X-Forwarded-For: 203.0.113.66'
step contrast r1 r1-b 1
step contrast r1 r1-c 1
note "Relay mode, configured default (60/min): one burst stands for all public clients together"
step preview default
step relayA burst --n 150 --expect-allowed 60:120
step docker rm -f "$OPERATORA"

note "(D) Back to integrated mode: health with valid TLS, and the trust-store negative (curl exit 60)"
python3 - "$HA/config/aegis.env" <<'PY'
import sys
p = sys.argv[1]
lines = [l for l in open(p).read().splitlines() if not l.startswith("AEGIS_PROXY_MODE=")] + ["AEGIS_PROXY_MODE=integrated"]
open(p, "w").write("\n".join(lines) + "\n")
PY
step ca start
step preview "${FIXRATE}/min"
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORTA/readyz"
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORTA/livez"
step "=60" curl -sS --noproxy '*' --resolve "aegis.test:$PORTA:127.0.0.1" -o /dev/null "https://aegis.test:$PORTA/readyz"
step inspect_containers "$PA"
note "Overlay removed: the default app again (metadata route served, no fixture route)"
step DA up -d --no-deps --force-recreate --wait app
note "F-032: default app startup with --no-control-socket: read-only root, non-root, both workers, no error line, healthy"
clean_start(){ local log; log=$(docker logs "$PA-app-1" 2>&1); echo "$log" | grep -E 'Listening at|Using worker|Booting worker|ERROR|CRITICAL|[Cc]ontrol'
  docker inspect "$PA-app-1" --format 'user={{.Config.User}} readonly_rootfs={{.HostConfig.ReadonlyRootfs}} cap_drop={{.HostConfig.CapDrop}} health={{.State.Health.Status}} cmd={{json .Config.Cmd}}'
  [ "$(echo "$log" | grep -c 'Booting worker')" = 2 ] && ! echo "$log" | grep -qE '\[(ERROR|CRITICAL)\]|Control server' \
    && [ "$(docker inspect "$PA-app-1" --format '{{.HostConfig.ReadonlyRootfs}} {{.Config.User}}')" = "true 10001:10001" ] && echo "PASS clean startup: 2 workers, no error, read-only root, UID 10001"; }
step clean_start
step docker exec "$PA-app-1" python -c 'import os
procs = []
for p in sorted(os.listdir("/proc"), key=lambda x: int(x) if x.isdigit() else 0):
    if p.isdigit() and int(p) != os.getpid():
        cmd = open(f"/proc/{p}/cmdline", "rb").read().replace(b"\0", b" ").decode().strip()
        uid = [l.split()[1] for l in open(f"/proc/{p}/status") if l.startswith("Uid:")][0]
        procs.append((p, uid, cmd)); print(p, "uid=" + uid, cmd)
g = [x for x in procs if "gunicorn" in x[2]]
assert len(g) == 3 and all(x[1] == "10001" for x in g) and all("--no-control-socket" in x[2] for x in g), g
print("PASS gunicorn master and 2 workers as UID 10001 with --no-control-socket")'
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORTA/livez"
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORTA/readyz"
step status_is 200 /api/v1/meta
step status_is 404 /__preview__/ident

note "F-064 / DEC-033: request data never reaches the app or proxy logs; the app writes one bounded JSON access event"
note "per non-health request; readiness outage and recovery give one change event per worker, not one line per probe"
F64="f064-canary-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"   # synthetic, per run
f064_send(){ local c=(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -o /dev/null -w '%{http_code} ')
  "${c[@]}" "https://aegis.test:$PORTA/api/v1/$F64-path/x"
  "${c[@]}" "https://aegis.test:$PORTA/api/v1/meta?token=$F64-query"
  "${c[@]}" -H "Authorization: Bearer $F64-auth" -H "Cookie: sessionid=$F64-cookie" "https://aegis.test:$PORTA/api/v1/meta"
  "${c[@]}" -H "Referer: https://x.invalid/?c=$F64-referer" -A "probe $F64-agent" "https://aegis.test:$PORTA/api/v1/meta"
  "${c[@]}" -H "X-Request-ID: $F64-rid" -H "X-Forwarded-For: $F64-xff" "https://aegis.test:$PORTA/api/v1/meta"
  "${c[@]}" -u "user:$F64-basic" "https://aegis.test:$PORTA/livez?token=$F64-health"
  "${c[@]}" -X POST --data "x=$F64-post" "https://aegis.test:$PORTA/api/v1/meta"
  "${c[@]}" -H "Host: $F64-host.invalid" "https://aegis.test:$PORTA/api/v1/meta"
  echo; }
step f064_send
f064_rid(){ curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -o /dev/null -D - "https://aegis.test:$PORTA/api/v1/meta" \
  | tr -d '\r' | sed -n 's/^[Xx]-[Rr]equest-[Ii][Dd]: //p' > "$SCR/f064-rid"; cat "$SCR/f064-rid"; [ -s "$SCR/f064-rid" ]; }
step f064_rid
f064_logs(){ sleep 1; docker logs "$PA-app-1" > "$SCR/f064-app.log" 2>&1; docker logs "$PA-proxy-1" > "$SCR/f064-proxy.log" 2>&1
  python3 - "$F64" "$(cat "$SCR/f064-rid")" "$SCR/f064-app.log" "$SCR/f064-proxy.log" <<'PY'
import json, re, sys
canary, rid, app, proxy = sys.argv[1], sys.argv[2], open(sys.argv[3]).read(), open(sys.argv[4]).read()
ok = True
for name, text in (("app", app), ("proxy", proxy)):
    hits = sorted(set(re.findall(re.escape(canary) + r"-([a-z]+)", text)))
    print(f"{name} log: {len(text.splitlines())} lines; canaries found: {hits or 'none'}")
    ok &= not hits
lines = [l for l in app.splitlines() if l.strip() and l.strip() != "serve check passed"]
objs = []
for l in lines:
    try:
        objs.append(json.loads(l))
    except ValueError:
        print("not JSON:", l[:200]); ok = False
access = [o for o in objs if o.get("event") == "http.request"]
allowed = {"time", "severity", "logger", "event", "status", "duration_ms", "request_id"}
ok &= all(set(o) <= allowed for o in access)
mine = [o for o in access if o.get("request_id") == rid]
print(f"app JSON lines {len(objs)}/{len(lines)}; access events {len(access)}; event for X-Request-ID {rid}: {mine}")
ok &= len(mine) == 1 and mine[0].get("status") == 200
print("PASS F-064 logs" if ok else "FAIL F-064 logs"); sys.exit(0 if ok else 1)
PY
}
step f064_logs
note "Readiness outage (database stopped) and recovery: bounded reason class, at most one change event per worker and transition"
step docker stop "$PA-db-1"
f064_probe(){ local i; for i in 1 2 3 4 5 6; do curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" -o /dev/null -w '%{http_code} ' "https://aegis.test:$PORTA/readyz"; sleep 1; done; echo; }
step f064_probe
step docker start "$PA-db-1"
# F-093: worker-local readiness; a 200 from one worker says nothing about another. Bounded /readyz
# requests continue until one attempt has curl exit 0 with HTTP 200, a successful log read and every
# outage recovered (PO-013: per-call timeouts, overall deadline; failed reads never count; or fail
# with the events seen); then the F-064 limits. Cases: deploy/tests/f064-readiness-test.py
f064_ready(){ python3 -I -B "$REPO/deploy/tests/f064-readiness.py" wait --container "$PA-app-1" --attempts 60 --pause 1 --deadline 120 --call-timeout 10 \
  --curl --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTA:127.0.0.1" "https://aegis.test:$PORTA/readyz"; }
step f064_ready
step status_is 200 /api/v1/meta

note "(E) Packaged runtime: the built app image with the runtime-only closure (no network; check code and uv.lock mounted read-only; the notices checked are the image's own /app/THIRD-PARTY-NOTICES.txt)"
SMOKE_WANT="=0"; [ "$VARIANT" = system ] || SMOKE_WANT='!0'   # the binary variant adds psycopg-binary to the closure
step "$SMOKE_WANT" docker run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
     -v "$PREV/apidev:/x/apidev:ro" -v "$REPO/backend/uv.lock:/x/uv.lock:ro" \
     -w /x -e PYTHONPATH=/app/src:/x -e AEGIS_NOTICES_FILE=/app/THIRD-PARTY-NOTICES.txt --entrypoint python "$APP_TAG" -m apidev.runtime_smoke
note "Image contents: the aggregate runtime notices (F-031) and per-distribution licence files"
step docker run --rm --network none --entrypoint sh "$APP_TAG" -c 'find / -xdev \( -iname "THIRD-PARTY-NOTICES*" -o -iname "NOTICE*" \) -not -path "/proc/*" 2>/dev/null | grep -x /app/THIRD-PARTY-NOTICES.txt'
step docker run --rm --network none --entrypoint python "$APP_TAG" -c '
import sys
from importlib.metadata import distributions
bad = 0
for d in sorted(distributions(), key=lambda d: d.metadata["Name"].lower()):
    lic = sorted(str(f) for f in (d.files or []) if "licen" in str(f).lower() or "copying" in str(f).lower())
    print(d.metadata["Name"], d.version, d.metadata.get("License-Expression") or d.metadata.get("License") or "-", lic)
    bad |= not lic
sys.exit(bad)'
step docker rm -f "$PA-client-a" "$PA-client-b" "$PA-client-c" "$PA-client-d"
step DA --profile jobs down -v --remove-orphans
step net_rm "$HA"
step docker ps -aq --filter "label=com.docker.compose.project=$PA"
unset -f ca curA DA preview workersA hostA relayA netA field same_ident retry_wait status_is clean_start f064_send f064_rid f064_logs f064_probe f064_ready
fi  # STOP_AFTER >= 37

if [ "$STOP_AFTER" -ge 38 ]; then
section 38-packaged-preview
note "COORD-20261219-PO-002 development candidate: the DEFAULT app image ($APP_TAG) carries the built frontend at"
note "/app/frontend and the default route configuration (aegis.urls) serves the shell and GET /api/v1/meta; protected"
note "operations stay unregistered. A third disposable installation of the signed product release, no overlay, no"
note "fixture code; overlays below only change environment values (fixture meta rate, invalid or forced proxy mode)."
HW="$WORK/home-web"; PW="${PROJECT}web"; PORTW=8446; OPORTW=9446; OPERATORW="$PW-operator-proxy"
FRONT="$SCR/context/frontend"   # the bundle exactly as build-image.sh staged it into the image
PREV="$SCR/api-preview"; CLIENT=(python3 "$PREV/client.py")
note "Frontend build supplied by the caller (npm ci && npm run build with the pinned Node.js): $DIST"
step bash -c "cat '$DIST/third-party-inventory.json'; echo; sha256sum '$DIST/index.html' '$DIST/third-party-inventory.json' '$DIST/THIRD-PARTY-NOTICES.txt'"
step bash -c "cat '$SCR/context/frontend.sha256'"

note "Exact frontend scope in the app image: /app/frontend holds exactly the staged bundle files (the build output"
note "without .vite/), root-owned, mode 0644, byte-identical; the app user cannot write them"
tree_of(){ docker run --rm --network none --entrypoint python "$1" -c '
import hashlib, os, stat, sys
for d, dirs, files in os.walk(sys.argv[1]):
    dirs.sort()
    for n in sorted(files) + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
        p = os.path.join(d, n); s = os.lstat(p)
        h = hashlib.sha256(open(p, "rb").read()).hexdigest() if stat.S_ISREG(s.st_mode) else os.readlink(p) if stat.S_ISLNK(s.st_mode) else "-"
        print(p, oct(s.st_mode), s.st_uid, s.st_gid, h)' "$2"; }
scope_check(){ tree_of "$APP_TAG" /app/frontend > "$SCR/tree-front.txt"
  (cd "$DIST" && find . -type f ! -path './.vite/*' | sort | while read -r f; do echo "/app/frontend/${f#./} 0o100644 0 0 $(sha256sum < "$f" | cut -d' ' -f1)"; done) > "$SCR/tree-want.txt"
  echo "image /app/frontend entries: $(wc -l < "$SCR/tree-front.txt"); build files without .vite: $(wc -l < "$SCR/tree-want.txt")"
  diff <(sort "$SCR/tree-want.txt") <(sort "$SCR/tree-front.txt") && echo "PASS /app/frontend = frontend build without .vite (paths, modes, owners, SHA-256)"; }
step scope_check
step docker run --rm --network none --entrypoint sh "$APP_TAG" -c 'ls -A /app | tr "\n" " "; echo; [ "$(ls -A /app | tr "\n" " ")" = "THIRD-PARTY-NOTICES.txt bin frontend frontend.cdx.json k1.cdx.json manage.py src " ] && echo "PASS /app holds code, entry point, notices, the frontend and the component records only"'
step docker image inspect "$APP_TAG" --format '{{range .Config.Env}}{{println .}}{{end}}'
step bash -c "docker image inspect '$APP_TAG' --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -qx 'AEGIS_FRONTEND_DIR=/app/frontend'"
step docker run --rm --network none --entrypoint sh "$APP_TAG" -c 'for t in node npm npx corepack vite; do command -v $t && exit 1; done
find / -xdev \( -name "*.map" -o -name package.json -o -name "*.tsx" -o -name node_modules -o -name .vite \) -path "/app/*" 2>/dev/null | grep . && exit 1
ls -ld /app/frontend /app/frontend/assets; echo "PASS static only: no Node.js, npm, source maps, sources, Vite manifest or package files"'
step docker run --rm --network none --user 10001:10001 --read-only --entrypoint sh "$APP_TAG" -c 'touch /app/frontend/x 2>/dev/null && exit 1; echo "PASS bundle not writable by the app user"'
note "Notices and inventory: backend /app/THIRD-PARTY-NOTICES.txt and frontend /app/frontend/THIRD-PARTY-NOTICES.txt"
step docker run --rm --network none --entrypoint python "$APP_TAG" -c '
import json, sys
inv = json.load(open("/app/frontend/third-party-inventory.json"))
notices = open("/app/frontend/THIRD-PARTY-NOTICES.txt").read()
backend = open("/app/THIRD-PARTY-NOTICES.txt").read()
allowed = {"MIT", "ISC", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "0BSD"}
bad = 0
for p in inv:
    ok = p["license"] in allowed and p["name"] in notices and p["version"] in notices
    print("frontend", p["name"], p["version"], p["license"], "PASS" if ok else "FAIL"); bad |= not ok
print("backend notices bytes", len(backend), "frontend notices bytes", len(notices))
sys.exit(1 if bad or not inv or len(backend) < 1000 else 0)'
step docker run --rm --network none --entrypoint sh "$APP_TAG" -c 'find / -xdev \( -iname "THIRD-PARTY-NOTICES*" -o -iname "third-party-inventory*" \) -not -path "/proc/*" 2>/dev/null | sort'
note "Start-up refuses a missing or unsafe bundle (Django system checks load the routes before gunicorn starts)"
step '!0' docker run --rm --network none --read-only --cap-drop ALL -e AEGIS_SECRET_KEY="$(printf 'synthetic-%.0s' $(seq 8))" \
     -e AEGIS_FRONTEND_DIR=/app/missing --entrypoint python "$APP_TAG" /app/manage.py check
step docker run --rm --network none --read-only --cap-drop ALL -e AEGIS_SECRET_KEY="$(printf 'synthetic-%.0s' $(seq 8))" \
     --entrypoint python "$APP_TAG" /app/manage.py check

cw(){ python3 "$WORK/bootstrap/aegisctl" --home "$HW" "$@"; }
curW(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$HW/state/current.json" "$1"; }
DW(){ DC "$HW" "$PW" "$(curW release)" "$(curW db)" "$@"; }
appenv(){ docker inspect "$PW-app-1" --format 'app image={{.Image}} env: {{range .Config.Env}}{{println .}}{{end}}' | grep -E 'image=|DJANGO_SETTINGS_MODULE|AEGIS_PROXY_MODE|AEGIS_API_META_RATE|AEGIS_FRONTEND_DIR'; }
# envover <mode|inherit> <rate|default> [workers]: recreate only the app with an environment-only overlay
# (inherit: the installation's own AEGIS_PROXY_MODE, passed by compose.yaml; workers: AEGIS_WEB_WORKERS
# for the fixture's gunicorn, default 2 as in the image's aegis-serve)
envover(){ [ "$1$2${3:-}" != inheritdefault ] || { echo "envover: nothing to override (use defapp)"; return 64; }
  { echo "services:"; echo "  app:"; echo "    environment:"
    [ "$1" = inherit ] || echo "      AEGIS_PROXY_MODE: \"$1\""
    [ "$2" = default ] || echo "      AEGIS_API_META_RATE: \"$2\""
    [ -z "${3:-}" ] || echo "      AEGIS_WEB_WORKERS: \"$3\""; } > "$SCR/env-overlay.yaml"
  cat "$SCR/env-overlay.yaml"
  DW -f "$SCR/env-overlay.yaml" up -d --no-deps --force-recreate --wait --wait-timeout 60 app && appenv; }
defapp(){ DW up -d --no-deps --force-recreate --wait --wait-timeout 60 app && appenv; }
# app_workers <n>: the running app has exactly one gunicorn master and <n> workers (its children)
app_workers(){ gunicorn_workers "$PW-app-1" "$1"; }
hostW(){ "${CLIENT[@]}" 127.0.0.1 "$PORTW" "$SCR/server-ca.pem" "$@"; }
relayW(){ "${CLIENT[@]}" 127.0.0.1 "$OPORTW" "$SCR/server-ca.pem" "$@"; }
netW(){ local n=$1; shift
  docker inspect "$PW-client-$n" >/dev/null 2>&1 || docker run -d --name "$PW-client-$n" --network "${PW}_ingress" --read-only \
    --cap-drop ALL --security-opt no-new-privileges:true -v "$PREV/client.py:/c/client.py:ro" -v "$SCR/server-ca.pem:/c/ca.pem:ro" \
    --entrypoint sleep "$APP_TAG" infinity >/dev/null || return 1
  docker exec "$PW-client-$n" python /c/client.py aegis.test 443 /c/ca.pem "$@"; }
statusW(){ local got; got=$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTW:127.0.0.1" -o /dev/null -w '%{http_code}' "https://aegis.test:$PORTW$2"); echo "GET $2: HTTP $got (want $1)"; [ "$got" = "$1" ]; }
set_mode(){ python3 - "$HW/config/aegis.env" "$1" <<'PY'
import sys
p, mode = sys.argv[1], sys.argv[2]
lines = [l for l in open(p).read().splitlines() if not l.startswith("AEGIS_PROXY_MODE=")] + ["AEGIS_PROXY_MODE=" + mode]
open(p, "w").write("\n".join(lines) + "\n")
PY
}
SPKI=$(openssl x509 -in "$SCR/server.pem" -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64)

note "Installation: integrated proxy, operator-supplied certificate (synthetic CA), product release $PRODUCT"
step cw init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTW" --project "$PW" --ipv4-edge 10.174.95.0/24
step cw identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HW/certs/cert.pem"; cp "$SCR/server.key" "$HW/certs/key.pem"; chown 10002:10002 "$HW/certs/key.pem"; chmod 0400 "$HW/certs/key.pem"
step cw release-add "$REL/$PRODUCT"
step cw install "$PRODUCT"

note "(A) Default app of the product release, integrated proxy, no overlay: the installation's mode reaches the app"
step appenv
step bash -c "docker inspect '$PW-app-1' --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -qx 'AEGIS_PROXY_MODE=integrated'"
step svc_image app "$(docker image inspect "$APP_TAG" --format '{{.Id}}')" "$PW"
step inspect_containers "$PW"
step statusW 200 /
step statusW 200 /api/v1/meta
step statusW 401 /api/v1/session   # DEC-085: identity's getCurrentSession, no session
for p in /api/v1/jobs /__preview__/ident /__test__/boundary/session; do step statusW 404 "$p"; done
step python3 "$HERE/shell-preview-check.py" 127.0.0.1 "$PORTW" "$SCR/server-ca.pem" "$FRONT"
note "SQLite applicability (SEC-009) on the EXACT product app image (svc_image above binds the container to the image id"
note "of this build): after serving the shell, metadata and 404 problems, no gunicorn process has libsqlite3 mapped"
step sqlite_maps "$PW-app-1"
if [ "$VARIANT" = system ]; then
  note "F-105 (DEC-084): SQLite FTS5 (CVE-2026-159452) and Kerberos KDB (CVE-2026-144715) applicability in the running EXACT product image: no gunicorn process maps libsqlite3 or holds an SQLite file; the krb5 client packages carry no KDB, KDC or kadmin code; positive controls"
  step f105_running "$PW-app-1"
else
  note "NOT RUN (binary variant): the F-105 probes need the Debian libpq5 closure of the system variant"; step '~' false
fi
note "F-076: OpenSSL objects mapped by every gunicorn process of the EXACT product app image, and the database link: the"
note "server runs without TLS and no app connection uses TLS, so libpq performs no certificate validation (settings set no"
note "sslmode; the container has no PGSSL* variable)"
step bash -c "docker exec -i '$PW-app-1' python -I -B - maps < '$REPO/deploy/security/openssl-inventory.py'"
step bash -c "o=\$(docker exec '$PW-db-1' psql -X -q -U aegis_bootstrap -d postgres -Atc \"select 'ssl=' || current_setting('ssl'); select 'app connections ' || count(*) || ', with TLS ' || count(*) filter (where s.ssl) from pg_stat_activity a join pg_stat_ssl s using (pid) where a.application_name = 'aegis'\") || exit 1; printf '%s\n' \"\$o\"; printf '%s\n' \"\$o\" | grep -qx 'ssl=off'"
step bash -c "docker inspect '$PW-app-1' --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^PGSSL' && exit 1; echo 'no PGSSL* variable in the app container'"
note "Browser checks (F-035): Chromium via Playwright through Caddy over HTTPS, started under an unprivileged account"
note "(setpriv: own UID/GID, no groups, empty capability bounding set, no_new_privs; no Docker access) with Chromium's"
note "sandbox on. The server key is pinned by its SPKI hash $SPKI; the browser runtime is the read-only staged copy"
browser_prepare
if [ "$BSTATE" = run ]; then
  BRUN=$(mktemp -d /tmp/aegis-browser-run.XXXXXX); cp "$HERE/browser-preview.mjs" "$BRUN/"; mkdir "$BRUN/shots" "$BRUN/sign-in"
  note "DEC-085: the product shows the shell only with a session. A synthetic first administrator is created as an operator"
  note "would: the setup token from aegisctl identity setup-token on a terminal, then the setup operations over HTTPS from a"
  note "client container on the ingress network (identity-client.py setup-single); the browser signs in with that account"
  PWS="$SCR/preview-identity"; mkdir -p "$PWS"; chown 10001:10001 "$PWS"; chmod 0700 "$PWS"
  step python3 -I "$HERE/identity-setup-token.py" "$PWS/setup-token" -- python3 "$WORK/bootstrap/aegisctl" --home "$HW" identity setup-token --ttl-hours 2
  chown 10001:10001 "$PWS/setup-token"
  step docker run -d --name "$PW-idc" --network "${PW}_ingress" --read-only --cap-drop ALL --security-opt no-new-privileges:true \
    --user 10001:10001 -v "$PWS:/state" -v "$HERE/identity-client.py:/c/client.py:ro" -v "$SCR/server-ca.pem:/c/ca.pem:ro" \
    --entrypoint sleep "$APP_TAG" infinity
  step docker exec "$PW-idc" python -I /c/client.py aegis.test 443 /c/ca.pem setup-single --state /state
  step docker rm -f "$PW-idc"
  python3 -I - "$PWS/secrets.json" "$BRUN/sign-in/account.json" <<'PY'
import json, os, sys
admin = json.load(open(sys.argv[1], encoding="utf-8"))["admin"]
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as fh:
    json.dump({"username": "admin-synthetic", "password": admin["password"], "secret": admin["secret"], "last_step": admin["last_step"]}, fh)
PY
  cp "$REPO/frontend/src/i18n/locales/en.json" "$BRUN/sign-in/en.json"
  chown -R "$BUSER:" "$BRUN"; chmod 0700 "$BRUN"
  asbrowser(){ setpriv --reuid="$BUSER" --regid="$(id -g "$BUSER")" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
      --reset-env env HOME="$BRUN" NODE_PATH="$BROOT/node_modules" "$@"; }
  note "The browser account cannot read the suite's work or log directories, write the staged browser, or use Docker"
  step '!0' asbrowser ls "$WORK"
  step '!0' asbrowser ls "$LOGS"
  step '!0' asbrowser touch "$BROOT/x"
  step '!0' asbrowser docker version
  step asbrowser "$BROOT/node/bin/node" "$BRUN/browser-preview.mjs" "https://aegis.test:$PORTW" 127.0.0.1 "$SPKI" "$BRUN/shots" "$EXE" "$BRUN/sign-in"
  note "No process of the browser account is left before the handoff: Chrome's helpers may take a moment to exit"
  note "after the script returns, so wait up to 15 s; anything still running then is a mismatch (and is left alone)"
  no_browser_procs(){ local i; for i in $(seq 30); do pgrep -u "$BUSER" >/dev/null || { echo "no process of $BUSER after ${i} check(s)"; return 0; }; sleep 0.5; done
    pgrep -u "$BUSER" -l; return 1; }
  step no_browser_procs
  note "Screenshot handoff (F-036): the suite never opens a path in the browser-owned run directory. The browser"
  note "account reads it (no link following, regular single-link files only, bounded) and streams the files; the suite"
  note "admits only the exact expected names as bounded PNGs into a new directory, or nothing at all"
  shots_handoff(){ ( set -o pipefail
    asbrowser timeout 60 python3 -I - "$BRUN/shots" < "$HERE/browser/shots-send.py" \
      | timeout 60 python3 -I "$HERE/browser/shots-receive.py" "$LOGS/browser-preview" \
          preview-overview-light.png preview-settings-dark.png preview-compact-menu-dark.png ); }
  step shots_handoff
  step bash -c "find '$LOGS/browser-preview' -mindepth 1 \\( ! -type f -o -links +1 \\) -print | grep . && exit 1; ls -ln '$LOGS/browser-preview'"
  note "Handoff refusals with synthetic fixtures (sender under the same unprivileged account): links to a root-only"
  note "synthetic file and directories, hard links, FIFOs, directories, oversize, non-PNG, extra, missing and"
  note "misnamed files, a replaced run directory, and crafted streams (traversal, duplicates, truncation, limits)"
  step python3 -I "$HERE/browser/shots-handoff-test.py" --as-user "$BUSER"
  note "Cleanup: the browser account empties its own run directory; the suite then removes only the empty directory"
  step asbrowser find "$BRUN" -mindepth 1 -delete
  step rmdir "$BRUN"
  unset -f asbrowser shots_handoff no_browser_procs
elif [ "$BSTATE" = unconfigured ]; then
  note "NOT RUN: AEGIS_TEST_BROWSER_ROOT (staged by deploy/tests/browser/stage-browser.sh) and AEGIS_TEST_BROWSER_USER are required"
  step '~' false
fi
note "Integrated limiter at the configured default (60/min, two workers, worker-local counters)"
step netW c burst --n 150 --expect-allowed 60:120
note "Identity proof (F-042), deterministic: fixture rate 5/min, ONE worker (AEGIS_WEB_WORKERS=1, a fixture value;"
note "the image default stays 2), the installation's mode (integrated). Client a first exhausts the single bucket"
note "(exactly 5 version-only 200s, then only 429 with Retry-After); the same client adding forwarding headers then gets"
note "no 200 at all. throttle-contrast.py also requires both bursts to fit in the 60 s window (else FAIL, inconclusive)"
step envover inherit 5/min 1
step app_workers 1
step burst_to int1-a netW a burst --n 40 --expect-allowed 5:5
step burst_to int1-spoof netW a burst --n 6 --expect-allowed 0:0 --header 'X-Forwarded-For: 203.0.113.66' --header 'X-Real-IP: 203.0.113.67' --header 'Forwarded: for=203.0.113.68'
step contrast int1-a int1-spoof 1
note "Negative control (live): client b is another container address, keyed separately: its own full bucket of exactly"
note "5, so the same identity judgement must FAIL for the pair a/b"
step burst_to int1-b netW b burst --n 12 --expect-allowed 5:5
step '!0' contrast int1-a int1-b 1
note "Approved aggregate behaviour at the product default of two worker-local buckets (best effort, not an identity proof):"
note "one identity gets 5..10 in the window across all its requests, each 429 with Retry-After"
step envover inherit 5/min
step app_workers 2
step burst_to int2-a netW a burst --n 40 --expect-allowed 5:10
step burst_to int2-spoof netW a burst --n 6 --header 'X-Forwarded-For: 203.0.113.66'
step contrast int2-a int2-spoof 2
step netW b burst --n 12 --expect-allowed 5:10
step statusW 200 /settings

note "(B) Invalid values refuse to start (no silent limiter switch-off); the value is not logged"
for bad in "" "Relay" "relay-synthetic-7f3c9e" "off"; do
  step '!0' envover "$bad" 5/min
  step bash -c "sleep 3; docker logs '$PW-app-1' 2>&1 | grep -c \"ImproperlyConfigured: AEGIS_PROXY_MODE must be 'integrated' or 'relay'\""
  step '!0' bash -c "docker logs '$PW-app-1' 2>&1 | grep -F 'relay-synthetic-7f3c9e'"
  step bash -c "s=\$(docker inspect '$PW-app-1' --format '{{.State.Status}} restarts={{.RestartCount}} health={{if .State.Health}}{{.State.Health.Status}}{{end}}'); echo \"app: \$s\"; case \"\$s\" in *health=healthy*) exit 1 ;; esac"
  step '!0' statusW 200 /api/v1/meta
done
step defapp
step statusW 200 /api/v1/meta

note "(C) Relay installation: the operator's proxy (nginx fixture, mTLS client certificate) is the public endpoint"
step cw relay-credentials "$SCR/operator-credentials-web" --days 2
set_mode relay
step cw start
FIXW="$SCR/operator-fixture-web"; mkdir -p "$FIXW"
cp "$SCR/server.pem" "$FIXW/cert.pem"; cp "$SCR/server.key" "$FIXW/key.pem"; cp "$SCR/server-ca.pem" "$FIXW/ca.pem"
cp "$SCR/operator-credentials-web/client.pem" "$FIXW/operator-client.pem"; cp "$SCR/operator-credentials-web/client.key" "$FIXW/operator-client.key"
sed "s/RELAY_PORT/$PORTW/; s/127.0.0.1:9443/127.0.0.1:$OPORTW/" "$HERE/fixtures/operator-proxy/nginx.conf" > "$FIXW/nginx.conf"
chown -R 101:101 "$FIXW"; chmod 0400 "$FIXW"/*.key "$FIXW/key.pem"
step docker run -d --name "$OPERATORW" --network host --user 101:101 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
     --tmpfs /tmp:uid=101,gid=101 -v "$FIXW:/fixture:ro" --entrypoint nginx "$NGINX_IMAGE" -c /fixture/nginx.conf -g 'daemon off;'
sleep 2
note "Default app, no overlay: aegisctl's relay configuration reaches the app (AEGIS_PROXY_MODE=relay) and the"
note "app-side meta limiter is off (option C); limits belong to the operator proxy"
step appenv
step bash -c "docker inspect '$PW-app-1' --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -qx 'AEGIS_PROXY_MODE=relay'"
step relayW burst --n 150 --expect-allowed 150:150
step relayW burst --n 40 --source 127.0.0.2 --expect-allowed 40:40
note "A fixture rate does not switch it back on in relay mode (two workers, then one worker). Negative control (live):"
note "with no app-side throttling the identity judgement must FAIL for two relay clients"
step envover inherit 5/min
step relayW burst --n 40 --expect-allowed 40:40
step envover inherit 5/min 1
step app_workers 1
step burst_to rel1-a relayW burst --n 40 --expect-allowed 40:40
step burst_to rel1-b relayW burst --n 6 --source 127.0.0.2 --expect-allowed 6:6
step '!0' contrast rel1-a rel1-b 1
note "Contrast (F-042), deterministic: the app forced to integrated behind the relay with ONE worker. Host client"
note "127.0.0.1 exhausts the bucket of the relay's address (exactly 5); host client 127.0.0.2, through the same relay,"
note "then gets no 200 at all, also when it sends a forwarding header: one shared bucket for all public clients"
step envover integrated 5/min 1
step app_workers 1
step burst_to relint1-a relayW burst --n 40 --expect-allowed 5:5
step burst_to relint1-b relayW burst --n 6 --source 127.0.0.2 --expect-allowed 0:0
step burst_to relint1-c relayW burst --n 6 --source 127.0.0.3 --expect-allowed 0:0 --header 'X-Forwarded-For: 203.0.113.66'
step contrast relint1-a relint1-b 1
step contrast relint1-a relint1-c 1
note "The same contrast at the product default of two workers: aggregate only (5..10 across both sources, 429 + Retry-After)"
step envover integrated 5/min
step app_workers 2
step burst_to relint2-a relayW burst --n 40 --expect-allowed 5:10
step burst_to relint2-b relayW burst --n 6 --source 127.0.0.2
step contrast relint2-a relint2-b 2
step defapp
step app_workers 2
note "The shell through the operator proxy (same origin, strict CSP, fallback rules), default app"
step python3 "$HERE/shell-preview-check.py" 127.0.0.1 "$OPORTW" "$SCR/server-ca.pem" "$FRONT"
step '!0' hostW ident --n 1
step docker rm -f "$OPERATORW"

note "(D) Back to an integrated installation: the default app serves the shell and the metadata route"
set_mode integrated
step cw start
step appenv
step bash -c "docker inspect '$PW-app-1' --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -qx 'AEGIS_PROXY_MODE=integrated'"
step svc_image app "$(docker image inspect "$APP_TAG" --format '{{.Id}}')" "$PW"
for p in / /settings /appearance-init.js /api/v1/meta; do step statusW 200 "$p"; done
step statusW 401 /api/v1/session; step statusW 404 /api/v1/jobs
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTW:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORTW/readyz"
step docker rm -f "$PW-client-a" "$PW-client-b" "$PW-client-c"
step DW --profile jobs down -v --remove-orphans
step net_rm "$HW"
step docker ps -aq --filter "label=com.docker.compose.project=$PW"
unset -f cw curW DW envover defapp app_workers appenv hostW relayW netW statusW set_mode tree_of scope_check
fi  # STOP_AFTER >= 38

fi  # in_group core (25-38)

if [ "$STOP_AFTER" -gt 38 ]; then
if in_group core; then  # F-100: sections 40-86 (group core)
section 40-serialization-and-interruption
note "A slow update is interrupted (aegisctl killed while the migration job runs)"
ctl update fslow > "$SCR/fslow.out" 2>&1 & UPD=$!
for _ in $(seq 1 60); do [ "$(journal_step)" = migrating ] && break; sleep 1; done
step journal_step
note "Concurrent operations are refused while the update holds the lock"
step "=5" ctl update ffail; step expect_in_log "another aegisctl operation is running"
step "=5" ctl start
note "A second open update marker is refused by the database"
step '!0' psql_q "insert into aegis_ops.update_marker (update_id) values (gen_random_uuid())"
step pkill -9 -f "bootstrap/aegisctl --home $H update fslow"; wait "$UPD" 2>/dev/null
step cat "$SCR/fslow.out"
step ctl status
note "After the interruption: every normal command refuses, and a plain compose start of the app is refused by the app itself"
step "=5" ctl update ffail; step expect_in_log "is open at step 'migrating'"
step "=5" ctl start
step '!0' D f2 aegis up -d --no-deps --wait --wait-timeout 25 app
step bash -c "docker logs '$PROJECT-app-1' 2>&1 | grep -m1 'refusing to serve'"
step '!0' https_get "$SCR/server-ca.pem" /readyz
step D f2 aegis stop app
note "F-016: the previous release f2 replaced by a validly signed twin is refused before the gate runs"
step swap_release f2 "$WORK/home-twin/releases/f2"
step "=4" ctl resolve; step expect_in_log "is not the artifact recorded for this update"
step journal_step
step unswap_release f2
note "F-015: a writer session that aegisctl cannot stop keeps resolve from classifying or starting; the journal is kept"
step foreign_writer
for _ in $(seq 1 30); do [ "$(psql_q "select count(*) from pg_stat_activity where usename = 'aegis_migrator' and query like '%pg_sleep(900)%' and pid <> pg_backend_pid()")" -ge 1 ] && break; sleep 1; done
step "=4" ctl resolve; step expect_in_log "keep reconnecting after their containers stopped"
step journal_step
step bash -c "! ls '$(evidence_of 1)'/gate-update-* 2>/dev/null && echo 'no gate decision recorded'"
step '!0' https_get "$SCR/server-ca.pem" /readyz
note "Cleanup confirmed: the writer is gone; resolve completes"
step docker rm -f "$PROJECT-foreign-writer"
note "Resolve: stop the leftover job, check the target did not finish, run the release gate on the recorded evidence"
step "=2" ctl resolve
step expect_in_log '"complete": false'
step expect_in_log '"decision": "PREVIOUS_EXACT"'
step psql_q "select to_regclass('aegis.fx_slow_t') is null as slow_table_absent, (select count(*) from aegis.django_migrations where app = 'fx_slow') as recorded"
step psql_q "select outcome from aegis_ops.update_marker order by created_at desc limit 1"
step https_get "$SCR/server-ca.pem" /items

section 45-capture-refusal
note "An application database session that survives stopping the writers makes capture refuse"
step D f2 aegis run -d --no-deps --name "$PROJECT-holder" app python -c "import django,time;django.setup();from django.db import connection;connection.ensure_connection();print('holding');time.sleep(600)"
for _ in $(seq 1 30); do [ "$(psql_q "select count(*) from pg_stat_activity where usename = 'aegis_app'" aegis)" -ge 1 ] && break; sleep 1; done
step "=5" ctl update ffail; step expect_in_log "application sessions are still connected"
step ctl status
step psql_q "select count(*) as open_markers from aegis_ops.update_marker where outcome is null"
step https_get "$SCR/server-ca.pem" /readyz
step docker rm -f "$PROJECT-holder"

section 50-atomic-failure
note "F-015: the allow decision's finalization is interrupted at every point and resumed by resolve"
step "=137" ctlf kill:finalize-before-marker update ffail
step expect_in_log '"decision": "PREVIOUS_EXACT"'
step journal_step; step marker_of
step "=5" ctl update fpartial; step expect_in_log "is open at step 'finalizing'"
step "=137" ctlf kill:finalize-after-marker resolve
step marker_of
step "=137" ctlf kill:finalize-after-select resolve
step ctl status
step "=137" ctlf kill:finalize-after-start resolve
step https_get "$SCR/server-ca.pem" /readyz
note "A write accepted after the services started must survive the remaining finalization"
step psql_q "insert into aegis.fx_core_item (name) values ('written-after-start-50') returning id"
step "=137" ctlf kill:journal-closed resolve
step journal_step
step "=2" ctl resolve
step expect_in_log "was already finalized"
step ctl status
step psql_q "select count(*) as kept_write from aegis.fx_core_item where name = 'written-after-start-50'"
step psql_q "select outcome, count(*) from aegis_ops.update_marker group by 1 order by 1"
step bash -c "cat '$(evidence_of 1)/journal.json'"
step psql_q "select to_regclass('aegis.fx_fail_partial') is null as partial_table_absent, (select count(*) from aegis.fx_core_item where name like '%-mutated') as mutated_rows, (select count(*) from aegis.django_migrations where app = 'fx_fail') as recorded"
step https_get "$SCR/server-ca.pem" /items
step bash -c "ls '$(evidence_of 1)'"

section 55-partial-and-resume
step "=2" ctl update fpartial
step expect_in_log '"decision": "PREVIOUS_COMPATIBLE"'
step psql_q "select app || '.' || name from aegis.django_migrations where app = 'fx_partial' order by 1"
step https_get "$SCR/server-ca.pem" /items
note "Refused resume: a corrected release whose already-applied migration file was edited"
step "=2" ctl update fpartialbad
step expect_in_log "refusing to migrate: applied migrations without a matching integrity record"
step expect_in_log '"decision": "PREVIOUS_EXACT"'
note "Resume: corrected release with a byte-identical applied migration applies only the failed one"
note "F-015: interrupted right after the migration job succeeded, and at each finalization point"
step "=137" ctlf kill:migrated update fpartialfix
step journal_step; step marker_of
note "Refusal replay (COORD-20261220-PO-004): a docker shim turns 'docker stop' into a no-op, so the proxy that"
note "resolve must stop keeps running. resolve must refuse (exit 4, STOP_UNVERIFIED) with the journal file, its"
note "step and the update marker unchanged and without starting anything; the next resolve, with the shim gone,"
note "must recover (it is the interrupted finalization below)"
mkdir -p "$SCR/stuckshim"
printf '#!/bin/sh\n[ "$1" = stop ] && { echo "TEST SHIM: docker stop ignored: $*" >&2; exit 0; }\nexec "%s" "$@"\n' "$REAL_DOCKER" > "$SCR/stuckshim/docker"; chmod 755 "$SCR/stuckshim/docker"
stuck_resolve(){ PATH="$SCR/stuckshim:$PATH" ctl resolve; }
proj_of(){ sed -n 's/^AEGIS_PROJECT=//p' "$H/config/aegis.env"; }
running_of(){ docker ps -q --filter "label=com.docker.compose.project=$(proj_of)" --filter "label=com.docker.compose.service=$1" | wc -l; }
refusal_state(){ echo "journal $(sha256sum < "$H/state/journal.json" | cut -c1-64) step=$(journal_step) marker=$(marker_of "$(cur db)") app=$(running_of app) proxy=$(running_of proxy) migrate=$(running_of migrate)"; }
J55=$(refusal_state); echo "$J55" >> "$LOG"
step bash -c "[ '$(running_of proxy)' = 1 ] && echo 'proxy running before the replay'"
step "=4" stuck_resolve
step expect_in_log "STOP_UNVERIFIED: writer container.s. still running .proxy [0-9a-f]+.; the journal is kept"
step bash -c "[ \"\$1\" = \"\$2\" ] && echo \"unchanged: \$1\"" _ "$J55" "$(refusal_state)"
step bash -c "[ '$(journal_step)' = migrating ] && [ '$(marker_of "$(cur db)")' = '<open>' ] && [ '$(running_of app)' = 0 ] && echo 'journal step migrating, marker open, app not started'"
step "=137" ctlf kill:finalize-before-marker resolve
step expect_in_log "stopping leftover proxy container"
step expect_in_log "the migration job had completed"
step "=137" ctlf kill:finalize-after-select resolve
step marker_of
step "=137" ctlf kill:finalize-after-start resolve
step https_get "$SCR/server-ca.pem" /readyz
step psql_q "insert into aegis.fx_core_item (name) values ('written-after-start-55') returning id"
step ctl resolve
step ctl status
step psql_q "select count(*) as kept_write from aegis.fx_core_item where name = 'written-after-start-55'"
step psql_q "select outcome from aegis_ops.update_marker order by created_at desc limit 1"
step psql_q "select count(*) as backfilled_rows from aegis.fx_partial_event"
step psql_q "select app || '.' || name || ' ' || left(sha256, 12) from aegis.aegis_migration_integrity where app = 'fx_partial' order by 1"
step https_get "$SCR/server-ca.pem" /readyz

section 60-evidence-binding
note "The gate refuses evidence that is missing, altered, closed, for another artifact or the wrong mode (live database)"
EVF=$(evidence_of 1); EVP=$(evidence_of 3)
: > "$SCR/empty.json"
step "=4" gate_raw update fpartialfix aegis "$SCR/empty.json" "$(sha256sum < "$SCR/empty.json" | cut -d' ' -f1)"
sed 's/"writers_stopped": true/"writers_stopped": true /' "$EVF/record.json" > "$SCR/tampered.json"
step "=4" gate_raw update fpartialfix aegis "$SCR/tampered.json" "$(cat "$EVF/record.sha256")"
step expect_in_log "does not match the installer's digest"
note "Record of a completed (closed) update"
step "=4" gate_raw update fpartialfix aegis "$EVF/record.json" "$(cat "$EVF/record.sha256")"
step expect_in_log "already closed"
note "Stale record of an earlier update"
step "=4" gate_raw update fpartial aegis "$EVP/record.json" "$(cat "$EVP/record.sha256")"
step expect_in_log "stale or foreign record"
note "Record for release fpartialfix presented with the fpartialbad image"
step "=4" gate_raw update fpartialbad aegis "$EVF/record.json" "$(cat "$EVF/record.sha256")"
step expect_in_log "differ from the recorded target artifact"
note "Recovery mode against the updated (not restored) database"
step "=4" gate_raw recovery f2 aegis "$EVF/record.json" "$(cat "$EVF/record.sha256")"
step expect_in_log "newly restored database"

section 65-non-atomic-failure-and-recovery
step "=3" ctl update fnonatomic
step expect_in_log '"decision": "RESTORE_REQUIRED"'
step psql_q "select column_name from information_schema.columns where table_schema = 'aegis' and table_name = 'fx_core_item' order by 1"
note "Restore required: the app stays stopped; start and a plain compose start are refused"
step "=5" ctl start
step '!0' D fpartialfix aegis up -d --no-deps --wait --wait-timeout 25 app
step D fpartialfix aegis stop app
note "F-021: recover's preflight: a pinned runtime image is absent and the registry unreachable; refused before any restore"
step bash -c "ids=\$(docker ps -aq --filter 'label=com.docker.compose.project=$PROJECT' --filter 'label=com.docker.compose.service=proxy-init'); [ -z \"\$ids\" ] || docker rm \$ids"
step docker rmi "$PI_REF"
step registry_block
STATE65=$(cat "$H/state/current.json" "$H/state/journal.json")
step "=5" traced ctl recover; step expect_in_log "proxy-init image docker.io/library/busybox:.* is not present and cannot be pulled through Compose"
step compose_pulled proxy-init
step bash -c "[ \"\$(cat '$H/state/current.json' '$H/state/journal.json')\" = '$STATE65' ] && echo 'selected release, database and journal unchanged'"
step journal_step
step psql_q "select count(*) as restored_databases from pg_database where datname like 'aegis_r%'" aegis
step registry_unblock
EVN=$(evidence_of 1)
note "Refused: altered update record (host evidence)"
cp -p "$EVN/record.json" "$SCR/record.orig"; chmod u+w "$EVN/record.json"; sed -i 's/"runtime_sessions": 0/"runtime_sessions": 0 /' "$EVN/record.json"
step "=4" ctl recover; step expect_in_log "does not match its stored digests"
cp -p "$SCR/record.orig" "$EVN/record.json"
note "Refused: corrupted backup; no database is created"
cp -p "$EVN/backup.dump" "$SCR/dump.orig"; printf 'corrupt' | dd of="$EVN/backup.dump" bs=1 seek=200 conv=notrunc 2>/dev/null
step "=4" ctl recover; step expect_in_log "REFUSED: backup file does not match the recorded digest"
step psql_q "select count(*) as restored_databases from pg_database where datname like 'aegis_r%'" aegis
cp -p "$SCR/dump.orig" "$EVN/backup.dump"
note "F-016: the previous release replaced by a validly signed twin: recover refuses before restoring"
step swap_release fpartialfix "$WORK/home-twin/releases/fpartialfix"
step "=4" ctl recover; step expect_in_log "is not the artifact recorded for this update"
step psql_q "select count(*) as restored_databases from pg_database where datname like 'aegis_r%'" aegis
step unswap_release fpartialfix
note "F-015: a restore interrupted before its gate is abandoned, never selected; recover restores afresh"
step "=137" ctlf kill:restored recover
step journal_step
step "=3" ctl resolve; step expect_in_log "abandoned"
step ctl status
note "Recover: verified backup into a new database, attestation, recovery gate before cutover (interrupted after the marker)"
step "=137" ctlf kill:finalize-after-marker recover
step expect_in_log '"decision": "RESTORED_VERIFIED"'
step "=5" ctl recover; step expect_in_log "recover needs an update"
step "=137" ctlf kill:finalize-after-start resolve
NEWDB=$(cur db); note "restored database: $NEWDB"
step https_get "$SCR/server-ca.pem" /items
step shell_and_meta
step psql_q "insert into aegis.fx_core_item (name) values ('written-after-start-65') returning id" "$NEWDB"
step ctl resolve
step ctl status
step bash -c "[ \"\$(python3 -c 'import json;print(json.load(open(\"$H/state/current.json\"))[\"db\"])')\" = '$NEWDB' ] && echo 'no second cutover'"
step psql_q "select datname from pg_database where datname like 'aegis_r%' order by 1" aegis
step psql_q "select count(*) as kept_write from aegis.fx_core_item where name = 'written-after-start-65'" "$NEWDB"
step psql_q "delete from aegis.fx_core_item where name = 'written-after-start-65'" "$NEWDB"
step psql_q "select update_id, outcome from aegis_ops.update_marker order by created_at desc limit 1" "$NEWDB"
note "Roles, grants and schema of the restored database equal the original's"
for q in "select pg_get_userbyid(datdba), datacl from pg_database where datname = current_database()" \
         "select nspname, pg_get_userbyid(nspowner), nspacl from pg_namespace where nspname in ('aegis','aegis_ops','public') order by 1" \
         "select n.nspname, c.relname, c.relkind, pg_get_userbyid(c.relowner), c.relacl from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname in ('aegis','aegis_ops') and c.relkind in ('r','S') and c.relname not like 'fx_nonatomic%' order by 1, 2"; do
  step bash -c "diff <(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d aegis -Atc \"$q\") <(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d '$NEWDB' -Atc \"$q\") && echo identical"
done
step manage_rt fpartialfix "$NEWDB" role_check --as app --table fx_core_item
step psql_q "select count(*) as failed_database_kept from pg_database where datname = 'aegis'" "$NEWDB"
note "The recovery gate refuses a restored database whose data no longer equals the recovery point"
step psql_q "update aegis.fx_core_item set name = name || '-x' where id = 1" "$NEWDB"
step "=4" gate_raw recovery fpartialfix "$NEWDB" "$EVN/record.json" "$(cat "$EVN/record.sha256")"
step expect_in_log "data differs from the recovery point"
step psql_q "update aegis.fx_core_item set name = left(name, -2) where id = 1" "$NEWDB"
step gate_raw recovery fpartialfix "$NEWDB" "$EVN/record.json" "$(cat "$EVN/record.sha256")"

section 66-cross-image-restore
# F-019: the backup captured by the product-to-f1 update was written by pg_dump in the PRODUCT
# release's database container (the pinned official image); it is restored with the same steps
# aegisctl's recover uses (new database, revoked PUBLIC access, pg_restore --exit-on-error,
# recovery attestation) into the database container that runs now and must pass the recovery
# gate (data, ACLs, migration integrity). Section 68 repeats an update across two official
# PostgreSQL digests (fdbpin) and back.
XDB=zz_xrestore
CAPTURE_IMG=${CAPTURE_DB#* }; RESTORE_DB=$(db_container); RESTORE_IMG=${RESTORE_DB#* }
note "capture image: $CAPTURE_IMG; restore image: $RESTORE_IMG (pinned official image $DB_ID, $DB_REF)"
step bash -c "[ '$CAPTURE_IMG' = '$DB_ID' ] && [ '$RESTORE_IMG' = '$DB_ID' ] && echo 'captured and restored under the pinned official PostgreSQL image'"
step bash -c "docker exec '$PROJECT-db-1' postgres --version; python3 -c 'import json;r=json.load(open(\"$EVF1/record.json\"));print(\"record\", r[\"update_id\"], r[\"previous\"][\"release\"], \"->\", r[\"target\"][\"release\"], \"backup\", r[\"backup\"][\"sha256\"], r[\"backup\"][\"bytes\"])'"
step bash -c "[ \"\$(sha256sum < '$EVF1/backup.dump' | cut -d' ' -f1)\" = \"\$(python3 -c 'import json;print(json.load(open(\"$EVF1/record.json\"))[\"backup\"][\"sha256\"])')\" ] && [ \"\$(sha256sum < '$EVF1/record.json' | cut -d' ' -f1)\" = \"\$(cat '$EVF1/record.sha256')\" ] && echo 'backup and record match their recorded digests'"
xpsql(){ docker exec -i "$PROJECT-db-1" psql -X -q -v ON_ERROR_STOP=1 -U aegis_bootstrap -d "$1" -Atc "$2"; }
step xpsql postgres "create database $XDB"
step xpsql postgres "revoke all on database $XDB from public; grant connect on database $XDB to aegis_migrator, aegis_app"
step xpsql "$XDB" "revoke all on schema public from public"
step bash -c "docker exec -i '$PROJECT-db-1' pg_restore -U aegis_bootstrap -d $XDB --exit-on-error < '$EVF1/backup.dump' && echo 'pg_restore completed under the restore image'"
step xpsql "$XDB" "insert into aegis_ops.recovery (update_id, dump_sha256, record_sha256) values ('$(basename "$EVF1")', '$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["backup"]["sha256"])' "$EVF1/record.json")', '$(cat "$EVF1/record.sha256")')"
note "Recovery gate from the product release's image against the restored database: RESTORED_VERIFIED"
step gate_raw recovery "$PRODUCT" "$XDB" "$EVF1/record.json" "$(cat "$EVF1/record.sha256")"
step expect_in_log '"decision": "RESTORED_VERIFIED"'
note "Restored database: owner, database and schema ACLs, row counts as recorded, collation version and checksums"
step xpsql "$XDB" "select pg_get_userbyid(datdba), datacl, datcollate, datctype, coalesce(datcollversion, '-'), coalesce(pg_database_collation_actual_version(oid), '-') from pg_database where datname = current_database()"
step bash -c "r=\$(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d $XDB -Atc \"select count(*) from pg_database where datname = current_database() and datcollversion is distinct from pg_database_collation_actual_version(oid)\"); echo \"collation version mismatches: \$r\"; [ \"\$r\" = 0 ]"
step xpsql "$XDB" "select nspname, pg_get_userbyid(nspowner), nspacl from pg_namespace where nspname in ('aegis','aegis_ops','public') order by 1"
step xpsql "$XDB" "select current_setting('data_checksums'), current_setting('server_version'), (select coalesce(checksum_failures, 0) from pg_stat_database where datname = current_database())"
step xpsql "$XDB" "select app || '.' || name from aegis.django_migrations order by 1"
step DC "$H" "$PROJECT" "$PRODUCT" "$XDB" run --rm -T --no-deps app python /app/manage.py role_check --as app
step xpsql postgres "drop database $XDB"
step bash -c "[ \"\$(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d postgres -Atc \"select count(*) from pg_database where datname = '$XDB'\")\" = 0 ] && echo 'test database removed'"
unset -f xpsql

section 68-database-pin-finalization
note "F-015: update to a release whose bundle pins another database image; finalization interrupted after the selection and after the start"
note "fdbpin database image: $DBPIN ($(cat "$REL/fdbpin.db-ref")); product: $DB_ID"
step bash -c "[ '$DBPIN' != '$DB_ID' ] && echo 'two different official PostgreSQL images'"
step db_container
step "=137" ctlf kill:finalize-after-select update fdbpin
step journal_step; step db_container
step "=137" ctlf kill:finalize-after-start resolve
step https_get "$SCR/server-ca.pem" /readyz
DBC=$(db_container); note "serving database container: $DBC"
step psql_q "insert into aegis.fx_core_item (name) values ('written-after-start-68') returning id"
note "A late retry must keep the database container that serves the selected release"
step ctl resolve
step bash -c "[ \"\$(docker inspect '$PROJECT-db-1' --format '{{.Id}} {{.Image}}')\" = '$DBC' ] && [ '${DBC#* }' = '$DBPIN' ] && echo 'same database container, fdbpin database image'"
step ctl status
step psql_q "select count(*) as kept_write from aegis.fx_core_item where name = 'written-after-start-68'"
step psql_q "select outcome from aegis_ops.update_marker order by created_at desc limit 1"
step storage_compare "$SCR/storage-official.txt"
step storage_verify
note "Back to the fixtures' database pin; the data stays"
step ctl update fpartialfix
step db_container
step svc_image db "$DB_ID"
step psql_q "select count(*) as kept_write from aegis.fx_core_item where name = 'written-after-start-68'"
step storage_compare "$SCR/storage-official.txt"
step storage_verify
step psql_q "delete from aegis.fx_core_item where name = 'written-after-start-68'"

section 69-resolve-preflight
# F-022: `resolve` of an interrupted update checks every release its journal phase needs (and has
# Compose pull their pinned images) before it stops, starts or writes anything. An update to
# fdbpin (same application as fpartialfix, another official PostgreSQL pin) is interrupted with
# the journal at 'migrating', before the migration job, so fdbpin's database image is not in use.
FDB_REF=$(cat "$REL/fdbpin.db-ref")
resolve_state(){ cat "$H/state/current.json"; echo; cat "$H/state/journal.json"; echo
  docker ps -a --filter "label=com.docker.compose.project=$PROJECT" --format '{{.ID}} {{.Names}} {{.Image}} {{.State}}' | sort; }
read_only_calls(){ # the traced command made no state-changing docker call: inspections and the Compose pull preflight only
  local other; other=$(grep -vE '^(info --format .*|image inspect .*|compose -p [^ ]+ --project-directory .* pull --quiet --policy missing [a-z -]+)$' "$SCR/docker-calls.log")
  [ -z "$other" ] && echo "only inspections and the Compose pull preflight" || { echo "state-changing or unexpected calls:"; echo "$other"; return 1; }; }
note "Interrupted update: journal at 'migrating', the migration job not started"
step "=137" ctlf kill:migrating update fdbpin
step journal_step
step bash -c "[ \"\$(python3 -c 'import json;print(json.load(open(\"$H/state/journal.json\"))[\"step\"])')\" = migrating ]"
step svc_image db "$DB_ID"
note "Registry unreachable; the target's PostgreSQL pin (fdbpin only) is removed"
step registry_block
step docker rmi "$FDB_REF"
BEFORE69=$(resolve_state); echo "$BEFORE69" >> "$LOG"
same69(){ diff <(echo "$BEFORE69") <(resolve_state) && echo 'journal, selected release and database, containers unchanged'; }
step "=5" traced ctl resolve
step expect_in_log "db image docker.io/library/postgres:.*@${FDB_REF##*@} is not present and cannot be pulled through Compose"
step compose_pulled db
step read_only_calls
step same69
note "A pin both releases need is removed too: refused at the previous release's preflight"
step bash -c "ids=\$(docker ps -aq --filter 'label=com.docker.compose.project=$PROJECT' --filter 'label=com.docker.compose.service=proxy-init'); [ -z \"\$ids\" ] || docker rm \$ids"
step docker rmi "$PI_REF"
BEFORE69=$(resolve_state); echo "$BEFORE69" >> "$LOG"
step "=5" traced ctl resolve
step expect_in_log "proxy-init image docker.io/library/busybox:.* is not present and cannot be pulled through Compose"
step compose_pulled proxy-init
step read_only_calls
step same69
note "Registry reachable again: resolve pulls both pins through Compose, finds the target's migrations complete and finalizes"
step registry_unblock
step traced ctl resolve
step bash -c "grep -cE '^compose -p .* pull --quiet --policy missing (proxy-init|db)\$' '$SCR/docker-calls.log' | grep -qx 2 && grep -E ' pull ' '$SCR/docker-calls.log'"
step expect_in_log "finalized: completed"
selected_is(){ ! test -e "$H/state/journal.json" && [ "$(cur release)" = "$1" ] && echo "no open journal; selected: $(cat "$H/state/current.json")"; }
step selected_is fdbpin
step https_get "$SCR/server-ca.pem" /readyz
step svc_image db "$DBPIN"
note "Back to fpartialfix for the following sections"
step ctl update fpartialfix
step svc_image db "$DB_ID"
unset -f resolve_state read_only_calls same69 selected_is

section 70-relay-mode
note "Relay: installer-generated operator-proxy client CA; the operator's proxy is the public endpoint"
step svc_image proxy "$PROXY_ID"
step ctl relay-credentials "$SCR/operator-credentials" --days 2
newca "Rogue client CA" "$SCR/rogue-ca"
leaf operator-proxy "$SCR/rogue-ca" "$SCR/rogue" 'extendedKeyUsage=clientAuth'
set_config AEGIS_PROXY_MODE relay
step ctl start
FIX="$SCR/operator-fixture"; mkdir -p "$FIX"
cp "$SCR/server.pem" "$FIX/cert.pem"; cp "$SCR/server.key" "$FIX/key.pem"; cp "$SCR/server-ca.pem" "$FIX/ca.pem"
cp "$SCR/operator-credentials/client.pem" "$FIX/operator-client.pem"; cp "$SCR/operator-credentials/client.key" "$FIX/operator-client.key"
sed "s/RELAY_PORT/$PORT/; s/127.0.0.1:9443/127.0.0.1:$OPORT/" "$HERE/fixtures/operator-proxy/nginx.conf" > "$FIX/nginx.conf"
chown -R 101:101 "$FIX"; chmod 0400 "$FIX"/*.key "$FIX/key.pem"
step docker run -d --name "$OPERATOR" --network host --user 101:101 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
     --tmpfs /tmp:uid=101,gid=101 -v "$FIX:/fixture:ro" --entrypoint nginx "$NGINX_IMAGE" -c /fixture/nginx.conf -g 'daemon off;'
sleep 2
note "Through the operator proxy (TLS on 127.0.0.1:$OPORT) with spoofed forwarding headers"
curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$OPORT:127.0.0.1" -o - -w ' http=%{http_code}\n' \
     "${SPOOF[@]}" "https://aegis.test:$OPORT/whoami" > "$SCR/whoami-relay.txt" 2>&1
step check_whoami "$SCR/whoami-relay.txt" 10.174.91.2
note "Denied in the TLS handshake: no client certificate, or one from an untrusted CA"
step '!0' https_get "$SCR/server-ca.pem" /readyz
step '!0' https_get "$SCR/server-ca.pem" /readyz --cert "$SCR/rogue.pem" --key "$SCR/rogue.key"
note "Even the trusted client cannot inject forwarding headers, and a foreign Host is rejected"
https_get "$SCR/server-ca.pem" /whoami --cert "$FIX/operator-client.pem" --key "$FIX/operator-client.key" "${SPOOF[@]}" > "$SCR/whoami-trusted.txt" 2>&1
step check_whoami "$SCR/whoami-trusted.txt"
step "=22" https_get "$SCR/server-ca.pem" /readyz --cert "$FIX/operator-client.pem" --key "$FIX/operator-client.key" -H 'Host: evil.test'
egress_checks app
note "PO-006 (ADR-034 D7): relay with validated operator-proxy ranges. Too wide or wildcard ranges are refused before anything changes; with the proxy's own source range Caddy trusts the operator's X-Forwarded-For (strictly) and sets the operator's client address"
ING=$(docker network inspect "${PROJECT}_ingress" --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}' | tr ' ' '\n' | grep -m1 '\.')
step echo "ingress IPv4 subnet (Caddy's view of the operator proxy): $ING"
set_config AEGIS_RELAY_TRUSTED_CIDRS 10.0.0.0/8
step "=5" ctl start; step expect_in_log "AEGIS_RELAY_TRUSTED_CIDRS: entry 1 is wider than /16"
set_config AEGIS_RELAY_TRUSTED_CIDRS 0.0.0.0/0
step "=5" ctl start; step expect_in_log "AEGIS_RELAY_TRUSTED_CIDRS: entry 1 allows every address"
note "The running relay keeps serving through the operator proxy after both refusals"
step curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$OPORT:127.0.0.1" -o /dev/null -w 'http=%{http_code}\n' "https://aegis.test:$OPORT/readyz"
set_config AEGIS_RELAY_TRUSTED_CIDRS "$ING"
step ctl start
step ctl proxy-check; step expect_in_log '"client_trust": "relay"'
curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$OPORT:127.0.0.1" -o - -w ' http=%{http_code}\n' \
     "${SPOOF[@]}" "https://aegis.test:$OPORT/whoami" > "$SCR/whoami-relay-trusted.txt" 2>&1
step check_whoami "$SCR/whoami-relay-trusted.txt" 10.174.91.2 127.0.0.1
set_config AEGIS_RELAY_TRUSTED_CIDRS -
step ctl start
step ctl proxy-check; step expect_in_log '"client_trust": "none"'
step docker rm -f "$OPERATOR"
note "Refused configuration: relay mode with another certificate source"
set_config AEGIS_TLS_MODE internal
step "=5" ctl start
set_config AEGIS_TLS_MODE files

section 75-internal-ca
set_config AEGIS_PROXY_MODE integrated; set_config AEGIS_TLS_MODE internal
step ctl start
step svc_image proxy "$PROXY_ID"
for _ in $(seq 1 20); do docker exec "$PROJECT-proxy-1" cat /data/caddy/pki/authorities/local/root.crt > "$SCR/caddy-root.pem" 2>/dev/null && [ -s "$SCR/caddy-root.pem" ] && break; sleep 1; done
step openssl x509 -in "$SCR/caddy-root.pem" -noout -subject
step https_get "$SCR/caddy-root.pem" /readyz
step '!0' https_get "$SCR/server-ca.pem" /readyz

section 80-acme-local-ca
note "Each mode names exactly one certificate source (offline caddy adapt of the shipped configuration)"
for mode in files internal acme acme-private; do
  docker run --rm --network none -e AEGIS_SITE=aegis.test -e AEGIS_PROXY_MODE=integrated -e AEGIS_CLIENT_TRUST=none -e AEGIS_TLS_MODE=$mode \
    -e AEGIS_ACME_DIRECTORY=https://acme.test:9000/acme/local/directory -e AEGIS_ACME_EMAIL=ops@aegis.test \
    -v "$H/releases/$(cur release)/bundle/caddy:/etc/caddy:ro" "$PROXY_REF" caddy adapt --config /etc/caddy/Caddyfile > "$SCR/adapt-$mode.json" 2>"$SCR/adapt-$mode.err"
  step python3 -c "import json,sys;d=json.load(open('$SCR/adapt-$mode.json'));t=d.get('apps',{}).get('tls',{});pol=t.get('automation',{}).get('policies',[]);iss=[i for p in pol for i in p.get('issuers',[])];files=bool(t.get('certificates',{}).get('load_files'));print('$mode','load_files' if files else '',[{k:v for k,v in i.items() if k in ('module','ca','email','trusted_roots_pem_files')} for i in iss]);n=len(iss)+int(files);sys.exit(0 if n==1 else 1)"
done
note "F-018 (GHSA-mgcc-cww5-fp2q): go-jose v3 parses client-supplied JWKs only in Caddy's ACME server (acme_server handler, smallstep acme/api); no shipped mode configures it"
docker run --rm --network none -e AEGIS_SITE=aegis.test -e AEGIS_PROXY_MODE=relay -e AEGIS_CLIENT_TRUST=none -e AEGIS_TLS_MODE=files \
  -v "$H/releases/$(cur release)/bundle/caddy:/etc/caddy:ro" "$PROXY_REF" caddy adapt --config /etc/caddy/Caddyfile > "$SCR/adapt-relay-files.json" 2>"$SCR/adapt-relay.err"
step python3 - "$SCR" <<'PY'
import json, pathlib, sys
def walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)
bad = 0
for f in sorted(pathlib.Path(sys.argv[1]).glob("adapt-*.json")):
    d = json.loads(f.read_text())
    handlers = sorted({n["handler"] for n in walk(d) if isinstance(n.get("handler"), str)})
    acme_server = [n for n in walk(d) if n.get("handler") == "acme_server"]
    print(f.name, "http handlers:", handlers, "pki:", sorted(d.get("apps", {}).get("pki", {}).get("certificate_authorities", {})))
    bad += len(acme_server)
print("acme_server handlers in shipped configurations:", bad)
sys.exit(1 if bad else 0)
PY
note "Refused configuration: ACME without an explicit directory"
set_config AEGIS_TLS_MODE acme
step "=5" ctl start
note "Local ACME CA fixture on the ingress network (no public CA)"
step docker run -d --name "$ACMECA" --network "${PROJECT}_ingress" --network-alias acme.test --read-only --cap-drop ALL \
     --security-opt no-new-privileges:true --user 10003:10003 --tmpfs /data:uid=10003,gid=10003,mode=0700 --tmpfs /config:uid=10003,gid=10003,mode=0700 \
     -v "$HERE/fixtures/acme-ca:/etc/acme-fixture:ro" "$CADDY_IMAGE" caddy run --config /etc/acme-fixture/Caddyfile --adapter caddyfile
for _ in $(seq 1 30); do docker exec "$ACMECA" cat /data/caddy/pki/authorities/local/root.crt > "$SCR/acme-root.pem" 2>/dev/null && [ -s "$SCR/acme-root.pem" ] && break; sleep 1; done
step openssl x509 -in "$SCR/acme-root.pem" -noout -subject -fingerprint -sha256
cp "$SCR/acme-root.pem" "$H/certs/acme-root.pem"; chmod 0444 "$H/certs/acme-root.pem"
set_config AEGIS_TLS_MODE acme-private; set_config AEGIS_ACME_DIRECTORY https://acme.test:9000/acme/local/directory; set_config AEGIS_ACME_EMAIL ops@aegis.test
step ctl start
ok=0; for _ in $(seq 1 60); do https_get "$SCR/acme-root.pem" /readyz >/dev/null 2>&1 && { ok=1; break; }; sleep 2; done
step svc_image proxy "$PROXY_ID"
note "ACME issuance observed: $ok"
step https_get "$SCR/acme-root.pem" /readyz
step bash -c "openssl s_client -connect 127.0.0.1:$PORT -servername aegis.test -CAfile '$SCR/acme-root.pem' -verify_return_error </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -ext subjectAltName -dates"
note "No fallback: the served certificate is not from Caddy's internal CA or the operator CA"
step '!0' https_get "$SCR/caddy-root.pem" /readyz
step '!0' https_get "$SCR/server-ca.pem" /readyz
step bash -c "docker logs '$PROJECT-proxy-1' 2>&1 | grep -iE 'obtain|certificate obtained|acme' | cut -c1-400 | tail -12"
step docker rm -f "$ACMECA"
set_config AEGIS_TLS_MODE files; set_config AEGIS_ACME_DIRECTORY -; set_config AEGIS_ACME_EMAIL -
step ctl start
step https_get "$SCR/server-ca.pem" /readyz

if [ "${AEGIS_TEST_IPV6:-1}" = 1 ]; then
section 85-ipv6
note "A second, dual-stack installation: IPv6 subnets on all networks, HTTPS published on ::1"
H6="$WORK/home6"
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORT6" --ipv6 --https-bind6 ::1 --project "$PROJECT6" --ipv4-edge 10.174.96.0/24
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" identity init  # DEC-085
cp "$SCR/server.pem" "$H6/certs/cert.pem"; cp "$SCR/server.key" "$H6/certs/key.pem"; chown 10002:10002 "$H6/certs/key.pem"; chmod 0400 "$H6/certs/key.pem"
sed -i "s/^AEGIS_IPV6=1/AEGIS_IPV6=1\nAEGIS_IPV6_BACKEND=fd00:ae91:${RUN_ID:0:4}:1::\/64\nAEGIS_IPV6_EDGE=fd00:ae91:${RUN_ID:0:4}:2::\/64\nAEGIS_IPV6_INGRESS=fd00:ae91:${RUN_ID:0:4}:3::\/64/" "$H6/config/aegis.env"
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" release-add "$REL/f1"
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" install f1
note "A new data directory initialised by the fixtures' PostgreSQL image (in candidate mode: the candidate, as 999:999)"
step svc_image db "$DB_ID" "$PROJECT6"; step svc_image proxy "$PROXY_ID" "$PROJECT6"
for n in backend edge ingress; do step docker network inspect "${PROJECT6}_$n" --format "$n internal={{.Internal}} ipv6={{.EnableIPv6}} {{range .IPAM.Config}}{{.Subnet}} {{end}}"; done
step curl -sS --fail-with-body --noproxy '*' -6 --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORT6:[::1]" -w ' http=%{http_code}\n' "https://aegis.test:$PORT6/items"
step curl -sS --fail-with-body --noproxy '*' -4 --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORT6:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORT6/readyz"
step docker inspect "$PROJECT6-app-1" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{$v.IPAddress}} {{$v.GlobalIPv6Address}}; {{end}}'
note "PO-006: dual-stack edge plan: Caddy at the second host of both edge subnets, the app's peers and subnets from the same plan, forged client address replaced over IPv6"
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" proxy-check
PEER6=$(python3 -c "import ipaddress,sys;print(ipaddress.ip_network(sys.argv[1]).network_address+2)" "fd00:ae91:${RUN_ID:0:4}:2::/64")
step expect_in_log "\"ipv6_address\": \"$PEER6\""
step expect_in_log '"ipv4_address": "10.174.96.2"'
step docker inspect "$PROJECT6-proxy-1" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{$v.IPAddress}} {{$v.GlobalIPv6Address}}; {{end}}'
curl -sS --noproxy '*' -6 --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORT6:[::1]" -o - -w ' http=%{http_code}\n' "${SPOOF[@]}" "https://aegis.test:$PORT6/whoami" > "$SCR/whoami-ipv6.txt" 2>&1
step check_whoami "$SCR/whoami-ipv6.txt"
step python3 -c "import json,sys;b=json.loads(open(sys.argv[1]).read().rsplit(' http=',1)[0]);print(b['remote_addr']);sys.exit(0 if b['remote_addr'] in sys.argv[2:] else 1)" "$SCR/whoami-ipv6.txt" 10.174.96.2 "$PEER6"
note "PO-009 / PO-013 dual stack: the three networks created by aegisctl and recorded by ID (F-091, DEC-071); a target without the app's edge attachment is refused before the journal; a disconnected app is reported and restored by start on the same network ID (F-092)"
A6(){ python3 "$WORK/bootstrap/aegisctl" --home "$H6" "$@"; }
step net_records "$H6" created created created
step A6 release-add "$REL/fnoappedge"
step "=5" A6 update fnoappedge; step expect_in_log "service app is not attached to the edge network"
step bash -c "test ! -e '$H6/state/journal.json' && echo 'no journal'"
EDGE6_ID=$(docker network inspect "${PROJECT6}_edge" --format '{{.Id}}')
step docker network disconnect "${PROJECT6}_edge" "$PROJECT6-app-1"
step "=1" A6 proxy-check; step expect_in_log "running app is not attached to edge network ${PROJECT6}_edge \\(${EDGE6_ID:0:12}\\)"
step A6 start
step A6 proxy-check
step bash -c "[ \"\$(docker inspect '$PROJECT6-app-1' --format '{{(index .NetworkSettings.Networks \"${PROJECT6}_edge\").NetworkID}}')\" = '$EDGE6_ID' ] && echo 'app back on edge network ${EDGE6_ID:0:12}'"
note "The app reaches the database over IPv6 on the internal network"
step DC "$H6" "$PROJECT6" f1 aegis exec -T app python3 -c "import socket;a=[i[4][0] for i in socket.getaddrinfo('db',5432,socket.AF_INET6)];print(a);s=socket.create_connection((a[0],5432),timeout=5);print('connected over IPv6')"
note "No IPv6 egress from the app"
step DC "$H6" "$PROJECT6" f1 aegis exec -T app python3 - app < "$HERE/route-check.py"
step '!0' DC "$H6" "$PROJECT6" f1 aegis exec -T app python3 -c "import socket;socket.create_connection(('2606:4700:4700::1111',443),timeout=5)"
step inspect_containers "$PROJECT6"
step DC "$H6" "$PROJECT6" f1 aegis down -v
step net_rm "$H6"
fi

section 86-identity-proxy-peer
note "WP-004 isolated proxy verification (COORD-20261222-PO-021): disposable Compose fixtures per proxy mode with this run's app image (identity test profile, this checkout's backend/ mounted read-only), the product's pinned PostgreSQL and Caddy and the pinned nginx client. Planned edge allocation, exact peer per family, adapted-route guard, wrong/missing peer, forged header, direct access, restart/upgrade, health. Not the product installer; no live target."
PEER_V6=""; [ "${AEGIS_TEST_IPV6:-1}" = 1 ] && PEER_V6="--ipv6"
step python3 -I -B "$REPO/backend/identity_tests/proxy_peer.py" --app-image "$APP_TAG" --caddy "$CADDY_IMAGE" --db "$DB_REF" --client "$NGINX_IMAGE" $PEER_V6
step expect_in_log "PO-021 proxy peer fixture: PASS"

fi  # in_group core (40-86)

if in_group identity; then  # F-100: sections 87-88 (group identity)
section 87-edge-integration
note "WP-004 O1 proxy integration (COORD-20261224-PO-006, ADR-034 D7): the installer plans the edge network from the signed bundle's aegis_edge.py (= backend/identity/edge.py), verifies the effective Compose and adapted Caddy configuration before every start, update and install, and the live addresses after it. Its own installation (integrated mode) from a release that predates the integration; no identity route, application trust or migration is added."
HE="$WORK/home-edge"; PE="${PROJECT}edge"; PORTE=8447; HX="$WORK/home-edgex"; PX="${PROJECT}edgex"; PORTX=8448
ce(){ python3 "$WORK/bootstrap/aegisctl" --home "$HE" "$@"; }
cx(){ python3 "$WORK/bootstrap/aegisctl" --home "$HX" "$@"; }
eget(){ local p=$1; shift; curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTE:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$PORTE$p"; }
home_set(){ python3 - "$1/config/aegis.env" "$2" "$3" <<'PY'
import sys
path, key, value = sys.argv[1:]
lines = [l for l in open(path).read().splitlines() if not l.startswith(key + "=")]
if value != "-":
    lines.append(f"{key}={value}")
open(path, "w").write("\n".join(lines) + "\n")
print(f"{key}={value}")
PY
}
edge_ipam(){ docker network inspect "$1_edge" --format '{{json .IPAM.Config}}'; }
curE(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$HE/state/current.json" "$1"; }
DE(){ DC "$HE" "$PE" "$(curE release)" "$(curE db)" "$@"; }
# probe_n2 <project> <planned-peer>: a probe in the app's place (alias "app" on the edge network)
# records what Caddy forwards for a request with forged client headers, two spellings included
probe_n2(){ local proj=$1 peer=$2 out rc
  docker stop "$proj-app-1" >/dev/null || return 1
  docker run -d --name "$proj-n2probe" --network "${proj}_edge" --network-alias app --read-only --cap-drop ALL \
    --security-opt no-new-privileges:true --user 10001:10001 -v "$HERE/edge-probe.py:/probe.py:ro" "$APP_TAG" python -I /probe.py >/dev/null || return 1
  for _ in $(seq 1 20); do out=$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTE:127.0.0.1" \
      -H 'X-Aegis-Client-Ip: 203.0.113.67' -H 'x-aegis-client-ip: 198.51.100.67' -H 'X-Forwarded-For: 203.0.113.66' \
      "https://aegis.test:$PORTE/n2" 2>&1) && [ "${out:0:1}" = "{" ] && break; sleep 1; done
  echo "$out"
  python3 - "$out" "$peer" <<'PY'
import ipaddress, json, sys
got, peer = json.loads(sys.argv[1]), sys.argv[2]
cips = got["client_ip"]
ok = got["peer"] == peer and len(cips) == 1 and cips[0] not in ("203.0.113.67", "198.51.100.67")
ok = ok and str(ipaddress.ip_address(cips[0])) == cips[0]
print("PASS N2: one X-Aegis-Client-Ip set by Caddy, forged values replaced; peer is the planned Caddy address" if ok else "FAIL N2")
sys.exit(0 if ok else 1)
PY
  rc=$?; docker rm -f "$proj-n2probe" >/dev/null; docker start "$proj-app-1" >/dev/null; return $rc; }
step ce init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTE" --project "$PE" --ipv4-edge 10.174.98.0/24
step ce identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HE/certs/cert.pem"; cp "$SCR/server.key" "$HE/certs/key.pem"; chown 10002:10002 "$HE/certs/key.pem"; chmod 0400 "$HE/certs/key.pem"
for r in f2pre fedge fbadcaddy fbadedge fnoappedge ffail; do step ce release-add "$REL/$r"; done
step bash -c "tar -tf '$REL/f2pre/bundle.tar' | grep -c aegis_edge.py; tar -tf '$REL/fedge/bundle.tar' | grep -x aegis_edge.py"

note "A: an installation from before the integration (f2pre registers as f2: no edge plan, Docker-assigned edge subnet)"
step ce install f2
step "=5" ce proxy-check; step expect_in_log "has no edge plan"
step edge_ipam "$PE"
EDGE_PRE=$(edge_ipam "$PE")
step eget /readyz

note "B: a target whose Caddyfile drops the client-address overwrite, and one that puts Caddy on the gateway, are refused by the update preflight; nothing changes and the previous release keeps serving"
step "=5" ce update fbadcaddy; step expect_in_log "X-Aegis-Client-Ip must be set to \{client_ip\} exactly once"
step "=5" ce update fbadedge; step expect_in_log "proxy edge address differs from the plan"
step bash -c "test ! -e '$HE/state/journal.json' && [ \"\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"release\"])' '$HE/state/current.json')\" = f2 ] && echo 'no journal; f2 still selected'"
step bash -c "[ '$EDGE_PRE' = \"\$(docker network inspect '${PE}_edge' --format '{{json .IPAM.Config}}')\" ] && echo 'edge network unchanged'"
step eget /items

note "C: a failed update (ffail) rolls back to the pre-integration release. F-091 / DEC-071: the target's one-off app command runs on the target's planned edge network, so aegisctl replaces the edge network it created for f2 (Docker's layout) by ID; the rollback to f2 keeps the planned network (f2's plan accepts any IPv4 layout); backend and ingress stay"
step net_records "$HE" created created created
EDGE_PRE_ID=$(docker network inspect "${PE}_edge" --format '{{.Id}}')
NETS_C=$(docker network inspect "${PE}_backend" "${PE}_ingress" --format '{{.Id}}' | tr '\n' ' ')
step "=2" ce update ffail; step expect_in_log '"decision": "PREVIOUS_EXACT"'
step bash -c "[ \"\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"release\"])' '$HE/state/current.json')\" = f2 ] && echo 'f2 selected again'"
step expect_in_log "edge network ${PE}_edge \(${EDGE_PRE_ID:0:12}\) removed with [0-9]+ verified container\(s\) of this installation"
step '!0' docker network inspect "$EDGE_PRE_ID" --format '{{.Name}}'
step expect_in_log "network ${PE}_edge \([0-9a-f]{12}\) created by aegisctl and recorded for this installation"
step net_records "$HE" created created created
step bash -c "[ \"\$(docker network inspect '${PE}_backend' '${PE}_ingress' --format '{{.Id}}' | tr '\\n' ' ')\" = '$NETS_C' ] && echo 'backend and ingress unchanged'"
step eget /readyz
step eget /items

note "D: update to the integrated bundle: the planned edge network (aegisctl's own) is used as it is; all three network IDs unchanged; Caddy takes the planned address"
NETS_D=$(docker network inspect "${PE}_backend" "${PE}_edge" "${PE}_ingress" --format '{{.Id}}' | tr '\n' ' ')
step ce update fedge
step net_records "$HE" created created created
step bash -c "[ \"\$(docker network inspect '${PE}_backend' '${PE}_edge' '${PE}_ingress' --format '{{.Id}}' | tr '\\n' ' ')\" = '$NETS_D' ] && echo 'same three network IDs'"
step ce proxy-check; step expect_in_log '"live_problems": \[\]'
step edge_ipam "$PE"
step bash -c "[ \"\$(docker network inspect '${PE}_edge' --format '{{range .IPAM.Config}}{{.Subnet}} {{.Gateway}} {{.IPRange}}{{end}}')\" = '10.174.98.0/24 10.174.98.1 10.174.98.128/25' ] && echo 'planned edge network'"
step docker inspect "$PE-app-1" --format '{{json .NetworkSettings.Networks}}'
step python3 -c "import ipaddress,json,subprocess,sys;n=json.loads(subprocess.run(['docker','inspect',sys.argv[1],'--format','{{json .NetworkSettings.Networks}}'],capture_output=True,text=True,check=True).stdout);a=ipaddress.ip_address(n[sys.argv[2]]['IPAddress']);print('app edge address',a);sys.exit(0 if a in ipaddress.ip_network('10.174.98.128/25') else 1)" "$PE-app-1" "${PE}_edge"
step bash -c "docker inspect '$PE-app-1' --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -E '^AEGIS_PROXY_(PEERS|EDGE_SUBNETS)=' | sort | tr '\n' ' ' | grep -qx 'AEGIS_PROXY_EDGE_SUBNETS=10.174.98.0/24 AEGIS_PROXY_PEERS=10.174.98.2 ' && echo 'app told the planned peer and subnet'"
step '!0' bash -c "docker port '$PE-app-1' | grep ."
eget /whoami "${SPOOF[@]}" > "$SCR/whoami-edge.txt" 2>&1
step check_whoami "$SCR/whoami-edge.txt" 10.174.98.2
step eget /api/v1/meta
step bash -c "[ \"\$(curl -sS --noproxy '*' --cacert '$SCR/server-ca.pem' --resolve 'aegis.test:$PORTE:127.0.0.1' -o /dev/null -w '%{http_code}' 'https://aegis.test:$PORTE/api/v1/jobs')\" = 404 ] && echo 'PASS protected path still 404'"

note "E: N2 forged headers: a probe in the app's place records what Caddy forwards"
step probe_n2 "$PE" 10.174.98.2
step ce start
step eget /readyz

note "F: restart, proxy restart and proxy recreation keep the planned address"
step ce stop; step ce start
step ce proxy-check; step expect_in_log '"live_problems": \[\]'
step docker restart "$PE-proxy-1"
step ce proxy-check
step DE up -d --force-recreate --no-deps proxy
step ce proxy-check
step eget /readyz

note "G: a failed update from the integrated release rolls back with the same plan"
step "=2" ce update ffail; step expect_in_log '"decision": "PREVIOUS_EXACT"'
step ce proxy-check; step expect_in_log '"live_problems": \[\]'
eget /whoami "${SPOOF[@]}" > "$SCR/whoami-edge-rollback.txt" 2>&1
step check_whoami "$SCR/whoami-edge-rollback.txt" 10.174.98.2

note "I (F-092): a target whose app is not attached to the edge network is refused by the update preflight; no journal, the previous release keeps serving"
step "=5" ce update fnoappedge; step expect_in_log "service app is not attached to the edge network"
step bash -c "test ! -e '$HE/state/journal.json' && [ \"\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"release\"])' '$HE/state/current.json')\" = fedge ] && echo 'no journal; fedge still selected'"
step eget /readyz
note "I (F-092): live drift: the app disconnected from the edge network is reported by proxy-check; start restores the membership on the same network ID"
EDGE_ID=$(docker network inspect "${PE}_edge" --format '{{.Id}}')
step docker network disconnect "${PE}_edge" "$PE-app-1"
step "=1" ce proxy-check; step expect_in_log "running app is not attached to edge network ${PE}_edge \(${EDGE_ID:0:12}\)"
step ce start
step ce proxy-check; step expect_in_log '"live_problems": \[\]'
step bash -c "[ \"\$(docker inspect '$PE-app-1' --format '{{(index .NetworkSettings.Networks \"${PE}_edge\").NetworkID}}')\" = '$EDGE_ID' ] && [ \"\$(docker inspect '$PE-proxy-1' --format '{{(index .NetworkSettings.Networks \"${PE}_edge\").NetworkID}}')\" = '$EDGE_ID' ] && echo 'app and proxy on edge network ${EDGE_ID:0:12}'"
step eget /readyz

note "J (F-091): a running container outside the installation on the edge network: proxy-check and update refuse before the journal, nothing is touched"
step docker run -d --name "$PE-intruder" --network "${PE}_edge" --read-only --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 "$APP_TAG" python -c "import time; time.sleep(900)"
step "=5" ce proxy-check; step expect_in_log "container\(s\) outside this installation use it \($PE-intruder\)"
step "=5" ce update ffail; step expect_in_log "Docker network ${PE}_edge \(${EDGE_ID:0:12}\) cannot be attributed"
step bash -c "test ! -e '$HE/state/journal.json' && [ \"\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"release\"])' '$HE/state/current.json')\" = fedge ] && [ \"\$(docker inspect -f '{{.State.Running}}' '$PE-intruder')\" = true ] && echo 'no journal; fedge selected; intruder untouched'"
step docker rm -f "$PE-intruder"
step ce proxy-check

note "K (F-091): the recorded edge network is replaced outside aegisctl by one with the same name, labels and IPAM: start refuses and leaves both the impostor and the installation's containers alone; after the operator removes the impostor, start recreates the network and only this installation's stopped containers"
step ce stop --all
CTRS_K=$(docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$PE" | sort | tr '\n' ' ')
step docker network rm "$EDGE_ID"
step docker network create --internal --label "com.docker.compose.project=$PE" --label com.docker.compose.network=edge --subnet 10.174.98.0/24 --ip-range 10.174.98.128/25 --gateway 10.174.98.1 "${PE}_edge"
IMPOSTOR=$(docker network inspect "${PE}_edge" --format '{{.Id}}')
step "=5" ce start; step expect_in_log "this installation recorded ID ${EDGE_ID:0:12}; the network was replaced outside aegisctl"
step bash -c "[ \"\$(docker network inspect '${PE}_edge' --format '{{.Id}}')\" = '$IMPOSTOR' ] && [ \"\$(docker ps -aq --no-trunc --filter 'label=com.docker.compose.project=$PE' | sort | tr '\n' ' ')\" = '$CTRS_K' ] && echo 'impostor and containers untouched'"
step docker network rm "$IMPOSTOR"
step ce start; step expect_in_log "stopped container\(s\) of this installation referenced a removed ${PE}_edge; removed"
step ce proxy-check; step expect_in_log '"live_problems": \[\]'
step eget /readyz

note "L (F-091): a third installation with the same Compose project name (another home): every existing network is the first installation's (its installation labels name another identity), so install refuses before any change; the first installation's networks and containers are untouched"
HY="$WORK/home-edgey"; PORTY=8449
cy(){ python3 "$WORK/bootstrap/aegisctl" --home "$HY" "$@"; }
step cy init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTY" --project "$PE" --ipv4-edge 10.174.102.0/24
step cy identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HY/certs/cert.pem"; cp "$SCR/server.key" "$HY/certs/key.pem"; chown 10002:10002 "$HY/certs/key.pem"; chmod 0400 "$HY/certs/key.pem"
step cy release-add "$REL/fedge"
SNAP_L=$(docker network ls -q --no-trunc --filter "name=${PE}_" | sort | tr '\n' ' ')$(docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$PE" | sort | tr '\n' ' ')
step "=5" cy install fedge; step expect_in_log "Docker network ${PE}_[a-z]+ \([0-9a-f]{12}\) cannot be attributed to this installation: it carries AEGIS installation labels, but this installation has no creation record of it"
step bash -c "[ \"\$(docker network ls -q --no-trunc --filter 'name=${PE}_' | sort | tr '\n' ' ')\$(docker ps -aq --no-trunc --filter 'label=com.docker.compose.project=$PE' | sort | tr '\n' ' ')\" = '$SNAP_L' ] && test ! -e '$HY/state/current.json' && echo 'first installation untouched; nothing installed'"
step eget /readyz

note "N (DEC-070 option A, COORD-20261224-PO-011 item 3): resolve-forward after cutover on a real update. A preflight refusal leaves the previous release serving and no journal; an update interrupted after the release selection meets a live edge failure (a foreign container on the edge network), keeps its finalizing journal and the closed marker through failed retries, and closes only after the operator repairs the edge, on the same release, database, marker, migrations and data, without another migration or restore"
HZ="$WORK/home-edgez"; PZ="${PROJECT}edgez"; PORTZ=8450
cz(){ python3 "$WORK/bootstrap/aegisctl" --home "$HZ" "$@"; }
czf(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$HZ" "$@"; }
zget(){ local p=$1; shift; curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTZ:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$PORTZ$p"; }
zjson(){ python3 -c 'import json,sys
try:
    d = json.load(open(sys.argv[1]))
except FileNotFoundError:
    print("absent"); sys.exit(0)
for k in sys.argv[2].split("."):
    d = d.get(k) if isinstance(d, dict) else None
print(d)' "$HZ/state/$1.json" "$2"; }
zsql(){ docker exec -i "$PZ-db-1" psql -X -q -v ON_ERROR_STOP=1 -U aegis_bootstrap -d "$1" -Atc "$2"; }
# zstate <db>: release and database selected, every update marker, the applied migrations (and when),
# the items, the databases on the server and the update evidence files: what must not change
zstate(){ echo "release=$(zjson current release) db=$(zjson current db)"
  echo "markers=$(zsql "$1" "select string_agg(update_id || ':' || coalesce(outcome, '<open>'), ',' order by created_at) from aegis_ops.update_marker")"
  echo "migrations=$(zsql "$1" "select count(*) || ' ' || md5(string_agg(app || '.' || name || '@' || applied, ',' order by id)) from aegis.django_migrations")"
  echo "items=$(zsql "$1" "select string_agg(name, ',' order by id) from aegis.fx_core_item")"
  echo "databases=$(zsql postgres "select string_agg(datname, ',' order by datname) from pg_database where not datistemplate")"
  echo "evidence=$(cd "$HZ/evidence" && find . -type f ! -name journal.json | sort | tr '\n' ' ')"; }   # the closed journal is archived there
step cz init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTZ" --project "$PZ" --ipv4-edge 10.174.104.0/24
step cz identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HZ/certs/cert.pem"; cp "$SCR/server.key" "$HZ/certs/key.pem"; chown 10002:10002 "$HZ/certs/key.pem"; chmod 0400 "$HZ/certs/key.pem"
for r in f1 fedge fnoappedge; do step cz release-add "$REL/$r"; done
step cz install f1
Z_DB0=$(zjson current db)
step zsql "$Z_DB0" "insert into aegis.fx_core_item (name) values ('dec070-before-update') returning id"
step zget /readyz
note "N1: preflight refusal (target app not on the edge network): exit 5, no journal, f1 keeps serving"
Z_PRE=$(zstate "$Z_DB0")
step "=5" cz update fnoappedge; step expect_in_log "service app is not attached to the edge network"
step bash -c "[ \"\$1\" = \"\$2\" ] && [ \"\$(python3 -c 'import os,sys;print(os.path.exists(sys.argv[1]))' '$HZ/state/journal.json')\" = False ] && echo 'no journal; release, database, markers, migrations, data and evidence unchanged'" _ "$Z_PRE" "$(zstate "$Z_DB0")"
step zget /readyz
step zget /items
note "N2: the update f1 -> fedge (migrates fx_upgrade) is interrupted right after the release selection (marker closed, fedge and its database selected, services not yet started)"
step "=137" czf kill:finalize-after-select update fedge
step bash -c "[ '$(zjson journal step)' = finalizing ] && [ '$(zjson journal finalize.outcome)' = completed ] && [ '$(zjson current release)' = fedge ] && echo 'journal finalizing (outcome completed), fedge selected'"
Z_DB=$(zjson current db)
Z_SEL=$(zstate "$Z_DB")
step zsql "$Z_DB" "select app, count(*) from aegis.django_migrations where app like 'fx_%' group by 1 order by 1"
step bash -c "echo \"\$1\" | grep -E '^markers=.*:completed$' && echo \"\$1\" | grep -E '^items=.*,dec070-before-update$'" _ "$Z_SEL"
note "N3: a live edge failure after the selection: a container outside the installation joins the edge network"
step docker run -d --name "$PZ-intruder" --network "${PZ}_edge" --read-only --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 "$APP_TAG" python -c "import time; time.sleep(900)"
step "=5" cz resolve; step expect_in_log "Docker network ${PZ}_edge \([0-9a-f]{12}\) cannot be attributed to this installation: 1 container\(s\) outside this installation use it \($PZ-intruder\)"
step cz status
step bash -c "[ '$(zjson journal step)' = finalizing ] && [ \"\$1\" = \"\$2\" ] && echo 'journal still finalizing; release, database, marker, migrations, data and evidence unchanged'" _ "$Z_SEL" "$(zstate "$Z_DB")"
step '!0' zget /readyz
note "N4: retry while the edge is still broken: refused again, nothing changes"
step "=5" cz resolve; step expect_in_log "cannot be attributed to this installation"
step "=5" cz start; step expect_in_log "update [0-9a-f-]+ is open at step 'finalizing'"
step bash -c "[ '$(zjson journal step)' = finalizing ] && [ \"\$1\" = \"\$2\" ] && [ \"\$(docker inspect -f '{{.State.Running}}' '$PZ-intruder')\" = true ] && echo 'journal still finalizing; state unchanged; intruder untouched'" _ "$Z_SEL" "$(zstate "$Z_DB")"
note "N5: the operator removes the foreign container; resolve finishes the same update forward and closes the journal"
step docker rm -f "$PZ-intruder"
step cz resolve; step expect_in_log "finalized: completed; release fedge on database $Z_DB running"
step bash -c "[ '$(zjson journal step)' = absent ] && ls '$HZ'/evidence/*/journal.json && echo 'journal closed and archived with the update evidence'"
step bash -c "[ \"\$1\" = \"\$2\" ] && echo 'same release, database, marker, migrations, data and evidence: no second migration, restore or selection'" _ "$Z_SEL" "$(zstate "$Z_DB")"
step cz proxy-check; step expect_in_log '"live_problems": \[\]'
step zget /readyz
step zget /items
step bash -c "[ \"\$(curl -sS --noproxy '*' --cacert '$SCR/server-ca.pem' --resolve 'aegis.test:$PORTZ:127.0.0.1' -o /dev/null -w '%{http_code}' 'https://aegis.test:$PORTZ/api/v1/jobs')\" = 404 ] && echo 'PASS protected path still 404'"
step cz stop --all

note "O (F-091 / DEC-071, COORD-20261224-PO-013 items 2-3): installation-owned networks on a real engine. An installation made by the DEV-092 aegisctl (807a920: Compose-managed networks, format 1 records) with a bundle of that time (fmanaged = f2) is taken over by this aegisctl: legacy networks are attributed for use only, the update to the current bundle and the rollback to the old bundle run on the same three network IDs. Then: competing creation between the intent and aegisctl's own creation, interrupted creation (confirmed by its intent, or dropped when the name is taken over), copied labels and intent, missing state, duplicate names and a copied state are refused without recording, adopting or removing anything foreign; the service and protected 404 survive"
O_OLD=807a920bcffefb55bded2796ca04f3e824c75f955daf111c0d4e1de554fdc61d
git -C "$REPO" cat-file -e "$O_OLD" 2>/dev/null || git -C "$REPO" fetch -q --no-tags --depth 1 origin "$O_OLD"
git -C "$REPO" show "$O_OLD:deploy/bundle/aegisctl" > "$WORK/bootstrap/aegisctl-dev092"
HO="$WORK/home-edgeo"; PO="${PROJECT}edgeo"; PORTO=8452
co(){ python3 "$WORK/bootstrap/aegisctl" --home "$HO" "$@"; }
cof(){ local f=$1; shift; AEGIS_TEST_FAULT="$f" python3 "$WORK/bootstrap/aegisctl" --home "$HO" "$@"; }
cold(){ python3 "$WORK/bootstrap/aegisctl-dev092" --home "$HO" "$@"; }
oget(){ local p=$1; shift; curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTO:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$PORTO$p"; }
o404(){ local got; got=$(curl -sS --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTO:127.0.0.1" -o /dev/null -w '%{http_code}' "https://aegis.test:$PORTO/api/v1/jobs"); echo "protected path: HTTP $got"; [ "$got" = 404 ]; }
oids(){ docker network inspect "${PO}_backend" "${PO}_edge" "${PO}_ingress" --format '{{.Id}}' | tr '\n' ' '; }
ojson(){ python3 -c 'import json,sys
d = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."):
    d = d.get(k) if isinstance(d, dict) else None
print(d)' "$HO/state/networks.json" "$1"; }
step cold init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTO" --project "$PO" --ipv4-edge 10.174.106.0/24
cp "$SCR/server.pem" "$HO/certs/cert.pem"; cp "$SCR/server.key" "$HO/certs/key.pem"; chown 10002:10002 "$HO/certs/key.pem"; chmod 0400 "$HO/certs/key.pem"
step cold release-add "$REL/fmanaged"
step cold install f2
note "O1: the earlier installation: Compose's labels on all three networks, a format 1 record, no installation identity"
step bash -c "python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(sorted(d));sys.exit(0 if \"format\" not in d and len(d) == 3 else 1)' '$HO/state/networks.json' && test ! -e '$HO/state/installation.json' && docker network inspect '${PO}_edge' --format '{{json .Labels}}' | grep -q '\"com.docker.compose.network\":\"edge\"' && echo 'format 1, Compose-managed'"
# DEC-085 (F-107): the earlier installation gets its identity here, after the O1 check, before the update that needs the ring
step co identity init
O_IDS=$(oids)
step co release-add "$REL/fedge"; step co release-add "$REL/ffail"
step co proxy-check; step expect_in_log '"live_problems": \[\]'
step bash -c "python3 -c 'import json,sys;sys.exit(0 if \"format\" not in json.load(open(sys.argv[1])) else 1)' '$HO/state/networks.json' && echo 'read-only check left the format 1 record as it was'"
note "O1: old bundle execution: a failed update (ffail) rolls back to f2, whose bundle (fmanaged) declares Compose-managed networks and now runs under the projection: legacy networks attributed and used, same network IDs, nothing created by Compose"
step "=2" co update ffail; step expect_in_log '"decision": "PREVIOUS_EXACT"'
step expect_in_log "network ${PO}_edge \([0-9a-f]{12}\) from an earlier aegisctl attributed by [1-9][0-9]* container\(s\) of this installation"
step net_records "$HO" legacy-attributed legacy-attributed legacy-attributed
step bash -c "[ \"\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"release\"])' '$HO/state/current.json')\" = f2 ] && [ \"\$(docker network inspect '${PO}_backend' '${PO}_edge' '${PO}_ingress' --format '{{.Id}}' | tr '\n' ' ')\" = '$O_IDS' ] && echo 'f2 selected again; same three network IDs'"
step bash -c "[ \"\$(docker inspect '$PO-app-1' --format '{{(index .NetworkSettings.Networks \"${PO}_backend\").NetworkID}} {{(index .NetworkSettings.Networks \"${PO}_edge\").NetworkID}}')\" = \"\$(docker network inspect '${PO}_backend' '${PO}_edge' --format '{{.Id}}' | tr '\\n' ' ' | sed 's/ \$//')\" ] && echo 'app attached to the recorded backend and edge networks'"
step oget /readyz; step o404
note "O1: update to the current bundle (external networks) on the legacy networks: none created or removed"
step co update fedge
step net_records "$HO" legacy-attributed legacy-attributed legacy-attributed
step bash -c "[ \"\$(docker network inspect '${PO}_backend' '${PO}_edge' '${PO}_ingress' --format '{{.Id}}' | tr '\n' ' ')\" = '$O_IDS' ] && echo 'same three network IDs'"
step co proxy-check; step expect_in_log '"live_problems": \[\]'
step oget /readyz; step o404
note "O2: the operator removes the legacy edge network (stopped installation); a competitor creates a labelled ${PO}_edge after aegisctl stored its intent and before its own creation: the creation fails, nothing is recorded, the intent is dropped, the competitor is untouched"
step co stop --all
O_EDGE=$(docker network inspect "${PO}_edge" --format '{{.Id}}')
step docker network rm "$O_EDGE"
o_race(){ AEGIS_TEST_FAULT=stop:network-create-before python3 "$WORK/bootstrap/aegisctl" --home "$HO" start > "$SCR/o-race.log" 2>&1 &
  local pid=$! i rc
  for i in $(seq 300); do grep -q 'TEST FAULT: stop at network-create-before' "$SCR/o-race.log" && break; sleep 0.2; done
  docker network create --internal --label "com.docker.compose.project=$PO" --label com.docker.compose.network=edge "${PO}_edge" > "$SCR/o-competitor"
  kill -CONT "$pid"; wait "$pid"; rc=$?; cat "$SCR/o-race.log"; return $rc; }
step "=5" o_race
step expect_in_log "creating Docker network ${PO}_edge failed: .*already exists.*of that name is not this installation's"
step bash -c "[ \"\$(docker network inspect '${PO}_edge' --format '{{.Id}}')\" = \"\$(cat '$SCR/o-competitor')\" ] && [ '$(ojson pending)' = '{}' ] && [ \"\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"networks\"].get(\"edge\"))' '$HO/state/networks.json')\" = None ] && echo 'competitor untouched and not recorded; no pending intent'"
step "=5" co start; step expect_in_log "Docker network ${PO}_edge \([0-9a-f]{12}\) cannot be attributed to this installation: this installation has no record of it and none of its containers uses it"
step docker network rm "$(cat "$SCR/o-competitor")"
note "O3: interrupted creation: aegisctl is killed after Docker created the network and before the record; the next start confirms it by its intent (one network, origin recovered)"
step "=137" cof kill:network-create-after start
step bash -c "[ \"\$(docker network ls -q --filter name='^${PO}_edge\$' | wc -l)\" = 1 ] && python3 -c 'import json,sys;p=json.load(open(sys.argv[1]))[\"pending\"];print(sorted(p));sys.exit(0 if list(p) == [\"edge\"] else 1)' '$HO/state/networks.json' && echo 'network created, intent pending, no record'"
step co start; step expect_in_log "interrupted creation of network ${PO}_edge \([0-9a-f]{12}\) confirmed and recorded"
step net_records "$HO" legacy-attributed recovered legacy-attributed
step co proxy-check; step expect_in_log '"live_problems": \[\]'
step oget /readyz
note "O4: interrupted creation, then another owner takes the name (the half-created network removed, a labelled one created): the intent is dropped, the foreign network is refused and left alone"
step co stop --all
step docker network rm "$(ojson networks.edge.id)"
step "=137" cof kill:network-create-after start
step docker network rm "${PO}_edge"
step docker network create --internal --label "com.docker.compose.project=$PO" --label com.docker.compose.network=edge "${PO}_edge"
O_FOREIGN=$(docker network inspect "${PO}_edge" --format '{{.Id}}')
step "=5" co start; step expect_in_log "the interrupted creation of ${PO}_edge left no network; its intent was dropped"
step expect_in_log "cannot be attributed to this installation: this installation has no record of it and none of its containers uses it"
step bash -c "[ \"\$(docker network inspect '${PO}_edge' --format '{{.Id}}')\" = '$O_FOREIGN' ] && [ '$(ojson pending)' = '{}' ] && echo 'foreign network untouched; no pending intent'"
step docker network rm "$O_FOREIGN"
step co start; step expect_in_log "network ${PO}_edge \([0-9a-f]{12}\) created by aegisctl and recorded for this installation"
step net_records "$HO" legacy-attributed created legacy-attributed
note "O5: copied labels: the recorded edge network is replaced by one with the same name, plan, installation, role and intent labels (all public): refused, the copy untouched"
step co stop --all
O_REC=$(ojson networks.edge.id); O_INTENT=$(ojson networks.edge.intent); O_IDENT=$(ojson installation)
step docker network rm "$O_REC"
step docker network create --internal --subnet 10.174.106.0/24 --ip-range 10.174.106.128/25 --gateway 10.174.106.1 --label "org.aegis.installation=$O_IDENT" --label org.aegis.network=edge --label "org.aegis.intent=$O_INTENT" "${PO}_edge"
O_COPY=$(docker network inspect "${PO}_edge" --format '{{.Id}}')
step "=5" co start; step expect_in_log "this installation recorded ID ${O_REC:0:12}; the network was replaced outside aegisctl"
step "=5" co proxy-check
step bash -c "[ \"\$(docker network inspect '${PO}_edge' --format '{{.Id}}')\" = '$O_COPY' ] && echo 'copy untouched'"
note "O6: missing state: with the network record gone, the copy carrying this installation's labels is still refused, never adopted"
step cp "$HO/state/networks.json" "$SCR/o-networks.json"
step rm "$HO/state/networks.json"
step "=5" co start; step expect_in_log "Docker network ${PO}_edge \(${O_COPY:0:12}\) cannot be attributed to this installation: it carries AEGIS installation labels, but this installation has no creation record of it"
step cp "$SCR/o-networks.json" "$HO/state/networks.json"
step docker network rm "$O_COPY"
step co start
step net_records "$HO" legacy-attributed created legacy-attributed
note "O7: duplicate names: this engine refuses a second network of the name; the records are unchanged"
step "=1" docker network create --internal "${PO}_edge"
step net_records "$HO" legacy-attributed created legacy-attributed
note "O8: a copy of the installation's home (state included) is refused before it uses or creates any network"
step cp -a "$HO" "$HO-copy"
step "=5" python3 "$WORK/bootstrap/aegisctl" --home "$HO-copy" proxy-check; step expect_in_log "the state was copied, moved or restored elsewhere"
step rm -rf "$HO-copy"
step co proxy-check; step expect_in_log '"live_problems": \[\]'
step oget /readyz; step oget /items; step o404
step co stop --all
step DC "$HO" "$PO" "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["release"])' "$HO/state/current.json")" "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["db"])' "$HO/state/current.json")" --profile jobs down -v --remove-orphans
step bash -c "docker network ls --filter name='${PO}_' --format '{{.Name}}' | sort | tr '\n' ' '; [ \"\$(docker network ls -q --filter name='${PO}_' | wc -l)\" = 3 ] && echo '(Compose down leaves the installation-owned networks)'"
step net_rm "$HO"
step bash -c "[ \"\$(docker network ls -q --filter name='${PO}_' | wc -l)\" = 0 ] && echo 'recorded networks removed by ID'"

note "P (F-091 / DEC-071): an installation made by the DEV-092 aegisctl with the pre-integration bundle (f2pre: Compose-managed, Docker's edge layout). Its edge network differs from the plan of fedge and its origin is only legacy evidence, so the update is refused before any change and nothing is removed; after the documented reconciliation (stop, verify, docker network rm) aegisctl creates and later replaces its own edge network"
HP="$WORK/home-edgep"; PP="${PROJECT}edgep"; PORTP=8453
cp_(){ python3 "$WORK/bootstrap/aegisctl" --home "$HP" "$@"; }
cpold(){ python3 "$WORK/bootstrap/aegisctl-dev092" --home "$HP" "$@"; }
pget(){ local p=$1; shift; curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTP:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$PORTP$p"; }
# DEC-085 (F-107): no configuration yet, so the new identity init is refused and creates no identity
step "=5" cp_ identity init
step bash -c "test ! -e '$HP/state/installation.json'"
step cpold init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTP" --project "$PP" --ipv4-edge 10.174.107.0/24
cp "$SCR/server.pem" "$HP/certs/cert.pem"; cp "$SCR/server.key" "$HP/certs/key.pem"; chown 10002:10002 "$HP/certs/key.pem"; chmod 0400 "$HP/certs/key.pem"
step cpold release-add "$REL/f2pre"
step cpold install f2
step cp_ identity init  # DEC-085 (F-107): the installation of an earlier aegisctl gets its identity once
step bash -c "test -f '$HP/state/installation.json'"
# DEC-085 (F-108): an identity-less home with a custody record is refused, nothing changed
FH="$WORK/home-f108"; ff(){ python3 "$WORK/bootstrap/aegisctl" --home "$FH" "$@"; }
step ff init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port 8457 --project "${PROJECT}f108" --ipv4-edge 10.174.109.0/24
step ff identity init
step bash -c "sha256sum '$FH/state/identity-custody.json' > '$WORK/f108.sha'"
step bash -c "rm -f -- '${FH:?}/state/installation.json' && rm -rf -- '${FH:?}/identity/store/keyring'"
step "=5" ff identity init
expect_in_log "identity-custody.json exists without an installation identity \\(ambiguous\\)"
step bash -c "sha256sum -c '$WORK/f108.sha' && test ! -e '$FH/state/installation.json'"
# DEC-085 (F-107): an earlier installation whose identity directory is not private is refused, and no identity is created
FL="$WORK/home-f107"; fl(){ python3 "$WORK/bootstrap/aegisctl" --home "$FL" "$@"; }
step python3 "$WORK/bootstrap/aegisctl-dev092" --home "$FL" init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port 8458 --project "${PROJECT}f107" --ipv4-edge 10.174.110.0/24
step bash -c "mkdir -p '$FL/identity' && chmod 0777 '$FL/identity'"
step "=5" fl identity init
expect_in_log "identity custody directory refused: identity is not 0:0 0700; nothing changed"
step bash -c "test ! -e '$FL/state/installation.json'"
P_EDGE=$(docker network inspect "${PP}_edge" --format '{{.Id}}')
step cp_ release-add "$REL/fedge"
step "=5" cp_ update fedge; step expect_in_log "differs from the plan: subnets, gateways or ranges differ from the plan; it was not created by this aegisctl \(legacy-attributed\) and is not removed automatically \(DEC-071\)"
step bash -c "test ! -e '$HP/state/journal.json' && [ \"\$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[\"release\"])' '$HP/state/current.json')\" = f2 ] && [ \"\$(docker network inspect '${PP}_edge' --format '{{.Id}}')\" = '$P_EDGE' ] && echo 'no journal; f2 selected; legacy edge network untouched'"
step pget /readyz
note "P: operator reconciliation: stop, remove the verified network, start; aegisctl creates its own edge network for f2 (Docker's layout), then replaces it with the plan on the update"
step cp_ stop --all
step docker network rm "$P_EDGE"
step cp_ start; step expect_in_log "stopped container\(s\) of this installation referenced a removed ${PP}_edge; removed"
step net_records "$HP" legacy-attributed created legacy-attributed
step cp_ update fedge; step expect_in_log "edge network ${PP}_edge \([0-9a-f]{12}\) removed with [0-9]+ verified container\(s\) of this installation"
step net_records "$HP" legacy-attributed created legacy-attributed
step cp_ proxy-check; step expect_in_log '"live_problems": \[\]'
step pget /readyz
step bash -c "[ \"\$(curl -sS --noproxy '*' --cacert '$SCR/server-ca.pem' --resolve 'aegis.test:$PORTP:127.0.0.1' -o /dev/null -w '%{http_code}' 'https://aegis.test:$PORTP/api/v1/jobs')\" = 404 ] && echo 'PASS protected path still 404'"
step cp_ stop --all
step DC "$HP" "$PP" fedge "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["db"])' "$HP/state/current.json")" --profile jobs down -v --remove-orphans
step net_rm "$HP"
unset -f co cof cold oget o404 oids ojson o_race cp_ cpold pget

note "Q (F-091 / DEC-072, COORD-20261225-PO-002): an edge replacement by aegisctl (its own edge network, Docker's layout under f2pre, replaced at the update to fedge) with a container of another owner joining at a paused moment: right after the ownership check (the PO-001 timing), between stop and container removal, and just before the network removal. Each is refused without stopping, removing or disconnecting the newcomer (same ID, state, start time, network and container-local data); the update stays at finalizing (DEC-070) and resolve completes after the owner removed the container"
HQ="$WORK/home-edgeq"; PQ="${PROJECT}edgeq"; PORTQ=8454
cq(){ python3 "$WORK/bootstrap/aegisctl" --home "$HQ" "$@"; }
qget(){ local p=$1; shift; curl -sS --fail-with-body --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTQ:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$PORTQ$p"; }
qjson(){ python3 -c 'import json,sys;d=json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."): d=d.get(k) if isinstance(d,dict) else None
print(d)' "$HQ/state/$1" "$2"; }
# q_paused <fault point> <action> <aegisctl args...>: aegisctl paused at the point; <action> runs; resumed
q_paused(){ local point=$1 action=$2 pid i rc; shift 2
  : > "$SCR/docker-calls.log"
  AEGIS_TEST_FAULT="stop:$point" PATH="$SCR/shim:$PATH" python3 "$WORK/bootstrap/aegisctl" --home "$HQ" "$@" > "$SCR/q-paused.log" 2>&1 & pid=$!
  for i in $(seq 900); do grep -q "TEST FAULT: stop at $point" "$SCR/q-paused.log" && break; sleep 0.2; done
  if ! grep -q "TEST FAULT: stop at $point" "$SCR/q-paused.log"; then kill -9 "$pid"; cat "$SCR/q-paused.log"; return 99; fi
  echo "aegisctl paused at $point (state $(ps -o stat= -p "$pid"))"
  "$action"; kill -CONT "$pid"; wait "$pid"; rc=$?; cat "$SCR/q-paused.log"; return "$rc"; }
q_join_running(){ docker run -d --name "$PQ-intruder" --network "${PQ}_edge" --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 "$APP_TAG" python -c "import pathlib,time; pathlib.Path('/tmp/owner-data').write_text('kept'); time.sleep(900)" && sleep 2; q_snap > "$SCR/q-before"; echo "joined: $(cat "$SCR/q-before")"; }
q_join_stopped(){ docker create --name "$PQ-intruder" --network "${PQ}_edge" --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 "$APP_TAG" true > /dev/null && printf kept > "$SCR/owner-data" && docker cp "$SCR/owner-data" "$PQ-intruder:/tmp/owner-data" && q_snap > "$SCR/q-before"; echo "joined (created, not running): $(cat "$SCR/q-before")"; }
# q_snap: the newcomer's ID, status, start time, edge network ID and container-local data
q_snap(){ printf '%s data=%s\n' "$(docker inspect "$PQ-intruder" --format "{{.Id}} {{.State.Status}} {{.State.StartedAt}} {{(index .NetworkSettings.Networks \"${PQ}_edge\").NetworkID}}")" \
  "$(if [ "$(docker inspect -f '{{.State.Running}}' "$PQ-intruder")" = true ]; then docker exec "$PQ-intruder" cat /tmp/owner-data; else docker cp "$PQ-intruder:/tmp/owner-data" - | tar -xO; fi)"; }
q_untouched(){ local now; now=$(q_snap); echo "now:    $now"; echo "before: $(cat "$SCR/q-before")"; [ "$now" = "$(cat "$SCR/q-before")" ] && case "$now" in *" data=kept") ;; *) false ;; esac && echo 'newcomer untouched: same ID, status, start time, network and data'; }
# q_no_command: aegisctl's state-changing docker calls (recorded by the shim) never named the newcomer
q_no_command(){ local id; id=$(cut -d' ' -f1 "$SCR/q-before")
  echo "state-changing docker calls:"; grep -E '^(stop|rm|kill|restart|network (rm|disconnect|connect)) ' "$SCR/docker-calls.log" | sed 's/^/  docker /'
  ! grep -E '^(stop|rm|kill|restart|network (rm|disconnect|connect)) ' "$SCR/docker-calls.log" | grep -qE "${id:0:12}|$PQ-intruder" && echo 'no call named the newcomer'; }
step cq init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTQ" --project "$PQ" --ipv4-edge 10.174.108.0/24
step cq identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HQ/certs/cert.pem"; cp "$SCR/server.key" "$HQ/certs/key.pem"; chown 10002:10002 "$HQ/certs/key.pem"; chmod 0400 "$HQ/certs/key.pem"
step cq release-add "$REL/f2pre"
step cq install f2
step net_records "$HQ" created created created
Q_EDGE=$(docker network inspect "${PQ}_edge" --format '{{.Id}}')
step cq release-add "$REL/fedge"
note "Q1: running newcomer right after the ownership check (PO-001 timing): refused before any stop; the update stays at finalizing"
step "=5" q_paused edge-replace-checked q_join_running update fedge
step expect_in_log "edge network ${PQ}_edge \(${Q_EDGE:0:12}\) changed before stopping: container\(s\) [0-9a-f]{12} joined it. nothing was stopped or removed"
step q_untouched; step q_no_command
step bash -c "[ '$(qjson journal.json step)' = finalizing ] && [ '$(qjson networks.json networks.edge.id)' = '$Q_EDGE' ] && echo 'journal finalizing; edge record kept'"
note "Q2: retry while the newcomer is there: refused by the ownership check, nothing changed"
step "=5" cq resolve; step expect_in_log "container\(s\) outside this installation use it \($PQ-intruder\)"
step q_untouched
step docker rm -f "$PQ-intruder"
note "Q3: a created (not running) newcomer between stop and container removal: refused; this installation's verified containers stopped, none removed"
step "=5" q_paused edge-replace-stopped q_join_stopped resolve
step expect_in_log "changed before removing containers: container\(s\) [0-9a-f]{12} joined it. this installation's verified containers were stopped, none removed"
step q_untouched; step q_no_command
step docker rm "$PQ-intruder"
note "Q4: running newcomer just before the network removal: Docker refuses the removal; reported, record kept, newcomer untouched"
step "=5" q_paused edge-replace-before-network-rm q_join_running resolve
step expect_in_log "Docker refused to remove edge network ${PQ}_edge \(${Q_EDGE:0:12}\)"
step q_untouched; step q_no_command
step bash -c "[ \"\$(docker network inspect '${PQ}_edge' --format '{{.Id}}')\" = '$Q_EDGE' ] && [ '$(qjson networks.json networks.edge.id)' = '$Q_EDGE' ] && [ '$(qjson journal.json step)' = finalizing ] && echo 'network and record kept; journal finalizing'"
step docker rm -f "$PQ-intruder"
note "Q5: after the owner removed the newcomer, resolve completes the replacement and the update"
step cq resolve; step expect_in_log "edge network ${PQ}_edge \(${Q_EDGE:0:12}\) removed with [0-9]+ verified container\(s\) of this installation"
step bash -c "test ! -e '$HQ/state/journal.json' && [ \"\$(docker network inspect '${PQ}_edge' --format '{{.Id}}')\" != '$Q_EDGE' ] && echo 'journal closed; new edge network'"
step net_records "$HQ" created created created
step cq proxy-check; step expect_in_log '"live_problems": \[\]'
step qget /readyz
step bash -c "[ \"\$(curl -sS --noproxy '*' --cacert '$SCR/server-ca.pem' --resolve 'aegis.test:$PORTQ:127.0.0.1' -o /dev/null -w '%{http_code}' 'https://aegis.test:$PORTQ/api/v1/jobs')\" = 404 ] && echo 'PASS protected path still 404'"
step cq stop --all
step DC "$HQ" "$PQ" fedge "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["db"])' "$HQ/state/current.json")" --profile jobs down -v --remove-orphans
step net_rm "$HQ"
unset -f cq qget qjson q_paused q_join_running q_join_stopped q_snap q_untouched q_no_command

note "H: collisions and invalid edge settings are refused before anything starts (second installation)"
step cx init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTX" --project "$PX" --ipv4-edge 10.174.98.0/24
step cx identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HX/certs/cert.pem"; cp "$SCR/server.key" "$HX/certs/key.pem"; chown 10002:10002 "$HX/certs/key.pem"; chmod 0400 "$HX/certs/key.pem"
step cx release-add "$REL/fedge"
step "=5" cx install fedge; step expect_in_log "AEGIS_IPV4_EDGE|edge IPv4 subnet collides with a network in use"
step docker network create --internal --subnet 10.174.99.0/24 "$PX-decoy"
step home_set "$HX" AEGIS_IPV4_EDGE 10.174.99.128/25
step "=5" cx install fedge; step expect_in_log "edge IPv4 subnet collides with a network in use"
ROUTE4=$(python3 -c "
import ipaddress
for line in open('/proc/net/route').read().splitlines()[1:]:
    f = line.split()
    if f[0].startswith(('docker', 'br-', 'veth', 'lo')): continue
    net = ipaddress.ip_network(f'{ipaddress.IPv4Address(bytes.fromhex(f[1])[::-1])}/{bin(int.from_bytes(bytes.fromhex(f[7])[::-1], \"big\")).count(\"1\")}', strict=False)
    if 8 <= net.prefixlen <= 24 and any(net.subnet_of(r) for r in map(ipaddress.ip_network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))):
        print(list(net.subnets(new_prefix=24))[0] if net.prefixlen < 24 else net); break
")
if [ -n "$ROUTE4" ]; then
  step home_set "$HX" AEGIS_IPV4_EDGE "$ROUTE4"
  step "=5" cx install fedge; step expect_in_log "edge IPv4 subnet collides with a network in use"
else note "no private host route on this runner: host-route collision not exercised"; fi
for bad in "192.0.2.0/24|is not inside" "10.174.99.0/30|must be /16 to /29" "10.174.99.1/24|is not a network" "fd00:ae91:77::/64|must be an IPv4 subnet"; do
  step home_set "$HX" AEGIS_IPV4_EDGE "${bad%%|*}"; step "=5" cx install fedge; step expect_in_log "${bad#*|}"
done
step home_set "$HX" AEGIS_IPV4_EDGE 10.174.100.0/24
step home_set "$HX" AEGIS_RELAY_TRUSTED_CIDRS 10.1.0.0/24
step "=5" cx install fedge; step expect_in_log "AEGIS_RELAY_TRUSTED_CIDRS is only allowed with AEGIS_PROXY_MODE=relay"
step home_set "$HX" AEGIS_RELAY_TRUSTED_CIDRS -
step bash -c "n=\$(docker ps -aq --filter label=com.docker.compose.project=$PX | wc -l); echo \"containers of $PX: \$n\"; [ \"\$n\" = 0 ]"
step bash -c "test ! -e '$HX/state/current.json' && echo 'nothing installed'"
step docker network rm "$PX-decoy"
note "M (F-091, the PO's reproduction on a real engine): an unlabelled network of another owner under the edge network's name, on the planned subnet, with a stopped neighbour: install refuses before any change and nothing is removed; with Compose labels but no record and no container of this installation, and with wrong labels, likewise"
step home_set "$HX" AEGIS_IPV4_EDGE 10.174.103.0/24
step docker network create --internal --subnet 10.174.103.0/24 --gateway 10.174.103.1 "${PX}_edge"
FOREIGN=$(docker network inspect "${PX}_edge" --format '{{.Id}}')
step docker create --name "$PX-neighbour" --network "${PX}_edge" "$APP_TAG" true
step "=5" cx install fedge; step expect_in_log "Docker network ${PX}_edge \(${FOREIGN:0:12}\) cannot be attributed to this installation: its Compose labels do not name this project and network"
step bash -c "[ \"\$(docker network inspect '${PX}_edge' --format '{{.Id}}')\" = '$FOREIGN' ] && docker inspect '$PX-neighbour' >/dev/null && test ! -e '$HX/state/current.json' && echo 'foreign network and neighbour untouched; nothing installed'"
step docker rm "$PX-neighbour"
step docker network rm "$FOREIGN"
step docker network create --internal --label "com.docker.compose.project=$PX" --label com.docker.compose.network=edge --subnet 10.174.103.0/24 --gateway 10.174.103.1 "${PX}_edge"
step "=5" cx install fedge; step expect_in_log "this installation has no record of it and none of its containers uses it"
step docker network rm "${PX}_edge"
step docker network create --internal --label "com.docker.compose.project=$PX" --label com.docker.compose.network=backend --subnet 10.174.103.0/24 "${PX}_edge"
step "=5" cx install fedge; step expect_in_log "its Compose labels do not name this project and network"
step docker network rm "${PX}_edge"
step bash -c "n=\$(docker ps -aq --filter label=com.docker.compose.project=$PX | wc -l); echo \"containers of $PX: \$n\"; [ \"\$n\" = 0 ] && test ! -e '$HX/state/journal.json'"
step ce proxy-check
step DE down -v --remove-orphans
step net_rm "$HE"

section 88-identity-integration
# The identity group does not run section 38, so it verifies the staged browser here (F-035).
if [ "$GROUP" = identity ]; then browser_prepare; fi
# WP-004 isolated identity integration (COORD-20261225-PO-004): the test-only release fidentity in two
# disposable installations (integrated, relay); see deploy/tests/identity-integration.sh.
# shellcheck source=deploy/tests/identity-integration.sh
. "$HERE/identity-integration.sh"

fi  # in_group identity (87-88)

if [ "${AEGIS_TEST_SCAN:-1}" = 1 ] && in_group scan; then  # F-100: section 90 (group scan)
section 90-sbom-and-scan
note "Per-image, per-architecture SBOM and scan of every deployed image (F-017): app, PostgreSQL, Caddy, BusyBox"
PLATFORM=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
BASE_REF=$(sed -n 's/^ARG BASE=//p' "$REPO/deploy/image/Dockerfile")
APP_ID=$(docker image inspect "$APP_TAG" --format '{{.Id}}')
# PO-014: the app artifact names the exact image, so image-scoped dispositions die with a rebuild
APP_ARTIFACT="aegis-app/base=$BASE_REF;libpq5=$(cat "$REPO/deploy/image/libpq5.version");image=$APP_ID"
DISP="$REPO/deploy/security/vulnerability-dispositions.json"
scan_image(){ # scan_image <label> <image> <artifact> [<base SBOM>]: SBOM, raw scan, scoped gate (GATE_WANT)
  local label=$1 image=$2 artifact=$3 base=${4:-}
  note "$label: $artifact on $PLATFORM"
  step docker image inspect "$image" --format "id={{.Id}} platform={{.Os}}/{{.Architecture}} repodigests={{json .RepoDigests}}"
  step docker save -o "$SCR/$label.tar" "$image"
  step docker run --rm --network none -v "$SCR:/work" "$SYFT_IMAGE" \
       "docker-archive:/work/$label.tar" -o "cyclonedx-json=/work/$label.cdx.json" -o "syft-table=/work/$label.syft.txt"
  step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/$label.cdx.json" -o json --file "/work/$label.grype.json"
  cp "$SCR/$label.cdx.json" "$SCR/$label.syft.txt" "$SCR/$label.grype.json" "$LOGS/" 2>/dev/null
  step sha256sum "$LOGS/$label.cdx.json" "$LOGS/$label.grype.json"
  step python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(len(d['matches']),'matches in the raw report');db=d.get('descriptor',{}).get('db',{});print('scanner', d.get('descriptor',{}).get('version'), 'database built', db.get('built') or db.get('status',{}).get('built'), 'schema', db.get('schemaVersion') or db.get('status',{}).get('schemaVersion'))" "$SCR/$label.grype.json"
  step "${GATE_WANT:-=0}" python3 "$REPO/deploy/security/check-scan.py" "$SCR/$label.grype.json" "$DISP" "$artifact" "$PLATFORM" "$VARIANT" ${base:+"$base"}
}
note "Pinned base image of the app (its SBOM decides which app components are inherited)"
step docker pull -q "$BASE_REF"
step docker image inspect "$BASE_REF" --format "id={{.Id}} platform={{.Os}}/{{.Architecture}}"
step docker save -o "$SCR/base-image.tar" "$BASE_REF"
step docker run --rm --network none -v "$SCR:/work" "$SYFT_IMAGE" "docker-archive:/work/base-image.tar" -o "cyclonedx-json=/work/base-image.cdx.json"
cp "$SCR/base-image.cdx.json" "$LOGS/" 2>/dev/null
scan_image app-image "$APP_TAG" "$APP_ARTIFACT" "$SCR/base-image.cdx.json"
note "SQLite applicability (CVE-2026-119586 is in the sqlite3 shell's .recover): the shipping app image has the library, no sqlite3 shell"
step docker image inspect "$APP_TAG" --format "app image id={{.Id}} platform={{.Os}}/{{.Architecture}}"
step docker run --rm --network none --read-only --cap-drop ALL --entrypoint python "$APP_TAG" -I -c '
import os, shutil, stat, subprocess
pkgs = subprocess.run(["dpkg-query", "-W", "-f", "${Package} ${Version}\n"], capture_output=True, text=True, check=True).stdout
print("installed SQLite packages:", [p for p in pkgs.splitlines() if "sqlite" in p.lower()])
assert not any(p.split()[0] in ("sqlite3", "sqlite3-tools") for p in pkgs.splitlines()), "sqlite3 shell package installed"
assert shutil.which("sqlite3") is None, "sqlite3 on PATH"
found = []
for top in ("/usr", "/bin", "/sbin", "/opt", "/app", "/usr/local"):
    for root, dirs, files in os.walk(top):
        for f in files:
            p = os.path.join(root, f)
            st = os.lstat(p)
            if f.startswith("sqlite3") and stat.S_ISREG(st.st_mode) and st.st_mode & 0o111 and not f.endswith((".so", ".py")) and ".so." not in f:
                found.append(p)
print("executable sqlite3* files:", found)
assert not found
print("PASS: libsqlite3 only (used by the Python sqlite3 module); no sqlite3 shell in the image")'
step bash -c "grep -i sqlite '$LOGS/app-image.syft.txt'"
note "F-076 (COORD-20261223-PO-002, DEC-062): OpenSSL copies of the EXACT app image, the dependants of the Debian copy and"
note "the certificate-validation paths (ELF inventory, raw-binding importers, product TLS clients, ordinary loopback"
note "validation through Python's ssl module). Evidence only: no adversarial input, no network"
step docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp --user 10001:10001 \
  -v "$REPO/deploy/security/openssl-inventory.py:/f076/openssl-inventory.py:ro" --entrypoint /opt/venv/bin/python \
  "$APP_TAG" -I -B /f076/openssl-inventory.py image
note "Syft's own JavaScript catalogue of /app/frontend (the bundle has no package manifest; the fragment below covers it)"
step '~' bash -c "grep -iE ' (npm|javascript|node)| (react|react-dom|react-i18next|i18next|scheduler) ' '$LOGS/app-image.syft.txt' || echo 'no JavaScript component catalogued'"
note "PO-014 (C-15i): the K1 record shipped in the image (/app/k1.cdx.json: cryptography wheel and the OpenSSL statically"
note "linked into it) is re-derived inside the image, merged into the app SBOM with a dependency cryptography -> OpenSSL,"
note "scanned with the same scanner and database, and proven consumed by a positive control"
K1X="$SCR/image-k1"; mkdir -p "$K1X"
fvalidate(){ uv run --project "$REPO/backend" --frozen --quiet python -I "$REPO/deploy/release/frontend-sbom.py" validate "$@"; }
K1INV=(python3 -I -B "$REPO/deploy/release/k1-inventory.py")
k1_in_image(){ docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --user 10001:10001 \
  -v "$REPO/deploy/release/k1-inventory.py:/k1/k1-inventory.py:ro" -v "$1:/k1/record.json:ro" --entrypoint /opt/venv/bin/python \
  "$APP_TAG" -I -B /k1/k1-inventory.py observe /k1/record.json; }
step bash -c "docker run --rm --network none --entrypoint tar '$APP_TAG' -C /app -cf - k1.cdx.json | tar -xf - -C '$K1X' && sha256sum '$K1X/k1.cdx.json' && cat '$K1X/k1.cdx.json'"
cp "$K1X/k1.cdx.json" "$LOGS/app-k1-record.cdx.json" 2>/dev/null
step docker image inspect "$APP_TAG" --format "K1 evidence for image id={{.Id}} platform={{.Os}}/{{.Architecture}}"
step k1_in_image "$K1X/k1.cdx.json"
note "F-069: the record against trusted build evidence: the staged wheel file (SHA-256, native module = the loaded one),"
note "backend/uv.lock (file name and hash) and the DR-19 approved hashes"
step "${K1INV[@]}" validate "$K1X/k1.cdx.json"
step "${K1INV[@]}" wheel "$K1X/k1.cdx.json" "$SCR/context/wheels"
step fvalidate "$K1X/k1.cdx.json"
note "Negative controls: a record whose OpenSSL version, wheel digest or native module digest differs from the image fails"
python3 - "$K1X/k1.cdx.json" "$SCR/k1rec" <<'PY'
import copy, json, sys
src, out = sys.argv[1:]
doc = json.load(open(src))
def edit(fn):
    d = copy.deepcopy(doc); fn(d); return d
def setprop(d, comp, key, value):
    c = [c for c in d["components"] if c["name"] == comp][0]
    for p in c["properties"]:
        if p["name"] == "aegis:k1:" + key: p["value"] = value
def ossl(d):
    c = [c for c in d["components"] if c["name"] == "openssl"][0]; c["version"] = "4.0.0"
cases = {"openssl": edit(ossl), "native": edit(lambda d: setprop(d, "cryptography", "native-module-sha256", "0" * 64)),
         "machine": edit(lambda d: setprop(d, "cryptography", "machine", "other"))}
for name, d in cases.items():
    json.dump(d, open(f"{out}-{name}.cdx.json", "w"))
PY
for v in openssl native machine; do step "=1" k1_in_image "$SCR/k1rec-$v.cdx.json"; done
step "${K1INV[@]}" merge "$SCR/app-image.cdx.json" "$K1X/k1.cdx.json" "$SCR/app-k1.cdx.json"
step fvalidate "$SCR/app-k1.cdx.json"
step "${K1INV[@]}" included "$SCR/app-k1.cdx.json" "$K1X/k1.cdx.json"
note "Negative controls: missing or inconsistent inventory fails (merge into an SBOM without the catalogued wheel or with"
note "another wheel version; merged SBOM without the OpenSSL component or without the dependency relationship)"
python3 - "$SCR/app-image.cdx.json" "$SCR/app-k1.cdx.json" "$SCR/k1neg" <<'PY'
import copy, json, sys
image, merged, out = sys.argv[1:]
img, mer = json.load(open(image)), json.load(open(merged))
isw = lambda c: str(c.get("purl", "")).startswith("pkg:pypi/cryptography@")
nowheel = copy.deepcopy(img); nowheel["components"] = [c for c in nowheel["components"] if not isw(c)]
otherver = copy.deepcopy(img); [c.update(version="51.0.0") for c in otherver["components"] if isw(c)]
noossl = copy.deepcopy(mer); noossl["components"] = [c for c in noossl["components"] if not c.get("bom-ref", "").startswith("k1:openssl@")]
nodep = copy.deepcopy(mer)
for d in nodep["dependencies"]:
    d["dependsOn"] = [t for t in d.get("dependsOn", []) if not t.startswith("k1:openssl@")]
for name, d in (("nowheel", nowheel), ("otherver", otherver), ("noossl", noossl), ("nodep", nodep)):
    json.dump(d, open(f"{out}-{name}.cdx.json", "w"))
PY
for v in nowheel otherver; do step "=1" "${K1INV[@]}" merge "$SCR/k1neg-$v.cdx.json" "$K1X/k1.cdx.json" "$SCR/k1neg-$v.out.json"; done
for v in noossl nodep; do step "=1" "${K1INV[@]}" included "$SCR/k1neg-$v.cdx.json" "$K1X/k1.cdx.json"; done
step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/app-k1.cdx.json" -o json --file "/work/app-k1.grype.json"
cp "$SCR/app-k1.cdx.json" "$SCR/app-k1.grype.json" "$LOGS/" 2>/dev/null
step sha256sum "$LOGS/app-k1.cdx.json" "$LOGS/app-k1.grype.json" "$LOGS/app-k1-record.cdx.json"
step python3 -c "import json,sys;d=json.load(open(sys.argv[1]));db=d.get('descriptor',{}).get('db',{});print('scanner', d.get('descriptor',{}).get('version'), 'database built', db.get('built') or db.get('status',{}).get('built'));k=[(m['vulnerability']['id'],m['vulnerability']['severity'],m['artifact']['name'],m['artifact']['version'],m['vulnerability'].get('fix',{}).get('state')) for m in d['matches'] if m['artifact']['name'] in ('openssl','cryptography','cffi','pycparser')];print(len(d['matches']),'matches;',len(k),'on K1 components:',sorted(k))" "$SCR/app-k1.grype.json"
note "F-076: every OpenSSL match of the merged scan per copy (Debian packages and the wheel's statically linked copy) with"
note "the identifiers searched; an SBOM OpenSSL component with matches=0 was evaluated and matched nothing"
step python3 -I -B "$REPO/deploy/security/openssl-inventory.py" scan "$SCR/app-k1.grype.json" "$SCR/app-k1.cdx.json"
note "Positive control: the merged SBOM with the K1 OpenSSL component set to 3.0.0 (published advisories) yields OpenSSL"
note "matches and fails the gate; the same control without CPE and package URL is unrecognised and is detected as unscanned"
step "${K1INV[@]}" control "$SCR/app-k1.cdx.json" "$SCR/app-k1-control.cdx.json"
step "${K1INV[@]}" control "$SCR/app-k1.cdx.json" "$SCR/app-k1-unrecognised.cdx.json" unrecognised
step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/app-k1-control.cdx.json" -o json --file "/work/app-k1-control.grype.json"
step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/app-k1-unrecognised.cdx.json" -o json --file "/work/app-k1-unrecognised.grype.json"
cp "$SCR/app-k1-control.cdx.json" "$SCR/app-k1-control.grype.json" "$SCR/app-k1-unrecognised.grype.json" "$LOGS/" 2>/dev/null
step sha256sum "$LOGS/app-k1-control.cdx.json" "$LOGS/app-k1-control.grype.json" "$LOGS/app-k1-unrecognised.grype.json"
step "${K1INV[@]}" scanned "$SCR/app-k1-control.cdx.json" "$SCR/app-k1-control.grype.json"
note "F-076: the same per-copy listing for the positive control report: which CVEs and affected-version constraints the"
note "scanner holds for a generic OpenSSL component (CPE cpe:2.3:a:openssl:openssl), and whether CVE-2026-120664 is among them"
step python3 -I -B "$REPO/deploy/security/openssl-inventory.py" scan "$SCR/app-k1-control.grype.json" "$SCR/app-k1-control.cdx.json" control
step "=1" "${K1INV[@]}" scanned "$SCR/app-k1-unrecognised.cdx.json" "$SCR/app-k1-unrecognised.grype.json"
note "F-069: a match on another openssl does not count: the control component against the real scan of the merged SBOM"
note "(whose only openssl matches are the Debian package) is not scanned; a control from a component without identifiers is refused"
step "=1" "${K1INV[@]}" scanned "$SCR/app-k1-control.cdx.json" "$SCR/app-k1.grype.json"
python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));c=[c for c in d["components"] if str(c.get("bom-ref","")).startswith("k1:openssl@")][0];c.pop("cpe");c.pop("purl");json.dump(d,open(sys.argv[2],"w"))' "$SCR/app-k1.cdx.json" "$SCR/app-k1-stripped.cdx.json"
step "=1" "${K1INV[@]}" control "$SCR/app-k1-stripped.cdx.json" "$SCR/app-k1-stripped-control.cdx.json"
step "=1" "${K1INV[@]}" included "$SCR/app-k1-stripped.cdx.json" "$K1X/k1.cdx.json"
step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/app-k1-control.grype.json" "$DISP" "$APP_ARTIFACT" "$PLATFORM" "$VARIANT" "$SCR/base-image.cdx.json"
note "Image-specific dispositions (PO-014): a synthetic High on the K1 OpenSSL, disposed for this exact image, passes the gate;"
note "the same disposition after a rebuild (another image ID), without the image scope, or scoped to libpq5 fails"
python3 - "$K1X/k1.cdx.json" "$PLATFORM" "$APP_ID" "$SCR/k1disp" <<'PY'
import json, sys
rec, platform, image, out = sys.argv[1:]
o = [c for c in json.load(open(rec))["components"] if c["name"] == "openssl"][0]
scan = {"matches": [{"vulnerability": {"id": "SYNTHETIC-K1-0001", "severity": "High", "fix": {"state": "not-fixed"}},
                     "artifact": {"name": "openssl", "version": o["version"], "type": "binary", "purl": o["purl"]}}]}
json.dump(scan, open(f"{out}-scan.json", "w"))
def disp(artifact):
    return {"dispositions": [{"id": "SYNTHETIC-K1-0001", "package": "openssl", "version": o["version"], "artifact": artifact,
            "platforms": [platform], "disposition": "not-applicable", "applicability": "synthetic control, never committed"}]}
json.dump(disp(f"aegis-app/image={image}"), open(f"{out}-image.json", "w"))
json.dump(disp("aegis-app/image=sha256:" + "0" * 64), open(f"{out}-rebuilt.json", "w"))
PY
python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));d["dispositions"][0]["artifact"]=sys.argv[2];json.dump(d,open(sys.argv[3],"w"))' "$SCR/k1disp-image.json" "aegis-app/libpq5=$(cat "$REPO/deploy/image/libpq5.version")" "$SCR/k1disp-libpq5.json"
step python3 "$REPO/deploy/security/check-scan.py" "$SCR/k1disp-scan.json" "$SCR/k1disp-image.json" "$APP_ARTIFACT" "$PLATFORM" system "$SCR/base-image.cdx.json"
step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/k1disp-scan.json" "$SCR/k1disp-rebuilt.json" "$APP_ARTIFACT" "$PLATFORM" system "$SCR/base-image.cdx.json"
step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/k1disp-scan.json" "$SCR/k1disp-image.json" "${APP_ARTIFACT%;image=*}" "$PLATFORM" system "$SCR/base-image.cdx.json"
step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/k1disp-scan.json" "$SCR/k1disp-libpq5.json" "$APP_ARTIFACT" "$PLATFORM" system "$SCR/base-image.cdx.json"
note "F-037: the frontend component fragment shipped in the image (/app/frontend.cdx.json) is reconciled with the image's"
note "bundle, inventory and notices and the reviewed lock file, validated against the CycloneDX 1.6 schema, merged into"
note "the app SBOM and scanned with the same scanner, database and gate (app-candidate)"
FRX="$SCR/image-frontend"; mkdir -p "$FRX"
FSBOM=(python3 -I "$REPO/deploy/release/frontend-sbom.py")
step bash -c "docker run --rm --network none --entrypoint tar '$APP_TAG' -C /app -cf - frontend frontend.cdx.json | tar -xf - -C '$FRX' && ls -l '$FRX' && sha256sum '$FRX/frontend.cdx.json'"
step "${FSBOM[@]}" verify "$FRX/frontend.cdx.json" "$FRX/frontend" "$REPO/frontend/package-lock.json"
step fvalidate "$FRX/frontend.cdx.json"
note "Negative controls: a fragment that misses a bundled component, changes a version or lists a build-only tool fails"
python3 - "$FRX/frontend.cdx.json" "$SCR/frag" <<'PY'
import copy, json, sys
src, out = sys.argv[1:]
doc = json.load(open(src))
missing = copy.deepcopy(doc); missing["components"] = missing["components"][1:]
version = copy.deepcopy(doc); c = version["components"][0]; c["version"] += "9"; c["purl"] = c["bom-ref"] = c["purl"].rsplit("@", 1)[0] + "@" + c["version"]
tool = copy.deepcopy(doc); t = copy.deepcopy(tool["components"][0]); t.update({"name": "vite", "version": "8.4.4", "purl": "pkg:npm/vite@8.4.4", "bom-ref": "pkg:npm/vite@8.4.4"}); tool["components"].append(t)
for name, d in (("missing", missing), ("version", version), ("tool", tool)):
    json.dump(d, open(f"{out}-{name}.cdx.json", "w"))
PY
for v in missing version tool; do step "=1" "${FSBOM[@]}" verify "$SCR/frag-$v.cdx.json" "$FRX/frontend" "$REPO/frontend/package-lock.json"; done
note "Negative control: the shipped fragment against a bundle whose inventory lost a component fails"
cp -R "$FRX/frontend" "$SCR/frontend-short"
python3 -c 'import json,sys;p=sys.argv[1];d=json.load(open(p));json.dump(d[1:],open(p,"w"))' "$SCR/frontend-short/third-party-inventory.json"
step "=1" "${FSBOM[@]}" verify "$FRX/frontend.cdx.json" "$SCR/frontend-short" "$REPO/frontend/package-lock.json"
step "${FSBOM[@]}" merge "$SCR/app-k1.cdx.json" "$FRX/frontend.cdx.json" "$SCR/app-candidate.cdx.json"
step fvalidate "$SCR/app-candidate.cdx.json"
step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/app-candidate.cdx.json" -o json --file "/work/app-candidate.grype.json"
cp "$SCR/app-candidate.cdx.json" "$SCR/app-candidate.grype.json" "$LOGS/" 2>/dev/null
step sha256sum "$LOGS/app-candidate.cdx.json" "$LOGS/app-candidate.grype.json"
step python3 - "$SCR/app-candidate.cdx.json" "$SCR/app-candidate.grype.json" <<'PY'
import json, sys
sbom, scan = (json.load(open(p)) for p in sys.argv[1:])
npm = sorted(c["purl"] for c in sbom["components"] if str(c.get("purl", "")).startswith("pkg:npm/"))
print("npm components in the candidate SBOM:", npm)
hits = [m for m in scan["matches"] if m["artifact"].get("type") == "npm" or str(m["artifact"].get("purl", "")).startswith("pkg:npm/")]
print("npm matches:", [(m["vulnerability"]["id"], m["artifact"]["name"], m["artifact"]["version"], m["vulnerability"]["severity"]) for m in hits])
print(len(scan["matches"]), "matches in the candidate report")
PY
note "F-039: the merged SBOM's npm components are exactly the verified fragment's (identity, not count)"
step "${FSBOM[@]}" included "$SCR/app-candidate.cdx.json" "$FRX/frontend.cdx.json"
step "${K1INV[@]}" included "$SCR/app-candidate.cdx.json" "$K1X/k1.cdx.json"
note "Negative controls: a merged SBOM that lost a frontend component or carries a substituted one fails"
python3 - "$SCR/app-candidate.cdx.json" "$SCR/merged" <<'PY'
import copy, json, sys
src, out = sys.argv[1:]
doc = json.load(open(src))
npm = [c for c in doc["components"] if str(c.get("purl", "")).startswith("pkg:npm/")]
missing = copy.deepcopy(doc); missing["components"] = [c for c in missing["components"] if c.get("purl") != npm[0]["purl"]]
sub = copy.deepcopy(doc); c = next(c for c in sub["components"] if c.get("purl") == npm[0]["purl"]); c["version"] += "9"; c["purl"] = c["bom-ref"] = c["purl"].rsplit("@", 1)[0] + "@" + c["version"]
for name, d in (("missing", missing), ("substituted", sub)):
    json.dump(d, open(f"{out}-{name}.cdx.json", "w"))
PY
for v in missing substituted; do step "=1" "${FSBOM[@]}" included "$SCR/merged-$v.cdx.json" "$FRX/frontend.cdx.json"; done
step "${GATE_WANT:-=0}" python3 "$REPO/deploy/security/check-scan.py" "$SCR/app-candidate.grype.json" "$DISP" "$APP_ARTIFACT" "$PLATFORM" "$VARIANT" "$SCR/base-image.cdx.json"
note "Positive control: the same scan and gate on the candidate SBOM plus a synthetic npm component with published"
note "advisories (pkg:npm/lodash@4.17.15) reports npm matches and fails the gate, so the frontend scope is really scanned"
python3 - "$SCR/app-candidate.cdx.json" "$SCR/app-control.cdx.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d["components"].append({"type": "library", "bom-ref": "pkg:npm/lodash@4.17.15", "name": "lodash", "version": "4.17.15", "purl": "pkg:npm/lodash@4.17.15"})
json.dump(d, open(sys.argv[2], "w"))
PY
step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/app-control.cdx.json" -o json --file "/work/app-control.grype.json"
step python3 -c 'import json,sys;m=[x for x in json.load(open(sys.argv[1]))["matches"] if x["artifact"]["name"]=="lodash"];print(len(m),"lodash matches:",sorted({(x["vulnerability"]["id"],x["vulnerability"]["severity"],x["vulnerability"].get("fix",{}).get("state")) for x in m}));sys.exit(0 if m else 1)' "$SCR/app-control.grype.json"
step "=1" "${FSBOM[@]}" included "$SCR/app-control.cdx.json" "$FRX/frontend.cdx.json"
step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/app-control.grype.json" "$DISP" "$APP_ARTIFACT" "$PLATFORM" "$VARIANT" "$SCR/base-image.cdx.json"
note "Full app image component table (Syft) for the record"
step cat "$LOGS/app-image.syft.txt"
note "Perl Module::Load applicability (CVE-2026-151128, CVE-2026-151129) in this built app image: package, module search paths, raw scan points, gate"
step docker image inspect "$APP_TAG" --format "app image id={{.Id}} platform={{.Os}}/{{.Architecture}} base=$BASE_REF"
step docker run --rm --network none --read-only --cap-drop ALL --entrypoint sh "$APP_TAG" -c '
set -u
dpkg-query -W -f "\${Package} \${Version} \${Architecture} source=\${source:Package}\n" perl-base
echo "perl packages installed:"; dpkg-query -W -f "\${Package} \${Version}\n" | grep -iE "^(perl|libperl)" 
if dpkg -S "Module/Load.pm" 2>/dev/null; then echo "FAIL a package ships Module/Load.pm"; exit 1; fi; echo "dpkg -S Module/Load.pm: no package ships it"
inc=$(perl -e "print qq{\$_\n} for @INC"); echo "perl @INC:"; echo "$inc"
for d in $inc; do if [ -e "$d/Module/Load.pm" ] || [ -d "$d/Module/Load" ]; then echo "FAIL $d/Module/Load present"; exit 1; fi; done
echo "Module/Load.pm absent from every @INC directory"
found=$(find / -xdev -path "*/Module/Load*" -not -path "/proc/*" 2>/dev/null); if [ -n "$found" ]; then echo "FAIL found: $found"; exit 1; fi
echo "no */Module/Load* path anywhere on the image file system"
if perl -e "use Module::Load; 1" 2>/dev/null; then echo "FAIL Module::Load loads"; exit 1; fi; echo "perl -e \"use Module::Load\" fails: module not loadable"
echo "PASS Module::Load is not installed in this app image"'
step python3 - "$SCR/app-image.grype.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
hits = [m for m in d["matches"] if m["vulnerability"]["id"] in ("CVE-2026-151128", "CVE-2026-151129")]
for m in hits:
    a = m["artifact"]
    print(m["vulnerability"]["id"], m["vulnerability"]["severity"], m["vulnerability"].get("fix", {}).get("state"),
          a["name"], a["version"], a["type"], a.get("purl"), [l["path"] for l in a.get("locations", [])],
          [(x.get("matcher"), x.get("searchedBy", {}).get("package")) for x in m.get("matchDetails", [])])
print(len(hits), "raw match points for the two Module::Load CVEs")
PY
step bash -c "python3 '$REPO/deploy/security/check-scan.py' '$SCR/app-image.grype.json' '$DISP' '$APP_ARTIFACT' '$PLATFORM' '$VARIANT' '$SCR/base-image.cdx.json' | grep -E 'CVE-2026-15112[89]|^fixable'"
if [ "$VARIANT" = system ]; then
  note "F-105 (DEC-084): Kerberos KDB applicability (CVE-2026-144715) in this scanned app image, read-only and without network; the SQLite probe needs the running app (sections 38 and 88)"
  # shellcheck disable=SC2046
  step bash -c "docker run --rm -i --network none --read-only --cap-drop ALL --entrypoint python '$APP_TAG' -I -B - kdb $(f105_versions CVE-2026-144715 pkg) < '$F105_PROBE'"
else
  note "NOT RUN (binary variant): the F-105 KDB probe needs the Debian libpq5 closure of the system variant"; step '~' false
fi
note "Runtime images: the official pins exactly as deployed (DEC-057); scanned and gated per architecture"
scan_image image-db "$DB_REF" "$DB_REF"
scan_image image-proxy "$PROXY_REF" "$PROXY_REF"
scan_image image-proxy-init "$PI_REF" "$PI_REF"
note "F-038: per-finding mapping of the two Perl Module::Load, the SQLite CLI, the three SQLite FTS5 and the Kerberos KDB (F-105) findings in every report"
note "of this run (runtime applicability: Perl and SQLite CLI checks above, the running app's library maps in section 35)"
step python3 "$HERE/finding-map.py" "$DISP" "$PLATFORM" CVE-2026-151128,CVE-2026-151129,CVE-2026-119586,CVE-2026-154739,CVE-2026-154740,CVE-2026-159452,CVE-2026-144715 \
     "app-image=$APP_ARTIFACT=$SCR/app-image.grype.json" "app-candidate=$APP_ARTIFACT=$SCR/app-candidate.grype.json" \
     "image-db=$DB_REF=$SCR/image-db.grype.json" "image-proxy=$PROXY_REF=$SCR/image-proxy.grype.json" "image-proxy-init=$PI_REF=$SCR/image-proxy-init.grype.json"
note "Scope enforcement: a disposition for another package version, artifact or platform does not pass"
mutate_disp(){ # mutate_disp <artifact prefix> <out prefix>: three copies, each with one scope field of one disposition changed
  python3 - "$DISP" "$1" "$2" <<'PY'
import json, sys
src, prefix, out = sys.argv[1:]
for field, value in (("version", "0:0-other"), ("artifact", prefix + "other@sha256:" + "0" * 64), ("platforms", ["linux/other"])):
    d = json.load(open(src))
    mine = [e for e in d["dispositions"] if e["artifact"].startswith(prefix)]
    mine[0][field] = value
    json.dump(d, open(f"{out}-{field.rstrip('s')}.json", "w"))
PY
}
mutate_disp aegis-app/ "$SCR/disp"
for v in version artifact platform; do
  step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/app-image.grype.json" "$SCR/disp-$v.json" "$APP_ARTIFACT" "$PLATFORM" system "$SCR/base-image.cdx.json"
  step expect_in_log "without in-scope disposition: 1;"
done
note "Layer scope: a base-scoped disposition does not cover a component the base image does not contain"
python3 - "$SCR/base-image.cdx.json" "$SCR/app-image.grype.json" "$DISP" "$SCR/base-minus.cdx.json" <<'PY'
import json, sys
sbom, scan, disp = (json.load(open(p)) for p in sys.argv[1:4])
out = sys.argv[4]
based = {(d["id"], d["package"], d["version"]) for d in disp["dispositions"] if d["artifact"].startswith("aegis-app/base=")}
hit = next(m["artifact"] for m in scan["matches"] if (m["vulnerability"]["id"], m["artifact"]["name"], m["artifact"]["version"]) in based)
sbom["components"] = [c for c in sbom["components"] if (c.get("name"), c.get("version")) != (hit["name"], hit["version"])]
json.dump(sbom, open(out, "w"))
print("removed from the base SBOM copy:", hit["name"], hit["version"])
PY
step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/app-image.grype.json" "$DISP" "$APP_ARTIFACT" "$PLATFORM" system "$SCR/base-minus.cdx.json"
step expect_in_log "scope mismatch:"
fi

if in_group core; then  # F-100: section 95 (group core)
section 95-clean-host-official-images
# DEC-057 / F-021 on a clean host: every container and every image is removed; the product release
# is added and installed from scratch, so aegisctl loads the signed app image and Compose pulls each
# official runtime pin by digest (every docker call is traced). With the registry unreachable, a
# restart needs no registry while the images are present; an update or a start whose pinned image is
# absent is refused by the preflight with the selected release, its containers and database unchanged.
HC="$WORK/home-clean"; PROJECTC="${PROJECT}clean"; FDB_REF=$(cat "$REL/fdbpin.db-ref")
ctc(){ python3 "$WORK/bootstrap-clean/aegisctl" --home "$HC" "$@"; }
image_count(){ local n; n=$(docker images -aq | sort -u | wc -l); echo "images on this host: $n"; [ "$n" = "$1" ]; }
clean_state(){ cat "$HC/state/current.json"; echo; ls "$HC/state"
  docker ps -a --filter "label=com.docker.compose.project=$PROJECTC" --format '{{.ID}} {{.Names}} {{.Image}} {{.State}}' | sort
  docker exec -i "$PROJECTC-db-1" psql -X -U aegis_bootstrap -d aegis -Atc "select installation_id from aegis_ops.installation; select string_agg(datname, ',' order by datname) from pg_database"; }
pin_digests(){ # the pinned index digest and this host's platform manifest digest of each reference
  local r host; host=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
  for r in "$@"; do docker manifest inspect "${r%%:*}@${r##*@}" | python3 -c '
import json, sys
ref, host = sys.argv[1], sys.argv[2].split("/")
entries = json.load(sys.stdin).get("manifests", [])
print(ref)
print("  index", ref.rsplit("@", 1)[1], "with", len(entries), "entries")
mine = [m for m in entries if [m["platform"]["os"], m["platform"]["architecture"]] == host]
for m in mine:
    p = m["platform"]
    print("  platform", "/".join(x for x in (p["os"], p["architecture"], p.get("variant", "")) if x), "manifest", m["digest"])
sys.exit(0 if mine else 1)' "$r" "$host" || return 1; done; }
note "Remove every deployment, container and image from this disposable host"
step D "$(cur release)" "$(cur db)" --profile jobs down -v --remove-orphans
step '~' DC "$WORK/home6" "$PROJECT6" f1 aegis down -v --remove-orphans
step '~' net_rm "$H"; step '~' net_rm "$WORK/home6"
step '~' bash -c "for p in ${PROJECT}edge ${PROJECT}edgex ${PROJECT}edgez ${PROJECT}edgeo ${PROJECT}edgep ${PROJECT}edgeq ${PROJECT}identi ${PROJECT}identr ${PROJECT}identv ${PROJECT}identw ${PROJECT}identx ${PROJECT}identy; do docker rm -f \$p-n2probe \$p-intruder \$p-operator-proxy 2>/dev/null; docker ps -aq --filter name=^\$p-idc- | xargs -r docker rm -f; docker ps -aq --filter label=com.docker.compose.project=\$p | xargs -r docker rm -f; docker volume ls -q --filter label=com.docker.compose.project=\$p | xargs -r docker volume rm; docker network ls -q --filter label=com.docker.compose.project=\$p | xargs -r docker network rm; for k in backend edge ingress; do docker network rm \${p}_\$k 2>/dev/null; done; done; docker network rm ${PROJECT}edgex-decoy 2>/dev/null; true"
step '~' docker rm -f "$OPERATOR" "$ACMECA" "$PROJECT-holder" "${PROJECT}api-operator-proxy" "${PROJECT}api-client-a" "${PROJECT}api-client-b" "${PROJECT}api-client-c" "${PROJECT}api-client-d" "${PROJECT}web-operator-proxy" "${PROJECT}web-client-a" "${PROJECT}web-client-b"
step '~' bash -c "for p in ${PROJECT}api ${PROJECT}web; do docker ps -aq --filter label=com.docker.compose.project=\$p | xargs -r docker rm -f; docker volume ls -q --filter label=com.docker.compose.project=\$p | xargs -r docker volume rm; done"
step bash -c "ids=\$(docker ps -aq); [ -z \"\$ids\" ] || docker rm -f \$ids; ids=\$(docker images -aq | sort -u); [ -z \"\$ids\" ] || docker rmi -f \$ids >/dev/null; docker image prune -af >/dev/null; docker images -a"
step image_count 0
note "Bootstrap from the product release: verify the signed manifest and bundle digest, extract aegisctl"
step ssh-keygen -Y verify -f "$SCR/allowed_signers" -I aegis-release -n aegis-release -s "$REL/$PRODUCT/release.json.sig" < "$REL/$PRODUCT/release.json"
mkdir -p "$WORK/bootstrap-clean"
step python3 -c "import hashlib,json,sys;m=json.load(open('$REL/$PRODUCT/release.json'));d=hashlib.sha256(open('$REL/$PRODUCT/bundle.tar','rb').read()).hexdigest();print(d);sys.exit(0 if d==m['bundle']['sha256'] else 1)"
step tar -xf "$REL/$PRODUCT/bundle.tar" -C "$WORK/bootstrap-clean" aegisctl
step ctc init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORT" --project "$PROJECTC" --ipv4-edge 10.174.97.0/24
step ctc identity init  # DEC-085: the product mounts the identity key ring
cp "$SCR/server.pem" "$HC/certs/cert.pem"; cp "$SCR/server.key" "$HC/certs/key.pem"; chown 10002:10002 "$HC/certs/key.pem"; chmod 0400 "$HC/certs/key.pem"
note "release-add on the clean host: loads the signed app image; Compose pulls the three official pins by digest"
step traced ctc release-add "$REL/$PRODUCT"
for r in db proxy proxy-init; do step expect_in_log "pulling the $r image docker.io/library/.* through Compose"; done
step compose_pulled db proxy proxy-init
step image_count 4
step bash -c "for r in '$DB_REF' '$PROXY_REF' '$PI_REF'; do d=\${r##*@}; n=\${r%%:*}; n=\${n#docker.io/library/}; o=\$(docker image inspect \"\$r\" --format '{{.Id}} {{.Os}}/{{.Architecture}} {{json .RepoDigests}}') || exit 1; printf '%s\n' \"\$o\"; printf '%s\n' \"\$o\" | grep -q \"\\\"\$n@\$d\\\"\" || exit 1; done 2>&1; echo 'each runtime image is known by its pinned repository digest'"
note "Tested official images: pinned index digest and this platform's manifest digest"
step pin_digests "$DB_REF" "$PROXY_REF" "$PI_REF" "$FDB_REF"
step bash -c "docker images --digests --format '{{.Repository}}:{{.Tag}} {{.Digest}} {{.ID}}'"
step traced ctc install "$PRODUCT"; step no_pull
step https_get "$SCR/server-ca.pem" /readyz
step svc_image db "$DB_ID" "$PROJECTC"; step svc_image proxy "$PROXY_ID" "$PROJECTC"
step bash -c "c=\$(docker ps -aq --filter 'label=com.docker.compose.project=$PROJECTC' --filter 'label=com.docker.compose.service=proxy-init'); [ -n \"\$c\" ] && docker inspect \$c --format '{{.Image}} {{.State.Status}} exit={{.State.ExitCode}}' && [ \"\$(docker inspect \$c --format '{{.Image}}')\" = \"\$(docker image inspect '$PI_REF' --format '{{.Id}}')\" ]"
CLEAN_INSTALL=$(docker exec -i "$PROJECTC-db-1" psql -X -U aegis_bootstrap -d aegis -Atc "select installation_id from aegis_ops.installation")
note "installation on the clean host: $CLEAN_INSTALL"
note "A second release whose PostgreSQL pin differs (fdbpin): release-add has Compose pull only that pin"
step traced ctc release-add "$REL/fdbpin"; step compose_pulled db
step docker image inspect "$FDB_REF" --format '{{.Id}} {{.Os}}/{{.Architecture}} {{json .RepoDigests}}'
note "Registry unreachable from here on: Docker Hub names resolve to an unreachable address"
step registry_block
note "Restart without the registry: the pinned images are present, so stop and start pull nothing"
step traced ctc stop --all
step traced ctc start; step no_pull
step https_get "$SCR/server-ca.pem" /readyz
note "Update preflight (F-021): the target's PostgreSQL pin is absent and cannot be pulled; refused before any change"
step docker rmi "$FDB_REF"
BEFORE=$(clean_state); echo "$BEFORE" | tee -a "$LOG"
same_state(){ diff <(echo "$BEFORE") <(clean_state) && echo 'selected release, containers, installation and databases unchanged'; }
step "=5" traced ctc update fdbpin
step expect_in_log "db image docker.io/library/postgres:.*@${FDB_REF##*@} is not present and cannot be pulled through Compose"
step compose_pulled db
step same_state
step bash -c "! test -e '$HC/state/journal.json' && echo 'no update journal'"
step https_get "$SCR/server-ca.pem" /readyz
note "A pinned image of the selected release is absent and cannot be pulled: start is refused before any container is created"
step ctc stop --all
step DC "$HC" "$PROJECTC" "$PRODUCT" aegis --profile jobs down --remove-orphans
step docker rmi "$PI_REF"
step "=5" traced ctc start; step expect_in_log "proxy-init image docker.io/library/busybox:.* is not present and cannot be pulled through Compose"
step compose_pulled proxy-init
step bash -c "n=\$(docker ps -aq --filter 'label=com.docker.compose.project=$PROJECTC' | wc -l); echo \"containers of the project: \$n\"; [ \"\$n\" = 0 ]"
step bash -c "! docker image inspect '$PI_REF' >/dev/null 2>&1 && echo 'BusyBox pin absent'"
note "Registry reachable again: start has Compose pull the missing pin by digest; the data volume is unchanged"
step registry_unblock
step traced ctc start
step expect_in_log "pulling the proxy-init image docker.io/library/busybox:.* through Compose"
step compose_pulled proxy-init
step https_get "$SCR/server-ca.pem" /readyz
step bash -c "[ \"\$(docker exec -i '$PROJECTC-db-1' psql -X -U aegis_bootstrap -d aegis -Atc 'select installation_id from aegis_ops.installation')\" = '$CLEAN_INSTALL' ] && echo 'same installation and database after the refused and the successful start'"
step ctc status
step DC "$HC" "$PROJECTC" "$PRODUCT" aegis --profile jobs down -v --remove-orphans
step net_rm "$HC"
unset -f ctc image_count clean_state pin_digests same_state

fi  # in_group core (95)
fi  # STOP_AFTER

section 99-teardown
step '~' docker rm -f "$OPERATOR" "$ACMECA" "$PROJECT-holder" "${PROJECT}api-operator-proxy" "${PROJECT}api-client-a" "${PROJECT}api-client-b" "${PROJECT}api-client-c" "${PROJECT}api-client-d" "${PROJECT}web-operator-proxy" "${PROJECT}web-client-a" "${PROJECT}web-client-b"
step '~' bash -c "for p in ${PROJECT}api ${PROJECT}web; do docker ps -aq --filter label=com.docker.compose.project=\$p | xargs -r docker rm -f; docker volume ls -q --filter label=com.docker.compose.project=\$p | xargs -r docker volume rm; done"
step D "$(cur release)" "$(cur db)" --profile jobs down -v --remove-orphans
step '~' DC "$WORK/home6" "$PROJECT6" f1 aegis down -v --remove-orphans
step '~' net_rm "$H"; step '~' net_rm "$WORK/home6"
step '~' bash -c "for p in ${PROJECT}edge ${PROJECT}edgex ${PROJECT}edgez ${PROJECT}edgeo ${PROJECT}edgep ${PROJECT}edgeq ${PROJECT}identi ${PROJECT}identr ${PROJECT}identv ${PROJECT}identw ${PROJECT}identx ${PROJECT}identy; do docker rm -f \$p-n2probe \$p-intruder \$p-operator-proxy 2>/dev/null; docker ps -aq --filter name=^\$p-idc- | xargs -r docker rm -f; docker ps -aq --filter label=com.docker.compose.project=\$p | xargs -r docker rm -f; docker volume ls -q --filter label=com.docker.compose.project=\$p | xargs -r docker volume rm; docker network ls -q --filter label=com.docker.compose.project=\$p | xargs -r docker network rm; for k in backend edge ingress; do docker network rm \${p}_\$k 2>/dev/null; done; done; docker network rm ${PROJECT}edgex-decoy 2>/dev/null; true"
step docker ps -aq --filter "label=com.docker.compose.project=$PROJECT"
step docker volume ls -q --filter "label=com.docker.compose.project=$PROJECT"
for f in "$LOGS"/[0-9][0-9]-*.log; do
  printf '%-36s ok=%-4s mismatch=%-3s info=%s\n' "$(basename "$f" .log)" "$(grep -c '^--- exit=.* ok$' "$f")" "$(grep -c '^--- exit=.* MISMATCH$' "$f")" "$(grep -c '^--- exit=.* info$' "$f")"
done > "$LOGS/summary.txt"
cat "$LOGS/summary.txt"
echo "done: logs in $LOGS"
if [ -s "$LOGS/expectations.txt" ]; then echo "EXPECTATION MISMATCHES:"; cat "$LOGS/expectations.txt"; exit 1; fi
echo "all checked steps matched their expected exit status"
