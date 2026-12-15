#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# AEGIS WP-002 deployment regression suite (ADR-033). Builds the product image, signs it and
# the synthetic fixture releases with a per-run test key, and drives aegisctl exactly as an
# operator would: install, upgrades, failed updates, serialization, interruption, refusal of
# bad evidence, verified restore, both proxy modes, all certificate sources, IPv6, SBOM and scan.
#
# Usage: AEGIS_TEST_DISPOSABLE=1 run-deployment-tests.sh <new-work-dir> <new-log-dir>
#   AEGIS_TEST_PSYCOPG=system|binary  image variant (default system; binary only for development
#                                     hosts without the Debian archive; not release evidence)
#   AEGIS_TEST_IPV6=1|0               dual-stack installation section (default 1)
#   AEGIS_TEST_SCAN=1|0               SBOM and vulnerability scan section (default 1)
#   AEGIS_TEST_IMAGE_CANDIDATE=1|0    image remediation candidate mode (COORD-20261214-PO-014;
#                                     default 0): builds the PostgreSQL and Caddy candidates
#                                     (deploy/candidates/image-remediation), installs the product
#                                     release with the official images, then every fixture release
#                                     pins the candidates (official-to-candidate upgrade) and fdbpin
#                                     the official PostgreSQL image (rollback); the scan section
#                                     gates the candidates under their own dispositions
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
RUN_ID=$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')
PROJECT="aegistest$RUN_ID"; PROJECT6="aegistest6$RUN_ID"
[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT")" ] || refuse "project $PROJECT already exists"
echo "Compose projects for this run: $PROJECT $PROJECT6"

NGINX_IMAGE=nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de
CADDY_IMAGE=caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7
SYFT_IMAGE=anchore/syft@sha256:e97e20b6e6d1699c60296b66ab337941724f9bd06ac279d893eda89601fc4b2a
GRYPE_IMAGE=anchore/grype@sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c
DB_REF=$(sed -n '/^  db:/,/^  [a-z]/s/^    image: //p' "$REPO/deploy/bundle/compose.yaml")   # product database pin
CANDIDATE=${AEGIS_TEST_IMAGE_CANDIDATE:-0}; case "$CANDIDATE" in 0|1) ;; *) refuse "AEGIS_TEST_IMAGE_CANDIDATE must be 0 or 1" ;; esac
CANDIDATES="$REPO/deploy/candidates/image-remediation"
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
# local_service_env <local.json>: format aegis-release/2 service image variables (the verified local
# ids release-add recorded; aegisctl itself re-verifies the signed release and never reads them)
local_service_env(){ python3 -c 'import json,sys
v = {"db": "AEGIS_DB_IMAGE", "proxy": "AEGIS_PROXY_IMAGE", "proxy-init": "AEGIS_PROXY_INIT_IMAGE"}
for r, i in sorted(json.load(open(sys.argv[1])).get("services", {}).items()):
    print(f"{v[r]}={i}")' "$1"; }
# DC <home> <project> <release> <db> <compose args...>: compose with the same inputs aegisctl uses
DC(){ local home=$1 proj=$2 rel=$3 db=$4; shift 4
  local files=(-f "$home/releases/$rel/bundle/compose.yaml")
  grep -q '^AEGIS_IPV6=1' "$home/config/aegis.env" && files+=(-f "$home/releases/$rel/bundle/compose.ipv6.yaml")
  local cfg=(); mapfile -t cfg < <(grep -E '^AEGIS_[A-Z0-9_]+=' "$home/config/aegis.env"; local_service_env "$home/releases/$rel/local.json")
  env "${cfg[@]}" AEGIS_HOME="$home" AEGIS_BUNDLE="$home/releases/$rel/bundle" \
    AEGIS_APP_IMAGE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["image_id"])' "$home/releases/$rel/local.json")" \
    AEGIS_DB_NAME="$db" docker compose -p "$proj" --project-directory "$home" "${files[@]}" "$@"; }
D(){ DC "$H" "$PROJECT" "$@"; }
cur(){ python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$H/state/current.json" "$1"; }
psql_q(){ docker exec -i "$PROJECT-db-1" psql -X -q -v ON_ERROR_STOP=1 -U aegis_bootstrap -d "${2:-$(cur db)}" -Atc "$1"; }
https_get(){ # https_get <ca> <path> [curl args]: through the published proxy port
  local ca=$1 p=$2; shift 2
  curl -sS --fail-with-body --noproxy '*' --cacert "$ca" --resolve "aegis.test:$PORT:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$PORT$p"; }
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
SPOOF=(-H 'X-Forwarded-For: 203.0.113.66' -H 'X-Forwarded-Proto: http' -H 'X-Forwarded-Host: evil.test'
       -H 'Forwarded: for=203.0.113.66;proto=http;host=evil.test' -H 'X-Real-IP: 203.0.113.66' -H 'X-Forwarded-Port: 80')
check_whoami(){ python3 - "$1" <<'PY'
import json, sys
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
note "Psycopg variant: $VARIANT; image remediation candidate mode: $CANDIDATE"
for i in "$NGINX_IMAGE" "$CADDY_IMAGE" "$SYFT_IMAGE" "$GRYPE_IMAGE"; do
  step bash -c "docker image inspect '$i' >/dev/null 2>&1 && echo 'present locally' || docker pull -q '$i'"
done

section 10-build
step bash "$REPO/deploy/release/build-image.sh" "$SCR/context" "$APP_TAG" "$VARIANT"
docker image inspect "$APP_TAG" >/dev/null 2>&1 || { echo "ABORT: product image was not built" | tee -a "$LOG"; echo "10-build: image build failed" >> "$LOGS/expectations.txt"; exit 1; }
step docker image inspect "$APP_TAG" --format 'id={{.Id}} user={{.Config.User}} size={{.Size}} platform={{.Os}}/{{.Architecture}} labels={{json .Config.Labels}}'
step docker run --rm --network none "$APP_TAG" python -c "import django,psycopg,gunicorn,sys;print(sys.version.split()[0],django.__version__,psycopg.__version__,'impl='+psycopg.pq.__impl__,'libpq='+str(psycopg.pq.version()),gunicorn.__version__)"
LIBPQ_WANT="=0"; [ "$VARIANT" = system ] || LIBPQ_WANT='!0'
note "System libpq: Debian package, linked libraries and notice file (release builds only)"
step "$LIBPQ_WANT" docker run --rm --network none "$APP_TAG" sh -c 'dpkg-query -W -f "\${Package} \${Version} \${Architecture} source=\${source:Package}/\${source:Version}\n" libpq5 && apt-mark showhold && for f in $(dpkg -L libpq5 | grep "libpq.so.5\."); do ldd "$f"; done && sha256sum /usr/share/doc/libpq5/copyright'
step "$LIBPQ_WANT" docker run --rm --network none "$APP_TAG" python -c "import importlib.util,sys;sys.exit(1 if importlib.util.find_spec('psycopg_binary') else 0)"
note "Explicit final-stage file list: no build inputs or package installers in the image"
step docker run --rm --network none "$APP_TAG" sh -c 'ls -AR /app | head -40; found=$(find / -xdev \( -name "*.whl" -o -name "requirements*.lock" -o -name Dockerfile -o -name libpq5.version -o -path /build -o -path "/opt/venv/bin/pip*" -o -path "/usr/local/bin/pip*" -o -path "/usr/local/lib/python3*/site-packages/pip" -o -path "/usr/local/lib/python3*/ensurepip" \) -print 2>/dev/null); if [ -n "$found" ]; then echo "FAIL build artifacts present:"; echo "$found"; exit 1; fi; echo "PASS no wheels, lock files, Dockerfile or pip in the image"'
note "Per-run synthetic release key, an untrusted key, and the trusted-signers file"
step ssh-keygen -q -t ed25519 -N '' -C aegis-test-release -f "$SCR/release-key"
step ssh-keygen -q -t ed25519 -N '' -C untrusted -f "$SCR/untrusted-key"
echo "aegis-release $(cut -d' ' -f1,2 "$SCR/release-key.pub")" > "$SCR/allowed_signers"
DEVFLAG=(); [ "$VARIANT" = system ] || DEVFLAG=(--development)
CANDENV=()
if [ "$CANDIDATE" = 1 ]; then
  note "Image remediation candidates (PO-014, DEC-054): pinned builds and provenance; not pushed or published"
  step bash "$CANDIDATES/build-candidates.sh" "$SCR/candidates"
  cp "$SCR/candidates/provenance.txt" "$LOGS/candidate-provenance.txt" 2>/dev/null
  cp "$SCR/candidates/provenance.json" "$LOGS/candidate-provenance.json" 2>/dev/null
  cp -r "$SCR/candidates/caddy-buildinfo" "$LOGS/" 2>/dev/null
  mkdir -p "$LOGS/artifacts"; cp "$SCR/candidates/caddy-candidate-source.tar.gz"* "$SCR/candidates/source-verified.txt" "$LOGS/artifacts/" 2>/dev/null
  step test -s "$SCR/candidates/provenance.json"
  step cat "$SCR/candidates/source-verified.txt"
  [ -s "$SCR/candidates/candidates.env" ] || { echo "ABORT: candidates were not built" | tee -a "$LOG"; echo "10-build: candidate build failed" >> "$LOGS/expectations.txt"; exit 1; }
  # shellcheck disable=SC1091
  . "$SCR/candidates/candidates.env"
  CANDENV=(env "AEGIS_CANDIDATE_DB_IMAGE=$CAND_DB_IMAGE" "AEGIS_CANDIDATE_PROXY_IMAGE=$CAND_PROXY_IMAGE")
  step cat "$SCR/candidates/candidates.env"
  note "gosu removal: absent from the candidate; started as root (never done by AEGIS, which runs the database as 999:999) the entry point fails closed"
  step docker run --rm --network none --entrypoint sh "$CAND_DB_IMAGE" -c '! command -v gosu && ! test -e /usr/local/bin/gosu && echo "gosu absent"'
  step '!0' timeout 120 docker run --rm --network none -e POSTGRES_PASSWORD=synthetic-only "$CAND_DB_IMAGE"
  step expect_in_log "gosu: not found"
  step docker run --rm --network none --user 999:999 --entrypoint postgres "$CAND_DB_IMAGE" --version
fi
step "${CANDENV[@]}" bash "$HERE/build-fixture-releases.sh" "$APP_TAG" "$REL" "$SCR/release-key" "${DEVFLAG[@]}"
if [ "$CANDIDATE" = 1 ]; then
  note "Licence and corresponding-source inventory of every image the multi-image fixture releases carry (GPL/LGPL packages, runtimes)"
  PI_REF=$(sed -n '/^  proxy-init:/,/^  [a-z]/s/^    image: //p' "$REPO/deploy/bundle/compose.yaml")
  step python3 "$CANDIDATES/source-inventory.py" "$LOGS/source-inventory.json" "app=debian:$APP_TAG" "app=python:$APP_TAG:/usr/local/bin/python3" \
    "db=debian:$CAND_DB_IMAGE" "proxy=alpine:$CAND_PROXY_IMAGE" "proxy=go:$CAND_PROXY_IMAGE:/usr/bin/caddy" "proxy-init=busybox:$PI_REF"
  note "Default candidate behaviour: the Caddy candidate's default command serves what the official image serves; time zone data is embedded"
  step bash -c "for i in '$(sed -n '/^  proxy:/,/^  [a-z]/s/^    image: //p' "$REPO/deploy/bundle/compose.yaml")' '$CAND_PROXY_IMAGE'; do c=\$(docker run -d --network none \$i); sleep 3; docker exec \$c wget -qO- http://127.0.0.1:80/ | sha256sum; docker inspect \$c --format '{{json .Config.Cmd}} {{json .Config.Entrypoint}} {{.Config.User}} {{.Config.WorkingDir}} {{json .Config.Env}}'; docker rm -f \$c >/dev/null; done | tee '$SCR/caddy-default.txt'; [ \"\$(sed -n 1p '$SCR/caddy-default.txt')\" = \"\$(sed -n 3p '$SCR/caddy-default.txt')\" ] && [ \"\$(sed -n 2p '$SCR/caddy-default.txt' | cut -d' ' -f1-4)\" = \"\$(sed -n 4p '$SCR/caddy-default.txt' | cut -d' ' -f1-4)\" ]"
  step bash -c "for i in '$(sed -n '/^  proxy:/,/^  [a-z]/s/^    image: //p' "$REPO/deploy/bundle/compose.yaml")' '$CAND_PROXY_IMAGE'; do docker run --rm --network none --entrypoint sh \$i -c 'test ! -e /usr/share/zoneinfo/Europe/Berlin && grep -qa Europe/Berlin /usr/bin/caddy' && echo \"\$i: no system zone files; the zone database is embedded in /usr/bin/caddy\" || exit 1; done"
fi
PROXY_REF=$(sed -n '/^  proxy:/,/^  [a-z]/s/^    image: //p' "$REPO/deploy/bundle/compose.yaml")
OFFICIAL_DB_ID=$(docker image inspect "$DB_REF" --format '{{.Id}}' 2>/dev/null)
OFFICIAL_PROXY_ID=$(docker image inspect "$PROXY_REF" --format '{{.Id}}' 2>/dev/null)
FIX_DB_ID=${CAND_DB_IMAGE:-$OFFICIAL_DB_ID}; FIX_PROXY_ID=${CAND_PROXY_IMAGE:-$OFFICIAL_PROXY_ID}
PROXY_IMAGE=${CAND_PROXY_IMAGE:-$CADDY_IMAGE}   # the proxy image the fixture releases deploy
note "Product release images: db $OFFICIAL_DB_ID proxy $OFFICIAL_PROXY_ID; fixture releases: db $FIX_DB_ID proxy $FIX_PROXY_ID"
PRODUCT=$(cat "$REL/PRODUCT_RELEASE" 2>/dev/null || echo missing)
note "Product release: $PRODUCT"
step bash -c "for r in '$REL'/*/release.json; do python3 -c 'import json,sys;m=json.load(open(sys.argv[1]));print(m[\"release\"],m[\"image\"][\"id\"],m[\"image\"][\"platform\"],m[\"image\"][\"sha256\"][:16],\"development\" if m[\"development\"] else \"\")' \"\$r\"; done"

section 15-release-verification
note "Bootstrap: the operator verifies the signed manifest and the bundle digest, then extracts aegisctl"
step ssh-keygen -Y verify -f "$SCR/allowed_signers" -I aegis-release -n aegis-release -s "$REL/$PRODUCT/release.json.sig" < "$REL/$PRODUCT/release.json"
mkdir -p "$WORK/bootstrap"
step python3 -c "import hashlib,json,sys;m=json.load(open('$REL/$PRODUCT/release.json'));d=hashlib.sha256(open('$REL/$PRODUCT/bundle.tar','rb').read()).hexdigest();print(d);sys.exit(0 if d==m['bundle']['sha256'] else 1)"
step tar -xf "$REL/$PRODUCT/bundle.tar" -C "$WORK/bootstrap" aegisctl
note "Initialise: integrated proxy with an operator-supplied certificate (synthetic CA)"
step ctl init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORT" --project "$PROJECT"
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
step bash -c "r=\$(sed -n '/^tampering staged copy/,/REFUSED/{p;/REFUSED/q;}' '$LOG'); echo \"\$r\"; case \"\$r\" in *'loading them'*) exit 1 ;; esac; echo 'refused before docker load'"
step bash -c "! ls -d '$H'/releases/.add.* 2>/dev/null && ! test -e '$H/releases/f1' && echo 'no staging left, f1 not registered'"
note "Accepted: changing the source directory after staging has no effect (the staged, verified bytes are loaded)"
cp -r "$REL/f2" "$SCR/rel-src"
step paused_add "$SCR/rel-src" tamper_source
step python3 -c "import json,sys;m=json.load(open('$REL/f2/release.json'));l=json.load(open('$H/releases/f2/local.json'))['image_id'];print(l, m['image']['ids']);sys.exit(0 if l in m['image']['ids'] else 1)"
step stat -c '%n %U mode=%a' "$H/releases" "$H/releases/f2/release.json" "$H/releases/f2/bundle.tar"
note "Accepted: every genuine signed release"
for r in "$PRODUCT" f1 ffail fpartial fpartialfix fpartialbad fnonatomic fslow fdbpin; do step ctl release-add "$REL/$r"; done
note "Twin releases (same names and migrations, other images) registered in a separate test home only"
step ctl2 init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --project "${PROJECT}twin"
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
note "Negative: system trust store only (expected curl exit 60)"
# Retried only on a transport reset (curl 35), which is not a trust decision.
step "=60" bash -c "for i in 1 2 3; do curl -sS --noproxy '*' --resolve 'aegis.test:$PORT:127.0.0.1' 'https://aegis.test:$PORT/readyz' -o /dev/null; rc=\$?; [ \$rc -ne 35 ] && exit \$rc; sleep 1; done; exit \$rc"
step psql_q "select installation_id is not null, created_at is not null from aegis_ops.installation"
step psql_q "select app || '.' || name from aegis.django_migrations order by 1"
step "=5" ctl install "$PRODUCT"
note "The product release runs the official images"
step svc_image db "$OFFICIAL_DB_ID"; step svc_image proxy "$OFFICIAL_PROXY_ID"
note "Storage baseline written by the official PostgreSQL image"
step storage_seed
step storage_record "$SCR/storage-official.txt"
step storage_verify

section 25-upgrade
note "Upgrades: stop writers, capture the bound record and verified backup, migrate first, cut over"
[ "$CANDIDATE" = 1 ] && note "Candidate mode: f1 pins the PostgreSQL and Caddy candidates, so this is the official-to-candidate upgrade"
CAPTURE_DB=$(db_container); note "database container before the update (the backup is captured under it): $CAPTURE_DB"
step ctl update f1
EVF1=$(evidence_of 1); note "product-to-f1 update evidence: $EVF1"
step svc_image db "$FIX_DB_ID"; step svc_image proxy "$FIX_PROXY_ID"
note "Storage after the database image change: same settings and collation versions; heap and indexes verified"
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
step psql_q "select app || '.' || name || ' ' || left(sha256, 12) from aegis.aegis_migration_integrity order by 1"
step psql_q "select update_id, outcome, record_sha256 is not null from aegis_ops.update_marker order by created_at"
EV=$(evidence_of 1)
step ls -l "$EV"
step python3 -c "import json;r=json.load(open('$EV/record.json'));print(json.dumps({k:r[k] for k in ('update_id','installation_id','database','consistency','backup')},indent=1));print('previous',r['previous']['release'],r['previous']['image_id'],'target',r['target']['release'],r['target']['image_id'])"
step bash -c "[ \"\$(sha256sum < '$EV/record.json' | cut -d' ' -f1)\" = \"\$(cat '$EV/record.sha256')\" ] && echo 'host digest matches' && [ \"\$(cat '$EV/record.sha256')\" = \"\$(docker exec -i '$PROJECT-db-1' psql -X -U aegis_bootstrap -d aegis -Atc \"select record_sha256 from aegis_ops.update_marker where update_id = '\$(basename '$EV')'\")\" ] && echo 'database digest matches'"
note "Integrated mode: client-supplied forwarding headers are replaced or removed by Caddy"
https_get "$SCR/server-ca.pem" /whoami "${SPOOF[@]}" > "$SCR/whoami-integrated.txt" 2>&1
step check_whoami "$SCR/whoami-integrated.txt"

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
step "=137" ctlf kill:finalize-before-marker resolve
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
# release's database container (official image in candidate mode); it is restored with the same
# steps aegisctl's recover uses (new database, revoked PUBLIC access, pg_restore --exit-on-error,
# recovery attestation) into the database container that runs now (the candidate in candidate
# mode) and must pass the recovery gate (data, ACLs, migration integrity) under that image.
XDB=zz_xrestore
CAPTURE_IMG=${CAPTURE_DB#* }; RESTORE_DB=$(db_container); RESTORE_IMG=${RESTORE_DB#* }
note "capture image: $CAPTURE_IMG; restore image: $RESTORE_IMG (product $OFFICIAL_DB_ID, fixtures $FIX_DB_ID)"
step bash -c "[ '$CAPTURE_IMG' = '$OFFICIAL_DB_ID' ] && [ '$RESTORE_IMG' = '$FIX_DB_ID' ] && echo 'captured under the product database image, restored under the fixtures database image'"
[ "$CANDIDATE" = 1 ] && step bash -c "[ '$CAPTURE_IMG' != '$RESTORE_IMG' ] && echo 'official-origin backup, candidate restore image'"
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
DBPIN=$(cat "$REL/fdbpin/DB_IMAGE_ID"); note "fdbpin database image: $DBPIN"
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
[ "$CANDIDATE" = 1 ] && note "Candidate mode: this was the rollback from the PostgreSQL candidate to the official image"
step storage_compare "$SCR/storage-official.txt"
step storage_verify
note "Back to the fixtures' database pin; the data stays"
step ctl update fpartialfix
step db_container
step svc_image db "$FIX_DB_ID"
step psql_q "select count(*) as kept_write from aegis.fx_core_item where name = 'written-after-start-68'"
step storage_compare "$SCR/storage-official.txt"
step storage_verify
step psql_q "delete from aegis.fx_core_item where name = 'written-after-start-68'"

section 70-relay-mode
note "Relay: installer-generated operator-proxy client CA; the operator's proxy is the public endpoint"
step svc_image proxy "$FIX_PROXY_ID"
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
step check_whoami "$SCR/whoami-relay.txt"
note "Denied in the TLS handshake: no client certificate, or one from an untrusted CA"
step '!0' https_get "$SCR/server-ca.pem" /readyz
step '!0' https_get "$SCR/server-ca.pem" /readyz --cert "$SCR/rogue.pem" --key "$SCR/rogue.key"
note "Even the trusted client cannot inject forwarding headers, and a foreign Host is rejected"
https_get "$SCR/server-ca.pem" /whoami --cert "$FIX/operator-client.pem" --key "$FIX/operator-client.key" "${SPOOF[@]}" > "$SCR/whoami-trusted.txt" 2>&1
step check_whoami "$SCR/whoami-trusted.txt"
step "=22" https_get "$SCR/server-ca.pem" /readyz --cert "$FIX/operator-client.pem" --key "$FIX/operator-client.key" -H 'Host: evil.test'
egress_checks app
step docker rm -f "$OPERATOR"
note "Refused configuration: relay mode with another certificate source"
set_config AEGIS_TLS_MODE internal
step "=5" ctl start
set_config AEGIS_TLS_MODE files

section 75-internal-ca
set_config AEGIS_PROXY_MODE integrated; set_config AEGIS_TLS_MODE internal
step ctl start
step svc_image proxy "$FIX_PROXY_ID"
for _ in $(seq 1 20); do docker exec "$PROJECT-proxy-1" cat /data/caddy/pki/authorities/local/root.crt > "$SCR/caddy-root.pem" 2>/dev/null && [ -s "$SCR/caddy-root.pem" ] && break; sleep 1; done
step openssl x509 -in "$SCR/caddy-root.pem" -noout -subject
step https_get "$SCR/caddy-root.pem" /readyz
step '!0' https_get "$SCR/server-ca.pem" /readyz

section 80-acme-local-ca
note "Each mode names exactly one certificate source (offline caddy adapt of the shipped configuration)"
for mode in files internal acme acme-private; do
  docker run --rm --network none -e AEGIS_SITE=aegis.test -e AEGIS_PROXY_MODE=integrated -e AEGIS_TLS_MODE=$mode \
    -e AEGIS_ACME_DIRECTORY=https://acme.test:9000/acme/local/directory -e AEGIS_ACME_EMAIL=ops@aegis.test \
    -v "$H/releases/$(cur release)/bundle/caddy:/etc/caddy:ro" "$PROXY_IMAGE" caddy adapt --config /etc/caddy/Caddyfile > "$SCR/adapt-$mode.json" 2>"$SCR/adapt-$mode.err"
  step python3 -c "import json,sys;d=json.load(open('$SCR/adapt-$mode.json'));t=d.get('apps',{}).get('tls',{});pol=t.get('automation',{}).get('policies',[]);iss=[i for p in pol for i in p.get('issuers',[])];files=bool(t.get('certificates',{}).get('load_files'));print('$mode','load_files' if files else '',[{k:v for k,v in i.items() if k in ('module','ca','email','trusted_roots_pem_files')} for i in iss]);n=len(iss)+int(files);sys.exit(0 if n==1 else 1)"
done
note "F-018 (GHSA-mgcc-cww5-fp2q): go-jose v3 parses client-supplied JWKs only in Caddy's ACME server (acme_server handler, smallstep acme/api); no shipped mode configures it"
docker run --rm --network none -e AEGIS_SITE=aegis.test -e AEGIS_PROXY_MODE=relay -e AEGIS_TLS_MODE=files \
  -v "$H/releases/$(cur release)/bundle/caddy:/etc/caddy:ro" "$PROXY_IMAGE" caddy adapt --config /etc/caddy/Caddyfile > "$SCR/adapt-relay-files.json" 2>"$SCR/adapt-relay.err"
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
step svc_image proxy "$FIX_PROXY_ID"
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
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORT6" --ipv6 --https-bind6 ::1 --project "$PROJECT6"
cp "$SCR/server.pem" "$H6/certs/cert.pem"; cp "$SCR/server.key" "$H6/certs/key.pem"; chown 10002:10002 "$H6/certs/key.pem"; chmod 0400 "$H6/certs/key.pem"
sed -i "s/^AEGIS_IPV6=1/AEGIS_IPV6=1\nAEGIS_IPV6_BACKEND=fd00:ae91:${RUN_ID:0:4}:1::\/64\nAEGIS_IPV6_EDGE=fd00:ae91:${RUN_ID:0:4}:2::\/64\nAEGIS_IPV6_INGRESS=fd00:ae91:${RUN_ID:0:4}:3::\/64/" "$H6/config/aegis.env"
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" release-add "$REL/f1"
step python3 "$WORK/bootstrap/aegisctl" --home "$H6" install f1
note "A new data directory initialised by the fixtures' PostgreSQL image (in candidate mode: the candidate, as 999:999)"
step svc_image db "$FIX_DB_ID" "$PROJECT6"; step svc_image proxy "$FIX_PROXY_ID" "$PROJECT6"
for n in backend edge ingress; do step docker network inspect "${PROJECT6}_$n" --format "$n internal={{.Internal}} ipv6={{.EnableIPv6}} {{range .IPAM.Config}}{{.Subnet}} {{end}}"; done
step curl -sS --fail-with-body --noproxy '*' -6 --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORT6:[::1]" -w ' http=%{http_code}\n' "https://aegis.test:$PORT6/items"
step curl -sS --fail-with-body --noproxy '*' -4 --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORT6:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$PORT6/readyz"
step docker inspect "$PROJECT6-app-1" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{$v.IPAddress}} {{$v.GlobalIPv6Address}}; {{end}}'
note "The app reaches the database over IPv6 on the internal network"
step DC "$H6" "$PROJECT6" f1 aegis exec -T app python3 -c "import socket;a=[i[4][0] for i in socket.getaddrinfo('db',5432,socket.AF_INET6)];print(a);s=socket.create_connection((a[0],5432),timeout=5);print('connected over IPv6')"
note "No IPv6 egress from the app"
step DC "$H6" "$PROJECT6" f1 aegis exec -T app python3 - app < "$HERE/route-check.py"
step '!0' DC "$H6" "$PROJECT6" f1 aegis exec -T app python3 -c "import socket;socket.create_connection(('2606:4700:4700::1111',443),timeout=5)"
step inspect_containers "$PROJECT6"
step DC "$H6" "$PROJECT6" f1 aegis down -v
fi

if [ "${AEGIS_TEST_SCAN:-1}" = 1 ]; then
section 90-sbom-and-scan
note "Per-image, per-architecture SBOM and scan of every deployed image (F-017): app, PostgreSQL, Caddy, BusyBox"
[ "$CANDIDATE" = 1 ] && note "Candidate mode: PostgreSQL and Caddy are the candidates, gated under their own artifacts; the official images are scanned for comparison only"
PLATFORM=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
BASE_REF=$(sed -n 's/^ARG BASE=//p' "$REPO/deploy/image/Dockerfile")
APP_ARTIFACT="aegis-app/base=$BASE_REF;libpq5=$(cat "$REPO/deploy/image/libpq5.version")"
DISP="$REPO/deploy/security/vulnerability-dispositions.json"
scan_image(){ # scan_image <label> <image> <artifact> [<base SBOM>]: SBOM, raw scan, scoped gate (GATE_WANT)
  local label=$1 image=$2 artifact=$3 base=${4:-}
  note "$label: $artifact on $PLATFORM"
  case "$image" in
    archive:*) # the exact signed archive a release carries (DEC-055): scanned bytes = packed bytes
      step cp "${image#archive:}" "$SCR/$label.tar"; step sha256sum "$SCR/$label.tar" ;;
    *) step docker image inspect "$image" --format "id={{.Id}} platform={{.Os}}/{{.Architecture}} repodigests={{json .RepoDigests}}"
       step docker save -o "$SCR/$label.tar" "$image" ;;
  esac
  step docker run --rm --network none -v "$SCR:/work" "$SYFT_IMAGE" \
       "docker-archive:/work/$label.tar" -o "cyclonedx-json=/work/$label.cdx.json" -o "syft-table=/work/$label.syft.txt"
  step timeout 900 docker run --rm -v "$SCR:/work" "$GRYPE_IMAGE" "sbom:/work/$label.cdx.json" -o json --file "/work/$label.grype.json"
  cp "$SCR/$label.cdx.json" "$SCR/$label.syft.txt" "$SCR/$label.grype.json" "$LOGS/" 2>/dev/null
  step sha256sum "$LOGS/$label.cdx.json" "$LOGS/$label.grype.json"
  step python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(len(d['matches']),'matches in the raw report')" "$SCR/$label.grype.json"
  step "${GATE_WANT:-=0}" python3 "$REPO/deploy/security/check-scan.py" "$SCR/$label.grype.json" "$DISP" "$artifact" "$PLATFORM" "$VARIANT" ${base:+"$base"}
}
note "Pinned base image of the app (its SBOM decides which app components are inherited)"
step docker pull -q "$BASE_REF"
step docker image inspect "$BASE_REF" --format "id={{.Id}} platform={{.Os}}/{{.Architecture}}"
step docker save -o "$SCR/base-image.tar" "$BASE_REF"
step docker run --rm --network none -v "$SCR:/work" "$SYFT_IMAGE" "docker-archive:/work/base-image.tar" -o "cyclonedx-json=/work/base-image.cdx.json"
cp "$SCR/base-image.cdx.json" "$LOGS/" 2>/dev/null
scan_image app-image "$APP_TAG" "$APP_ARTIFACT" "$SCR/base-image.cdx.json"
for svc in db proxy proxy-init; do
  ref=$(python3 -c "import re,sys;t=open(sys.argv[1]).read();s=t[t.index('  '+sys.argv[2]+':\n'):];print(re.search(r'image: (\S+@sha256:[0-9a-f]{64})',s).group(1))" "$REPO/deploy/bundle/compose.yaml" "$svc")
  if [ "$CANDIDATE" = 1 ] && [ "$svc" != proxy-init ]; then
    GATE_WANT='~' scan_image "image-${svc}-official" "$ref" "$ref"
    note "$svc candidate: every fixture release signs the candidate image; the scan reads f1's signed archive"
    step python3 - "$REL" "$svc" "$([ "$svc" = db ] && echo "$CAND_DB_IMAGE" || echo "$CAND_PROXY_IMAGE")" <<'PY'
import hashlib, json, pathlib, sys
rel, role, cand = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
seen = set()
for m in sorted(rel.glob("*/release.json")):
    e = json.load(open(m)).get("services", {}).get(role)
    if e is None or m.parent.name == "fdbpin" and role == "db":
        continue
    digest = hashlib.sha256((m.parent / e["archive"]).read_bytes()).hexdigest()
    assert e["id"] == cand and digest == e["sha256"], (m, e["id"], cand, digest)
    seen.add((e["id"], e["sha256"], e["platform"]))
# docker save is not byte-reproducible, so each release has its own archive bytes; all of them
# must carry the one candidate image (same id), each verified against its own signed digest.
print(role, "candidate image in every fixture release:", sorted({i for i, _, _ in seen}), "platforms:", sorted({p for _, _, p in seen}))
print(role, "archive digests (each equal to its signed digest):", sorted(d for _, d, _ in seen))
print(role, "scanned archive: f1", json.load(open(rel / "f1/release.json"))["services"][role]["sha256"])
sys.exit(0 if len({i for i, _, _ in seen}) == 1 and len({p for _, _, p in seen}) == 1 else 1)
PY
    case $svc in db) scan_image image-db "archive:$REL/f1/images/db.tar" "$CAND_DB_ARTIFACT" ;; proxy) scan_image image-proxy "archive:$REL/f1/images/proxy.tar" "$CAND_PROXY_ARTIFACT" ;; esac
    note "$svc: the candidate has no Critical/High finding that the official image lacks (findings carried over at an upgraded version are listed)"
    step python3 "$CANDIDATES/compare.py" "$SCR/image-${svc}-official" "$SCR/image-${svc}"
  else
    scan_image "image-${svc}" "$ref" "$ref"
  fi
done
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
if [ "$CANDIDATE" = 1 ]; then
  note "Candidate scope: the same refusals for a candidate disposition"
  mutate_disp aegis-candidate/postgres@ "$SCR/cdisp"
  for v in version artifact platform; do
    step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/image-db.grype.json" "$SCR/cdisp-$v.json" "$CAND_DB_ARTIFACT" "$PLATFORM" system
    step expect_in_log "without in-scope disposition: 1;"
  done
  note "Candidate scope: official-image dispositions do not cover the candidates"
  python3 -c "import json,sys;d=json.load(open(sys.argv[1]));d['dispositions']=[e for e in d['dispositions'] if not e['artifact'].startswith('aegis-candidate/')];json.dump(d,open(sys.argv[2],'w'))" "$DISP" "$SCR/disp-official-only.json"
  step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/image-db.grype.json" "$SCR/disp-official-only.json" "$CAND_DB_ARTIFACT" "$PLATFORM" system
  step expect_in_log "out of scope: .* artifact=postgres:18-trixie@sha256:"
  step "=1" python3 "$REPO/deploy/security/check-scan.py" "$SCR/image-proxy.grype.json" "$SCR/disp-official-only.json" "$CAND_PROXY_ARTIFACT" "$PLATFORM" system
  step expect_in_log "out of scope: .* artifact=caddy:2@sha256:"
fi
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

if [ "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["format"])' "$REL/f1/release.json" 2>/dev/null)" = aegis-release/2 ]; then
section 95-multi-image-release-offline
# DEC-055: a signed aegis-release/2 release carries the application, PostgreSQL, Caddy and
# proxy-init images as archives. On a host with NO images at all and no registry access, defective
# copies are refused before anything is loaded; the genuine release is then added and installed.
HO="$WORK/home-offline"; PROJECTO="${PROJECT}off"
cto(){ python3 "$WORK/bootstrap-offline/aegisctl" --home "$HO" "$@"; }
no_images(){ local n; n=$(docker images -aq | wc -l); echo "images on this host: $n"; [ "$n" = 0 ]; }
note "f1 is a format aegis-release/2 release; its signed service entries:"
step python3 -c "import json;m=json.load(open('$REL/f1/release.json'));print(m['format'], m['image']['platform']);[print(r, e['archive'], e['platform'], e['id'], e['sha256'], e['ref']) for r, e in sorted(m['services'].items())]"
note "Defective copies of f1 (hard links; re-signed with the test key where marked)"
OTHER_ARCH=amd64; [ "$(docker version --format '{{.Server.Arch}}')" = amd64 ] && OTHER_ARCH=arm64
CRAFT=(python3 "$HERE/craft-release.py" "$REL/f1")
step "${CRAFT[@]}" "$SCR/neg-missing" "$SCR/release-key" missing-archive db
step "${CRAFT[@]}" "$SCR/neg-corrupt" "$SCR/release-key" corrupt-archive proxy-init
step "${CRAFT[@]}" "$SCR/neg-swapped" "$SCR/release-key" swap-archives db proxy
step "${CRAFT[@]}" "$SCR/neg-archive-role" "$SCR/release-key" archive-role db proxy
step "${CRAFT[@]}" "$SCR/neg-drop-role" "$SCR/release-key" drop-role proxy-init
step "${CRAFT[@]}" "$SCR/neg-extra-role" "$SCR/release-key" extra-role cache
step "${CRAFT[@]}" "$SCR/neg-bundle-var" "$SCR/release-key" bundle-var db AEGIS_PROXY_IMAGE
step "${CRAFT[@]}" "$SCR/neg-signed-platform" "$SCR/release-key" signed-platform proxy "linux/$OTHER_ARCH"
step "${CRAFT[@]}" "$SCR/neg-foreign-platform" "$SCR/release-key" foreign-platform proxy-init "linux/$OTHER_ARCH"
note "Remove every deployment and every image from this disposable host"
step D "$(cur release)" "$(cur db)" --profile jobs down -v --remove-orphans
step '~' DC "$WORK/home6" "$PROJECT6" f1 aegis down -v --remove-orphans
step '~' docker rm -f "$OPERATOR" "$ACMECA" "$PROJECT-holder"
step bash -c "ids=\$(docker ps -aq); [ -z \"\$ids\" ] || docker rm -f \$ids; ids=\$(docker images -aq | sort -u); [ -z \"\$ids\" ] || docker rmi -f \$ids >/dev/null; docker image prune -af >/dev/null; docker images -a"
step no_images
note "No registry: Docker Hub names resolve to an unreachable address for the rest of this section"
cp -p /etc/hosts "$SCR/hosts.orig"
printf '%s\n' '# aegis-test: no registry' '127.0.0.9 registry-1.docker.io auth.docker.io index.docker.io docker.io production.cloudflare.docker.com' >> /etc/hosts
PI_REF=$(sed -n '/^  proxy-init:/,/^  [a-z]/s/^    image: //p' "$REPO/deploy/bundle/compose.yaml")
# The block only holds if the daemon resolves the registry itself (no daemon proxy), and a pull
# must fail because the registry is unreachable, not for any other reason (e.g. rate limiting).
blocked_pull(){ local out rc; out=$(timeout 120 docker pull "$PI_REF" 2>&1); rc=$?; echo "$out"
  [ "$rc" -ne 0 ] && echo "$out" | grep -qE '127\.0\.0\.9|connection refused|no such host|dial tcp' && echo "pull failed: registry unreachable"; }
step bash -c "p=\$(docker info --format '{{.HTTPProxy}}{{.HTTPSProxy}}'); echo \"daemon proxy: \${p:-none}\"; [ -z \"\$p\" ]"
step blocked_pull
step no_images
note "Bootstrap from the f1 release: verify the signed manifest and bundle digest, extract aegisctl"
step ssh-keygen -Y verify -f "$SCR/allowed_signers" -I aegis-release -n aegis-release -s "$REL/f1/release.json.sig" < "$REL/f1/release.json"
mkdir -p "$WORK/bootstrap-offline"
step python3 -c "import hashlib,json,sys;m=json.load(open('$REL/f1/release.json'));d=hashlib.sha256(open('$REL/f1/bundle.tar','rb').read()).hexdigest();print(d);sys.exit(0 if d==m['bundle']['sha256'] else 1)"
step tar -xf "$REL/f1/bundle.tar" -C "$WORK/bootstrap-offline" aegisctl
step cto init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORT" --project "$PROJECTO"
cp "$SCR/server.pem" "$HO/certs/cert.pem"; cp "$SCR/server.key" "$HO/certs/key.pem"; chown 10002:10002 "$HO/certs/key.pem"; chmod 0400 "$HO/certs/key.pem"
note "Refused before loading: missing, corrupted, swapped, wrong-platform archives and wrong role bindings"
neg(){ step "=5" cto release-add "$SCR/neg-$1"; step expect_in_log "$2"; step no_images
  step bash -c "! ls -d '$HO'/releases/.add.* '$HO/releases/f1' 2>/dev/null && echo 'nothing staged or registered'"; }
neg missing "images/db.tar is required"
neg corrupt "proxy-init image archive does not match the signed digest"
neg swapped "db image archive does not match the signed digest"
neg archive-role "release manifest entry for service db is malformed"
neg drop-role "release manifest service roles \['db', 'proxy'\] differ from the required"
neg extra-role "release manifest service roles \['cache', 'db', 'proxy', 'proxy-init'\] differ"
neg bundle-var "release bundle service db does not take the signed db image"
neg signed-platform "service proxy image is for linux/$OTHER_ARCH, this host runs"
neg foreign-platform "proxy-init image archive is for linux/$OTHER_ARCH, this host runs"
step bash -c "[ \"\$(grep -vE '^(--- |found: |missing: )' '$LOG' | grep -c 'loading them')\" = 0 ] && echo 'no refused release reached docker load'"
note "Accepted: the genuine release is verified as a whole, then all four archives are loaded"
step cto release-add "$REL/f1"
step expect_in_log "staged image archives verified \(app, db, proxy, proxy-init\); loading them"
step python3 -c "import json;l=json.load(open('$HO/releases/f1/local.json'));m=json.load(open('$REL/f1/release.json'));print(l);import sys;sys.exit(0 if l['image_id'] in m['image']['ids'] and all(l['services'][r] in e['ids'] for r, e in m['services'].items()) else 1)"
step bash -c "! test -e '$HO/releases/f1/images' && echo 'archives removed after loading'"
step cto install f1
step https_get "$SCR/server-ca.pem" /readyz
step svc_image db "$FIX_DB_ID" "$PROJECTO"; step svc_image proxy "$FIX_PROXY_ID" "$PROJECTO"
step bash -c "c=\$(docker ps -aq --filter 'label=com.docker.compose.project=$PROJECTO' --filter 'label=com.docker.compose.service=proxy-init'); [ -n \"\$c\" ] && docker inspect \$c --format '{{.Image}} {{.State.Status}} exit={{.State.ExitCode}}' && [ \"\$(docker inspect \$c --format '{{.Image}}')\" = \"\$(python3 -c 'import json;print(json.load(open(\"$HO/releases/f1/local.json\"))[\"services\"][\"proxy-init\"])')\" ]"
step cto status
step bash -c "docker images --format '{{.ID}} {{.Repository}}:{{.Tag}}' --no-trunc"
step blocked_pull
cp -p "$SCR/hosts.orig" /etc/hosts
step DC "$HO" "$PROJECTO" f1 aegis --profile jobs down -v --remove-orphans
unset -f cto no_images neg blocked_pull
fi

section 99-teardown
step '~' docker rm -f "$OPERATOR" "$ACMECA" "$PROJECT-holder"
step D "$(cur release)" "$(cur db)" --profile jobs down -v --remove-orphans
step '~' DC "$WORK/home6" "$PROJECT6" f1 aegis down -v --remove-orphans
step docker ps -aq --filter "label=com.docker.compose.project=$PROJECT"
step docker volume ls -q --filter "label=com.docker.compose.project=$PROJECT"
for f in "$LOGS"/[0-9][0-9]-*.log; do
  printf '%-36s ok=%-4s mismatch=%-3s info=%s\n' "$(basename "$f" .log)" "$(grep -c '^--- exit=.* ok$' "$f")" "$(grep -c '^--- exit=.* MISMATCH$' "$f")" "$(grep -c '^--- exit=.* info$' "$f")"
done > "$LOGS/summary.txt"
cat "$LOGS/summary.txt"
echo "done: logs in $LOGS"
if [ -s "$LOGS/expectations.txt" ]; then echo "EXPECTATION MISMATCHES:"; cat "$LOGS/expectations.txt"; exit 1; fi
echo "all checked steps matched their expected exit status"
