#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT DESIGN PROBE RUNNER - not product tooling (COORD-20261214-PO-007/-008).
# Usage: AEGIS_PROBE_DISPOSABLE=1 probe.sh <evidence-dir> <new-scratch-dir> <new-log-dir>
#   AEGIS_PROBE_PSYCOPG=system (default; needs the Debian archive) or binary (offline debugging only)
# Requires: docker engine + compose, pip (to fetch hash-locked wheels), openssl, curl, python3.
# Synthetic data, synthetic CAs and a local ACME fixture only. No public ACME call. Runs only on a
# disposable Docker host and reuses the WP-001 fail-closed preflight (generated, unchoosable
# project name; refusal on failed inventory; per-run scratch). Teardown removes only this run's
# project, fixture container and image tag.
set -u
EV0=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=../wp-001-evidence/replay-lib.sh
. "$EV0/../wp-001-evidence/replay-lib.sh" || { echo "REFUSED: cannot load replay-lib.sh" >&2; exit 64; }
[ "$#" -eq 3 ] || refuse "usage: AEGIS_PROBE_DISPOSABLE=1 $0 <evidence-dir> <scratch-dir> <log-dir>"
[ "${AEGIS_PROBE_DISPOSABLE:-}" = "1" ] || refuse "set AEGIS_PROBE_DISPOSABLE=1 to confirm this Docker host is disposable"
[ -z "${AEGIS_PROBE_PROJECT+x}" ] || refuse "AEGIS_PROBE_PROJECT is not supported"
[ -z "${COMPOSE_PROJECT_NAME+x}" ] || refuse "unset COMPOSE_PROJECT_NAME"
VARIANT=${AEGIS_PROBE_PSYCOPG:-system}
case "$VARIANT" in system|binary) ;; *) refuse "AEGIS_PROBE_PSYCOPG must be system or binary" ;; esac
EV=$(cd "$1" && pwd -P) || refuse "evidence dir not found: $1"
REPO_ROOT=$(git -C "$EV" rev-parse --show-toplevel 2>/dev/null) || refuse "evidence dir is not inside a git checkout"
SCR=$(check_out_dir "$2" "$REPO_ROOT") || exit 64
LOGS=$(check_out_dir "$3" "$REPO_ROOT") || exit 64
[ "$SCR" != "$LOGS" ] || refuse "scratch and log dirs must differ"
for tool in docker python3 pip openssl curl timeout od; do command -v "$tool" >/dev/null 2>&1 || refuse "required tool not found: $tool"; done
docker info --format '{{.ServerVersion}}' >/dev/null 2>&1 || refuse "Docker daemon not reachable"
docker compose version >/dev/null 2>&1 || refuse "docker compose plugin not available"
PROJECT=$(new_project_name) || refuse "cannot generate a project name"
check_project_unused "$PROJECT"
mkdir -p "$SCR" "$LOGS"
echo "Compose project for this run: $PROJECT"

BASE_IMAGE=python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
CADDY_IMAGE=caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7
NGINX_IMAGE=nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de
SYFT_IMAGE=anchore/syft@sha256:e97e20b6e6d1699c60296b66ab337941724f9bd06ac279d893eda89601fc4b2a
GRYPE_IMAGE=anchore/grype@sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c
APP_IMAGE="aegisprobe-app:$PROJECT"; export APP_IMAGE
OPERATOR_PROXY="$PROJECT-operator-proxy"
ST="$SCR/stack"; SEC="$SCR/secrets"; CERTS="$SCR/certs"; FIX="$SCR/operator-fixture"; REC="$SCR/records"
export SECRETS_DIR="$SEC" AEGIS_CERT_DIR="$CERTS" AEGIS_SITE=aegis.test AEGIS_ALLOWED_HOSTS=aegis.test
export AEGIS_HTTPS_PORT=${AEGIS_HTTPS_PORT:-8443} AEGIS_DB_NAME=aegis AEGIS_PROXY_MODE=integrated
OPERATOR_PORT=9443
LOG=/dev/null
section(){ LOG="$LOGS/$1.log"; : > "$LOG"; echo "### $1 — started $(date -u +%FT%TZ)" | tee -a "$LOG"; }
# step [=N | !0 | ~] cmd...: run cmd, log it and compare its exit status with the expectation
# (default =0; !0 = any failure; ~ = informational, not checked). Mismatches are collected in
# $LOGS/expectations.txt and make the run exit 1.
step(){ local want="=0" t rc v; case "$1" in =*|'!0'|'~') want=$1; shift ;; esac
  t=$(date -u +%FT%TZ); echo "--- [$t] \$ $*" >> "$LOG"; "$@" >> "$LOG" 2>&1; rc=$?
  case "$want" in '~') v=info ;; '!0') [ "$rc" -ne 0 ] && v=ok || v=MISMATCH ;; *) [ "$rc" -eq "${want#=}" ] && v=ok || v=MISMATCH ;; esac
  echo "--- exit=$rc expected=$want $v" >> "$LOG"; echo "[$t] exit=$rc expected=$want $v :: $*"
  [ "$v" != MISMATCH ] || echo "$(basename "$LOG" .log): exit=$rc expected=$want :: $*" >> "$LOGS/expectations.txt"; return 0; }
note(){ echo "# $*" | tee -a "$LOG"; }
C(){ docker compose -p "$PROJECT" --project-directory "$ST" -f "$ST/compose.yaml" "$@"; }
CA(){ C -f "$ST/compose.acme-fixture.yaml" "$@"; }
psql_q(){ C exec -T db psql -X -v ON_ERROR_STOP=1 -U aegis_bootstrap -d "${2:-aegis}" -Atc "$1"; }
https_get(){ # https_get <ca-file> <path> [curl args...]: request through the published proxy port
  local ca=$1 p=$2; shift 2
  curl -sS --fail-with-body --noproxy '*' --cacert "$ca" --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" -o - -w ' http=%{http_code}\n' "$@" "https://aegis.test:$AEGIS_HTTPS_PORT$p"; }
client_get(){ # client_get <release> <db> <path>: Django test client in a one-off app container
  C run --rm -T --no-deps -e PROBE_RELEASE="$1" -e AEGIS_DB_NAME="$2" -e DJANGO_SETTINGS_MODULE=deployprobe.settings app \
    python -c "import django;django.setup();from django.test import Client;r=Client(HTTP_HOST='aegis.test').get('$3');print(r.status_code, r.content.decode());raise SystemExit(0 if r.status_code == 200 else 1)"; }
app_manage(){ # app_manage <release> <db> <manage.py args...>: runtime role
  local rel=$1 db=$2; shift 2; C run --rm -T --no-deps -e PROBE_RELEASE="$rel" -e AEGIS_DB_NAME="$db" app python manage.py "$@"; }
migrate_job(){ # migrate_job <release> <db>: the one-shot locked migration job (migrator role)
  C run --rm -T -e PROBE_RELEASE="$1" -e AEGIS_DB_NAME="$2" migrate; }
SPOOF=(-H 'X-Forwarded-For: 203.0.113.66' -H 'X-Forwarded-Proto: http' -H 'X-Forwarded-Host: evil.test'
       -H 'Forwarded: for=203.0.113.66;proto=http;host=evil.test' -H 'X-Real-IP: 203.0.113.66' -H 'X-Forwarded-Port: 80')
check_whoami(){ # check_whoami <file>: the app must see only values set by the AEGIS proxy
  python3 - "$1" <<'PY'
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
# --- Installer-side update record and recovery (F-014). The record is owned by the installer
# (host file, mode 0600, digest kept beside it) and bound to installation, database, update,
# previous and target artifacts, migration integrity and the verified backup.
capture_update(){ # capture_update <previous-release> <target-release> <db> <name>
  local prev=$1 tgt=$2 db=$3 name=$4 uid
  note "Capture update record '$name' ($prev -> $tgt on $db): stop writers, mark, record state, back up"
  step C --profile caddy stop app
  step psql_q "select count(*) as runtime_sessions from pg_stat_activity where usename = 'aegis_app'" "$db"
  psql_q "select count(*) from pg_stat_activity where usename = 'aegis_app'" "$db" > "$REC/$name.sessions" 2>&1
  uid=$(python3 -c 'import uuid;print(uuid.uuid4())')
  step psql_q "INSERT INTO aegis_ops.update_marker (update_id) VALUES ('$uid')" "$db"
  app_manage "$prev" "$db" schema_state > "$REC/$name.state.json" 2>"$REC/$name.state.err"; echo "schema_state exit=$?" | tee -a "$LOG"
  app_manage "$prev" "$db" schema_state --artifact > "$REC/$name.prev.json" 2>>"$REC/$name.state.err"
  app_manage "$tgt" "$db" schema_state --artifact > "$REC/$name.tgt.json" 2>>"$REC/$name.state.err"
  C exec -T db pg_dump -U aegis_bootstrap -d "$db" -Fc > "$REC/$name.dump"; echo "pg_dump exit=$?" | tee -a "$LOG"
  C exec -T db pg_restore -l < "$REC/$name.dump" | grep -v '^;' > "$REC/$name.toc"
  step python3 - "$REC" "$name" "$uid" "$db" "$(docker image inspect "$APP_IMAGE" --format '{{.Id}}')" <<'PY'
import hashlib, json, os, sys
rec, name, uid, db, image = sys.argv[1:]
p = lambda ext: os.path.join(rec, f"{name}.{ext}")
st, prev, tgt = (json.load(open(p(x))) for x in ("state.json", "prev.json", "tgt.json"))
dump = open(p("dump"), "rb").read()
ident = st["identity"]
assert ident["database"] == db and ident["update_id"] == uid, "state was not read from the marked database"
record = {"format": "aegis-update-record/1", "update_id": uid, "installation_id": ident["installation_id"],
          "database": {"name": ident["database"], "oid": ident["database_oid"], "schema": ident["schema"]},
          "previous": {**prev, "image_id": image}, "target": {**tgt, "image_id": image},
          "state": {k: st[k] for k in ("applied", "integrity", "tables", "data")},
          "consistency": {"writers_stopped": True, "runtime_sessions": int(open(p("sessions")).read().strip())},
          "backup": {"file": f"{name}.dump", "bytes": len(dump), "sha256": hashlib.sha256(dump).hexdigest(),
                     "toc_sha256": hashlib.sha256(open(p("toc"), "rb").read()).hexdigest()}}
raw = json.dumps(record, indent=1, sort_keys=True).encode()
fd = os.open(p("record.json"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600); os.write(fd, raw); os.close(fd)
open(p("record.sha256"), "w").write(hashlib.sha256(raw).hexdigest() + "\n")
print(json.dumps({k: record[k] for k in ("update_id", "installation_id", "database", "consistency", "backup")}))
print("previous", prev["release"], len(prev["migrations"]), "migrations; target", tgt["release"], len(tgt["migrations"]), "migrations")
print("record sha256", hashlib.sha256(raw).hexdigest())
PY
}
gate(){ # gate <update|recovery> <release> <db> <name> [record-file] [digest]: release gate
  local rec=${5:-$REC/$4.record.json} sha=${6:-$(cat "$REC/$4.record.sha256" 2>/dev/null)}
  docker compose -p "$PROJECT" --project-directory "$ST" -f "$ST/compose.yaml" run --rm -T --no-deps \
    -e PROBE_RELEASE="$2" -e AEGIS_DB_NAME="$3" app python manage.py release_gate --mode "$1" --record-sha256 "${sha:-none}" < "$rec"; }
verify_backup(){ # verify_backup <name>: dump digest and catalogue match the installer's record
  python3 - "$REC" "$1" <<'PY'
import hashlib, json, os, sys
rec, name = sys.argv[1:]
r = open(os.path.join(rec, f"{name}.record.json"), "rb").read()
if hashlib.sha256(r).hexdigest() != open(os.path.join(rec, f"{name}.record.sha256")).read().strip():
    sys.exit("REFUSED: update record digest mismatch")
b = json.loads(r)["backup"]
d = open(os.path.join(rec, b["file"]), "rb").read()
if len(d) != b["bytes"] or hashlib.sha256(d).hexdigest() != b["sha256"]:
    sys.exit("REFUSED: backup file does not match the recorded digest")
print("backup verified", b["file"], b["sha256"])
PY
}
restore_to(){ # restore_to <name> <new-db>: verified backup into a new database plus recovery attestation
  local name=$1 db=$2 uid sha
  verify_backup "$name" || return 1
  [ -z "$(psql_q "select 1 from pg_database where datname = '$db'")" ] || { echo "REFUSED: $db exists"; return 1; }
  psql_q "CREATE DATABASE $db" && psql_q "REVOKE ALL ON DATABASE $db FROM PUBLIC" &&
  psql_q "GRANT CONNECT ON DATABASE $db TO aegis_migrator, aegis_app" && psql_q "REVOKE ALL ON SCHEMA public FROM PUBLIC" "$db" || return 1
  C exec -T db pg_restore -U aegis_bootstrap -d "$db" --exit-on-error < "$REC/$name.dump" || return 1
  [ "$(C exec -T db pg_restore -l < "$REC/$name.dump" | grep -v '^;' | sha256sum | cut -d' ' -f1)" = \
    "$(python3 -c "import json;print(json.load(open('$REC/$name.record.json'))['backup']['toc_sha256'])")" ] || { echo "REFUSED: catalogue changed"; return 1; }
  uid=$(python3 -c "import json;print(json.load(open('$REC/$name.record.json'))['update_id'])")
  sha=$(python3 -c "import json;print(json.load(open('$REC/$name.record.json'))['backup']['sha256'])")
  psql_q "INSERT INTO aegis_ops.recovery (update_id, dump_sha256) VALUES ('$uid', '$sha')" "$db"
}
last_rc(){ grep -o '^--- exit=[0-9]*' "$LOG" | tail -1 | cut -d= -f2; }
fresh_restore(){ # fresh_restore <name> <new-db> <previous-release>: restore, recovery gate, then cutover
  note "Fresh restore of '$1' into $2: verify backup, restore, attest, recovery gate BEFORE cutover"
  step restore_to "$1" "$2"
  step gate recovery "$3" "$2" "$1"
  if [ "$(last_rc)" = 0 ]; then
    note "Recovery gate allowed cutover to $2"
    export AEGIS_DB_NAME=$2 PROBE_RELEASE=$3
    step C --profile caddy up -d --wait
  else
    note "Recovery gate refused; no cutover"
  fi
}
published(){ C port "$1" "$2" 2>/dev/null | grep -qE ':[1-9][0-9]*$'; }  # true if a host port is bound
egress_checks(){ # egress_checks <service>: no default route, no external DNS, no outbound TCP
  step C exec -T "$1" python -c "r=[l.split()[1] for l in open('/proc/net/route').read().splitlines()[1:]];print('$1: default route present' if '00000000' in r else '$1: no default route');raise SystemExit(0 if '00000000' not in r else 1)"
  step '!0' C exec -T "$1" python -c "import socket;socket.getaddrinfo('pypi.org',443)"
  step '!0' C exec -T "$1" python -c "import socket;socket.create_connection(('1.1.1.1',443),timeout=5)"
}

section 00-environment
step git -C "$EV" rev-parse HEAD
step '~' git -C "$EV" status --porcelain
step uname -a
step docker version --format '{{.Server.Version}} / client {{.Client.Version}}'
step docker compose version
step openssl version
note "Psycopg variant: $VARIANT"
DB_IMAGE=postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328
BUSYBOX_IMAGE=busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec
for i in "$DB_IMAGE" "$CADDY_IMAGE" "$BASE_IMAGE" "$BUSYBOX_IMAGE" "$NGINX_IMAGE" "$SYFT_IMAGE" "$GRYPE_IMAGE"; do
  step bash -c "docker image inspect '$i' >/dev/null 2>&1 && echo 'present locally' || docker pull -q '$i'"
  step docker image inspect "$i" --format '{{index .RepoDigests 0}} {{.Os}}/{{.Architecture}} id={{.Id}}'
done

section 10-build
cp -r "$EV/probe-stack" "$ST"
CTX="$SCR/app-context"; cp -r "$EV/probe-app" "$CTX"; rm -rf "$CTX/wheels"
LOCK="$CTX/requirements.lock"; [ "$VARIANT" = system ] || LOCK="$CTX/requirements-binary.lock"
ARCH=$(uname -m)
step sha256sum "$CTX/requirements.lock" "$CTX/requirements-binary.lock"
step pip download --no-deps --only-binary=:all: --platform "manylinux_2_34_$ARCH" --platform "manylinux_2_28_$ARCH" \
     --platform "manylinux_2_17_$ARCH" --python-version 3.14 --require-hashes -r "$LOCK" -d "$CTX/wheels"
step ls "$CTX/wheels"
if [ "$VARIANT" = system ]; then
  LIBPQ5_VERSION=$(tr -d '[:space:]' < "$CTX/libpq5.version")
  note "System libpq: libpq5=$LIBPQ5_VERSION from the base image's Debian archive (APT verifies the signed release files)"
  step docker run --rm "$BASE_IMAGE" sh -c "apt-get update -qq && apt-cache policy libpq5 && apt-cache show 'libpq5=$LIBPQ5_VERSION' | grep -E '^(Package|Version|Source|Architecture|Depends|SHA256|Filename):'"
  note "Python install stage is offline (--no-index); network is used only by APT in the runtime stage"
  step docker build --build-arg PSYCOPG_VARIANT=system --build-arg "LIBPQ5_VERSION=$LIBPQ5_VERSION" -t "$APP_IMAGE" "$CTX"
else
  note "Binary variant: offline debugging build only, not F-013 evidence"
  step docker build --network none --build-arg PSYCOPG_VARIANT=binary -t "$APP_IMAGE" "$CTX"
fi
docker image inspect "$APP_IMAGE" >/dev/null 2>&1 || { echo "ABORT: app image was not built; see $LOGS/10-build.log" | tee -a "$LOG"; echo "10-build: image build failed" >> "$LOGS/expectations.txt"; exit 1; }
step docker image inspect "$APP_IMAGE" --format 'id={{.Id}} user={{.Config.User}} size={{.Size}} arch={{.Architecture}}'
step docker run --rm --network none "$APP_IMAGE" python -c "import django,psycopg,gunicorn,sys;print(sys.version.split()[0],django.__version__,psycopg.__version__,'impl='+psycopg.pq.__impl__,'libpq='+str(psycopg.pq.version()),gunicorn.__version__)"
note "Driver library: which libpq is loaded, its package, linked libraries and notice file"
step docker run --rm --network none "$APP_IMAGE" python -c "import ctypes.util,psycopg;print('find_library:',ctypes.util.find_library('pq'));print('psycopg-binary present:', __import__('importlib.util').util.find_spec('psycopg_binary') is not None)"
LIBPQ_WANT="=0"; [ "$VARIANT" = system ] || LIBPQ_WANT='!0'
step "$LIBPQ_WANT" docker run --rm --network none "$APP_IMAGE" sh -c 'dpkg-query -W -f "\${Package} \${Version} \${Architecture} source=\${source:Package}/\${source:Version}\n" libpq5 && dpkg -L libpq5 | grep "\.so" && for f in $(dpkg -L libpq5 | grep "libpq.so.5\."); do ldd "$f"; done && sha256sum /usr/share/doc/libpq5/copyright && grep -m3 -E "^(License|Copyright|Files)" /usr/share/doc/libpq5/copyright'
step "$LIBPQ_WANT" docker run --rm --network none "$APP_IMAGE" sh -c 'cat /usr/share/doc/libpq5/copyright'
note "Packages added to the base image by the runtime stage"
docker run --rm --network none "$BASE_IMAGE" dpkg-query -W -f '${Package} ${Version}\n' | sort > "$SCR/base.pkgs"
docker run --rm --network none "$APP_IMAGE" dpkg-query -W -f '${Package} ${Version}\n' | sort > "$SCR/app.pkgs"
step comm -13 "$SCR/base.pkgs" "$SCR/app.pkgs"
note "Explicit final-stage file list: build-only artifacts must be absent"
step docker run --rm --network none "$APP_IMAGE" sh -c 'ls -A /app; found=$(find / -xdev \( -name "*.whl" -o -name "requirements*.lock" -o -name "requirements*.in" -o -name Dockerfile -o -name libpq5.version -o -path /build -o -path /app/wheels -o -path "/opt/venv/bin/pip*" -o -path "/usr/local/bin/pip*" -o -path "/usr/local/lib/python3*/site-packages/pip" -o -path "/usr/local/lib/python3*/ensurepip" \) -print 2>/dev/null); if [ -n "$found" ]; then echo "FAIL build artifacts present:"; echo "$found"; exit 1; fi; echo "PASS no wheels, lock files, Dockerfile, /build or pip in the image"'

section 20-secrets-and-certs
mkdir -p "$SEC" "$CERTS" "$FIX" "$REC"; chmod 0700 "$SEC"
note "Per-principal credentials; the database receives only SCRAM-SHA-256 verifiers for the service roles"
python3 - "$SEC" <<'PY'
import base64, hashlib, hmac, os, secrets, sys
d = sys.argv[1]
def put(name, value):
    with open(os.path.join(d, name), "w") as f:
        f.write(value + "\n")
def scram(pw, iterations=4096):
    salt = os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, iterations)
    ck = hmac.new(salted, b"Client Key", "sha256").digest()
    sk = hmac.new(salted, b"Server Key", "sha256").digest()
    b = lambda x: base64.b64encode(x).decode()
    return f"SCRAM-SHA-256${iterations}:{b(salt)}${b(hashlib.sha256(ck).digest())}:{b(sk)}"
put("aegis_secret_key", secrets.token_urlsafe(64))
put("db_bootstrap_password", secrets.token_urlsafe(32))
for role in ("migrator", "app"):
    pw = secrets.token_urlsafe(32)
    put(f"db_{role}_password", pw)
    put(f"db_{role}_verifier", scram(pw))
PY
chown 10001:10001 "$SEC/aegis_secret_key" "$SEC/db_migrator_password" "$SEC/db_app_password"
chown 999:999 "$SEC/db_bootstrap_password" "$SEC/db_migrator_verifier" "$SEC/db_app_verifier"; chmod 0400 "$SEC"/*
step stat -c '%n uid=%u mode=%a' "$SEC"/aegis_secret_key "$SEC"/db_bootstrap_password "$SEC"/db_migrator_password "$SEC"/db_app_password "$SEC"/db_migrator_verifier "$SEC"/db_app_verifier
newca(){ step openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj "/CN=$1" -keyout "$2.key" -out "$2.pem"; }
leaf(){ # leaf <cn> <ca-prefix> <out-prefix> <extensions>
  step openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$1" -keyout "$3.key" -out "$3.csr"
  printf '%s\n' "$4" > "$3.ext"
  step openssl x509 -req -in "$3.csr" -CA "$2.pem" -CAkey "$2.key" -CAcreateserial -days 2 -extfile "$3.ext" -out "$3.pem"; }
note "Synthetic server CA and leaf for aegis.test (custom-certificate mode)"
newca "AEGIS probe synthetic server CA" "$SCR/server-ca"
leaf aegis.test "$SCR/server-ca" "$SCR/server" $'subjectAltName=DNS:aegis.test\nextendedKeyUsage=serverAuth'
note "Installer-generated operator-proxy client CA and client certificate (relay mode), plus a rogue CA"
newca "AEGIS probe operator-proxy client CA" "$SCR/opclient-ca"
leaf operator-proxy "$SCR/opclient-ca" "$SCR/opclient" 'extendedKeyUsage=clientAuth'
newca "Rogue client CA" "$SCR/rogue-ca"
leaf operator-proxy "$SCR/rogue-ca" "$SCR/rogue" 'extendedKeyUsage=clientAuth'
cp "$SCR/server.pem" "$CERTS/cert.pem"; cp "$SCR/server.key" "$CERTS/key.pem"; cp "$SCR/server-ca.pem" "$CERTS/ca.pem"
cp "$SCR/opclient-ca.pem" "$CERTS/operator-client-ca.pem"
chown 10002:10002 "$CERTS/key.pem"; chmod 0400 "$CERTS/key.pem"; chmod 0444 "$CERTS"/*.pem
cp "$SCR/server.pem" "$FIX/cert.pem"; cp "$SCR/server.key" "$FIX/key.pem"; cp "$SCR/server-ca.pem" "$FIX/ca.pem"
cp "$SCR/opclient.pem" "$FIX/operator-client.pem"; cp "$SCR/opclient.key" "$FIX/operator-client.key"
sed "s/RELAY_PORT/$AEGIS_HTTPS_PORT/" "$ST/operator-proxy/nginx.conf" > "$FIX/nginx.conf"
chown -R 101:101 "$FIX"; chmod 0400 "$FIX"/*.key "$FIX/key.pem"

section 30-install-integrated-proxy-custom-cert
export PROBE_RELEASE=1 AEGIS_TLS_MODE=files
step C --profile caddy config --quiet
step C --profile caddy up -d --wait
step C --profile caddy ps -a --format '{{.Service}} {{.State}} {{.ExitCode}} {{.Ports}}'
step https_get "$CERTS/ca.pem" /readyz -D -
note "Negative: system trust store only (expected curl exit 60)"
step "=60" curl -sS --noproxy '*' --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz" -o /dev/null
note "Integrated mode: client-supplied forwarding headers are replaced or removed by Caddy"
https_get "$CERTS/ca.pem" /whoami "${SPOOF[@]}" > "$SCR/whoami-integrated.txt" 2>&1
step check_whoami "$SCR/whoami-integrated.txt"
step psql_q "select name from aegis.probecore_item order by id"
step C logs migrate

section 35-database-principals
note "Roles, attributes and memberships (bootstrap superuser is the image's; service roles are not)"
step psql_q "select rolname, rolsuper, rolcreaterole, rolcreatedb, rolcanlogin, rolreplication, rolbypassrls, rolinherit, (select count(*) from pg_auth_members m where m.member = r.oid) as memberships, rolconfig from pg_roles r where rolname like 'aegis%' order by 1"
step psql_q "select datname, pg_get_userbyid(datdba), datacl from pg_database where datname = 'aegis'"
step psql_q "select nspname, pg_get_userbyid(nspowner), nspacl from pg_namespace where nspname in ('aegis', 'public') order by 1"
step psql_q "select pg_get_userbyid(defaclrole), defaclnamespace::regnamespace, defaclobjtype, defaclacl from pg_default_acl"
step psql_q "select c.relname, c.relkind, pg_get_userbyid(c.relowner), c.relacl from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'aegis' and c.relkind in ('r', 'S') order by 1"
step psql_q "select line_number, type, database, user_name, address, auth_method from pg_hba_file_rules order by line_number"
note "Each service holds only its own database credential"
step C exec -T app ls /run/secrets
step C run --rm -T --no-deps migrate ls /run/secrets
step C exec -T db ls /run/secrets
note "Runtime principal privilege matrix (expected: DML and readiness only)"
step app_manage 1 aegis role_check --as app
note "Migration principal privilege matrix (expected: schema changes in schema aegis only, no elevation)"
step C run --rm -T --no-deps migrate python manage.py role_check --as migrator
note "Only the migrator changes the schema: the runtime role cannot apply release 2's migration"
step '!0' app_manage 2 aegis migrate --noinput
step psql_q "select count(*) as release2_applied from aegis.django_migrations where app = 'probeupgrade'"
note "The bootstrap superuser cannot log in over the network (pg_hba reject), even with its password"
step C run --rm -T --no-deps -v "$SEC/db_bootstrap_password:/tmp/bp:ro" --user 999:999 app python -c "import psycopg
try:
    psycopg.connect(host='db', dbname='aegis', user='aegis_bootstrap', password=open('/tmp/bp').read().strip(), connect_timeout=5)
    print('FAIL bootstrap superuser login over TCP succeeded'); raise SystemExit(1)
except psycopg.OperationalError as e:
    print('PASS refused:', str(e).strip().splitlines()[-1])"

section 40-privilege-and-network
step C --profile caddy ps -aq
python3 - "$PROJECT" > "$SCR/inspect.txt" 2>&1 <<'PY'
import json, subprocess, sys
proj = sys.argv[1]
ids = subprocess.run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={proj}"], capture_output=True, text=True, check=True).stdout.split()
data = json.loads(subprocess.run(["docker", "inspect", *ids], capture_output=True, text=True, check=True).stdout)
fail = 0
for c in sorted(data, key=lambda c: c["Config"]["Labels"].get("com.docker.compose.service", "")):
    svc = c["Config"]["Labels"].get("com.docker.compose.service")
    hc = c["HostConfig"]
    mounts = [m.get("Source", "") + "->" + m["Destination"] for m in c["Mounts"]]
    ports = {k: v for k, v in (c["NetworkSettings"]["Ports"] or {}).items() if v}
    nets = sorted((c["NetworkSettings"]["Networks"] or {}).keys())
    row = dict(service=svc, state=c["State"]["Status"], user=c["Config"]["User"] or "<image default>", privileged=hc["Privileged"],
               readonly_rootfs=hc["ReadonlyRootfs"], cap_drop=hc["CapDrop"], cap_add=hc["CapAdd"], security_opt=hc["SecurityOpt"],
               sysctls=hc.get("Sysctls"), published=ports, networks=nets, docker_sock=any("docker.sock" in m for m in mounts))
    print(json.dumps(row))
    bad = []
    if hc["Privileged"]: bad.append("privileged")
    if not hc["ReadonlyRootfs"]: bad.append("writable rootfs")
    if hc["CapDrop"] != ["ALL"]: bad.append("cap_drop")
    if (hc["CapAdd"] or []) not in ([], ["CHOWN"], ["CAP_CHOWN"]) or (hc["CapAdd"] and svc != "proxy-init"): bad.append("cap_add")
    if "no-new-privileges:true" not in (hc["SecurityOpt"] or []): bad.append("no-new-privileges")
    if row["docker_sock"]: bad.append("docker socket")
    if svc != "proxy-init" and row["user"] in ("", "<image default>", "0", "0:0", "root"): bad.append("root user")
    if svc in ("db", "migrate", "app") and ports: bad.append("published port")
    for binding in ports.values():
        for b in binding:
            if b["HostIp"] not in ("127.0.0.1", "::1"): bad.append("non-loopback publish")
    print(("PASS " if not bad else "FAIL ") + svc + (": " + ", ".join(bad) if bad else ""))
    fail |= bool(bad)
sys.exit(fail)
PY
echo "--- exit=$?" >> "$SCR/inspect.txt"; cat "$SCR/inspect.txt" >> "$LOG"; tail -1 "$SCR/inspect.txt"
for n in backend edge ingress; do step docker network inspect "${PROJECT}_$n" --format "$n internal={{.Internal}}"; done
note "App egress boundary: no default route, no external name resolution, no outbound TCP"
egress_checks app
note "Database is not reachable from the host"
step '!0' published db 5432
step '!0' published app 8000
step '!0' timeout 5 bash -c "exec 3<>/dev/tcp/127.0.0.1/5432"

section 50-serialised-migrations
note "Two migration jobs started together; the second must wait for the advisory lock"
( C run --rm -T migrate python manage.py migrate_locked --hold-seconds 6 > "$SCR/mig-a.txt" 2>&1; echo "exit=$?" >> "$SCR/mig-a.txt" ) &
sleep 1
( C run --rm -T migrate python manage.py migrate_locked > "$SCR/mig-b.txt" 2>&1; echo "exit=$?" >> "$SCR/mig-b.txt" ) &
wait
step cat "$SCR/mig-a.txt" "$SCR/mig-b.txt"
step psql_q "select app, name, count(*) from aegis.django_migrations group by app, name having count(*) > 1"

section 60-upgrade-release-2
note "Every update: stop writers, record, back up; migrate first; start the target only on success"
capture_update 1 2 aegis pre-r2
step migrate_job 2 aegis
export PROBE_RELEASE=2
step C --profile caddy up -d --wait
step https_get "$CERTS/ca.pem" /readyz
step psql_q "select label from aegis.probeupgrade_tag order by id"
step psql_q "select app || '.' || name || ' ' || left(sha256, 12) from aegis.aegis_migration_integrity order by 1"
note "The new table is covered by the runtime role's default privileges"
step app_manage 2 aegis role_check --as app

section 70-failed-atomic-migration
capture_update 2 fail aegis pre-fail
step '!0' migrate_job fail aegis
step psql_q "select to_regclass('aegis.probefail_partial') is null as partial_table_absent, (select count(*) from aegis.probecore_item where name like '%-mutated') as mutated_rows, (select count(*) from aegis.django_migrations where app = 'probefail') as recorded"
note "Failed-release readiness: not ready (pending migration)"
step '!0' client_get fail aegis /readyz
note "Release gate (target image, runtime role): expected PREVIOUS_EXACT"
step gate update fail aegis pre-fail
note "Same-shape data divergence is detected: a row changed while writers were stopped -> RESTORE_REQUIRED"
step psql_q "UPDATE aegis.probecore_item SET name = name || '-x' WHERE name = 'synthetic-1'"
step "=3" gate update fail aegis pre-fail
step psql_q "UPDATE aegis.probecore_item SET name = 'synthetic-1' WHERE name = 'synthetic-1-x'"
step gate update fail aegis pre-fail
note "Stale record on the same database: the previous update's record (pre-r2) is refused"
step "=4" gate update 2 aegis pre-r2
note "Gate allowed the previous release: start release 2"
export PROBE_RELEASE=2
step C --profile caddy up -d --wait
step https_get "$CERTS/ca.pem" /readyz

section 71-partially-applied-release
capture_update 2 partial aegis pre-partial
note "probepartial.0001 (expand) commits, probepartial.0002 fails"
step '!0' migrate_job partial aegis
step psql_q "select app || '.' || name from aegis.django_migrations where app = 'probepartial' order by 1"
step psql_q "select app || '.' || name || ' ' || left(sha256, 12) from aegis.aegis_migration_integrity where app = 'probepartial'"
step psql_q "select to_regclass('aegis.probepartial_event') is not null as expand_table_present, (select count(*) from aegis.probepartial_event) as backfilled_rows"
note "Readiness: the failed release is not ready (0002 pending); the previous release would be (checked with writers still stopped)"
step '!0' client_get partial aegis /readyz
step client_get 2 aegis /readyz
step client_get 2 aegis /items
note "Release gate: expected PREVIOUS_COMPATIBLE (only an expand-safe migration, recorded tables unchanged)"
step gate update partial aegis pre-partial
note "Recovery A, fresh restore of the verified backup into aegis_r1 (recovery gate before cutover)"
fresh_restore pre-partial aegis_r1 2
step https_get "$CERTS/ca.pem" /readyz
step https_get "$CERTS/ca.pem" /items
note "Recovery B, resume on the retained database: corrected release, 0001 file unchanged, applies only 0002"
step migrate_job partialfix aegis
step client_get partialfix aegis /readyz
step psql_q "select (select count(*) from aegis.probepartial_event) as backfilled_rows"

section 72-non-atomic-release
note "Live database is aegis_r1 (release 2). Non-atomic release: writers stay stopped (maintenance rule)"
capture_update 2 nonatomic aegis_r1 pre-nonatomic
step '!0' migrate_job nonatomic aegis_r1
step psql_q "select count(*) as recorded from aegis.django_migrations where app = 'probenonatomic'" aegis_r1
step psql_q "select string_agg(column_name, ',' order by ordinal_position) from information_schema.columns where table_schema = 'aegis' and table_name = 'probecore_item'" aegis_r1
note "Migration records alone look clean: release 2's readiness check passes, but its read path fails"
step client_get 2 aegis_r1 /readyz
step '!0' client_get 2 aegis_r1 /items
note "Release gate: expected RESTORE_REQUIRED (shape change and non-atomic side effects)"
step "=3" gate update nonatomic aegis_r1 pre-nonatomic
fresh_restore pre-nonatomic aegis_r2 2
step https_get "$CERTS/ca.pem" /readyz
step https_get "$CERTS/ca.pem" /items

section 73-recovery-evidence-binding
note "Live: release 2 on aegis_r2. Every case below must STOP (exit 4) or refuse before any cutover"
note "Missing record"
: > "$SCR/empty.json"
step "=4" gate update nonatomic aegis_r2 x "$SCR/empty.json" "$(sha256sum < "$SCR/empty.json" | cut -d' ' -f1)"
note "Record altered after capture (digest held by the installer no longer matches)"
sed 's/"runtime_sessions": 0/"runtime_sessions": 0 /' "$REC/pre-nonatomic.record.json" > "$SCR/tampered.json"
step "=4" gate update nonatomic aegis_r1 pre-nonatomic "$SCR/tampered.json"
note "Record from another installation (installation_id changed, digest recomputed)"
python3 -c "import json,uuid;r=json.load(open('$REC/pre-nonatomic.record.json'));r['installation_id']=str(uuid.uuid4());open('$SCR/foreign.json','w').write(json.dumps(r,indent=1,sort_keys=True))"
step "=4" gate update nonatomic aegis_r1 pre-nonatomic "$SCR/foreign.json" "$(sha256sum < "$SCR/foreign.json" | cut -d' ' -f1)"
note "Wrong database: aegis_r1's record presented against aegis_r2 (same installation and update marker)"
step "=4" gate update nonatomic aegis_r2 pre-nonatomic
note "Stale record presented against another database (two reasons expected)"
step "=4" gate update partial aegis_r1 pre-partial
note "Artifact mismatch: record for release 'partial' checked by the image of release 'partialfix'"
step "=4" gate update partialfix aegis pre-partial
note "Recovery mode against the updated database itself (not a fresh restore)"
step "=4" gate recovery 2 aegis_r1 pre-nonatomic
note "Recovery mode on a restore without the installer's attestation"
step psql_q "CREATE DATABASE aegis_rx"
step psql_q "GRANT CONNECT ON DATABASE aegis_rx TO aegis_app"
C exec -T db pg_restore -U aegis_bootstrap -d aegis_rx --exit-on-error < "$REC/pre-nonatomic.dump"; echo "pg_restore exit=$?" | tee -a "$LOG"
step "=4" gate recovery 2 aegis_rx pre-nonatomic
note "Recovery mode on an attested restore whose data no longer matches the recovery point"
step psql_q "INSERT INTO aegis_ops.recovery (update_id, dump_sha256) SELECT update_id, '$(python3 -c "import json;print(json.load(open('$REC/pre-nonatomic.record.json'))['backup']['sha256'])")' FROM aegis_ops.update_marker ORDER BY created_at DESC LIMIT 1" aegis_rx
step psql_q "UPDATE aegis.probecore_item SET name = 'synthetic-9' WHERE name = 'synthetic-2'" aegis_rx
step "=4" gate recovery 2 aegis_rx pre-nonatomic
step psql_q "DROP DATABASE aegis_rx"
note "Corrupted backup: the installer refuses before creating a database"
for f in record.json record.sha256; do cp "$REC/pre-nonatomic.$f" "$REC/corrupt.$f"; done
cp "$REC/pre-nonatomic.dump" "$SCR/corrupt-copy.dump"; printf 'X' | dd of="$SCR/corrupt-copy.dump" bs=1 seek=200 conv=notrunc status=none
cp "$REC/pre-nonatomic.dump" "$SCR/pre-nonatomic.dump.orig"; cp "$SCR/corrupt-copy.dump" "$REC/pre-nonatomic.dump"
step '!0' restore_to corrupt aegis_rc
cp "$SCR/pre-nonatomic.dump.orig" "$REC/pre-nonatomic.dump"
step psql_q "select count(*) as aegis_rc_created from pg_database where datname = 'aegis_rc'"
note "Live service unaffected"
step https_get "$CERTS/ca.pem" /readyz

section 80-existing-proxy-relay
note "Relay mode: the operator's proxy is the public endpoint; Caddy admits only its client certificate"
export AEGIS_PROXY_MODE=relay AEGIS_TLS_MODE=files
step C --profile caddy up -d --wait --force-recreate proxy
step docker run -d --name "$OPERATOR_PROXY" --label "aegisprobe.project=$PROJECT" --network host --user 101:101 --read-only \
     --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp:uid=101,gid=101 -v "$FIX:/fixture:ro" \
     --entrypoint nginx "$NGINX_IMAGE" -c /fixture/nginx.conf -g 'daemon off;'
sleep 2
step docker logs "$OPERATOR_PROXY"
note "Through the operator proxy (nginx, TLS on 127.0.0.1:$OPERATOR_PORT) with spoofed forwarding headers"
curl -sS --noproxy '*' --cacert "$CERTS/ca.pem" --resolve "aegis.test:$OPERATOR_PORT:127.0.0.1" -o - -w ' http=%{http_code}\n' \
     "${SPOOF[@]}" "https://aegis.test:$OPERATOR_PORT/whoami" > "$SCR/whoami-relay.txt" 2>&1
step check_whoami "$SCR/whoami-relay.txt"
step curl -sS --noproxy '*' --cacert "$CERTS/ca.pem" --resolve "aegis.test:$OPERATOR_PORT:127.0.0.1" -w ' http=%{http_code}\n' "https://aegis.test:$OPERATOR_PORT/readyz"
note "Denied: direct connection to the relay without a client certificate"
step '!0' https_get "$CERTS/ca.pem" /readyz
note "Denied: client certificate from an untrusted CA"
step '!0' https_get "$CERTS/ca.pem" /readyz --cert "$SCR/rogue.pem" --key "$SCR/rogue.key"
note "Even the trusted client cannot inject forwarding headers"
https_get "$CERTS/ca.pem" /whoami --cert "$SCR/opclient.pem" --key "$SCR/opclient.key" "${SPOOF[@]}" > "$SCR/whoami-trusted-direct.txt" 2>&1
step check_whoami "$SCR/whoami-trusted-direct.txt"
note "Trusted client with a foreign Host header"
step "=22" https_get "$CERTS/ca.pem" /readyz --cert "$SCR/opclient.pem" --key "$SCR/opclient.key" -H 'Host: evil.test'
note "App stays unpublished and without egress in relay mode"
step '!0' published app 8000
egress_checks app
step docker rm -f "$OPERATOR_PROXY"

section 85-integrated-proxy-internal-ca
export AEGIS_PROXY_MODE=integrated AEGIS_TLS_MODE=internal
step C --profile caddy up -d --wait --force-recreate proxy
sleep 2
step C --profile caddy cp proxy:/data/caddy/pki/authorities/local/root.crt "$SCR/caddy-root.crt"
step https_get "$SCR/caddy-root.crt" /readyz

section 86-acme-local-ca-fixture
note "Issuer configuration per mode (offline caddy adapt): each mode names exactly one certificate source"
for mode in files internal acme acme-private; do
  docker run --rm --network none -e AEGIS_SITE=aegis.test -e AEGIS_PROXY_MODE=integrated -e AEGIS_TLS_MODE=$mode \
    -e AEGIS_ACME_DIRECTORY=https://acme.test:9000/acme/local/directory -e AEGIS_ACME_EMAIL=probe@aegis.test \
    -v "$ST/caddy:/etc/caddy:ro" "$CADDY_IMAGE" caddy adapt --config /etc/caddy/Caddyfile > "$SCR/adapt-$mode.json" 2>"$SCR/adapt-$mode.err"
  step python3 -c "import json;d=json.load(open('$SCR/adapt-$mode.json'));t=d.get('apps',{}).get('tls',{});pol=t.get('automation',{}).get('policies',[]);print('$mode', 'load_files' if t.get('certificates',{}).get('load_files') else '', [[{k:v for k,v in i.items() if k in ('module','ca','email','trusted_roots_pem_files')} for i in p.get('issuers',[])] for p in pol])"
done
note "Local ACME CA fixture on the ingress network (no public CA)"
step CA up -d acme-ca
# /data is a tmpfs in the fixture, which docker cp cannot read; read the root through exec.
for _ in $(seq 1 30); do CA exec -T acme-ca cat /data/caddy/pki/authorities/local/root.crt > "$SCR/acme-root.pem" 2>/dev/null && [ -s "$SCR/acme-root.pem" ] && break; sleep 1; done
step openssl x509 -in "$SCR/acme-root.pem" -noout -subject -fingerprint -sha256
cp "$SCR/acme-root.pem" "$CERTS/acme-root.pem"; chmod 0444 "$CERTS/acme-root.pem"
export AEGIS_TLS_MODE=acme-private AEGIS_ACME_DIRECTORY=https://acme.test:9000/acme/local/directory AEGIS_ACME_EMAIL=probe@aegis.test
step CA --profile caddy up -d --wait --force-recreate proxy
ok=0; for _ in $(seq 1 60); do https_get "$CERTS/acme-root.pem" /readyz >/dev/null 2>&1 && { ok=1; break; }; sleep 2; done
note "ACME issuance observed: $ok"
step https_get "$CERTS/acme-root.pem" /readyz
step bash -c "openssl s_client -connect 127.0.0.1:$AEGIS_HTTPS_PORT -servername aegis.test -CAfile '$CERTS/acme-root.pem' -verify_return_error </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -ext subjectAltName -dates"
step bash -c "docker compose -p '$PROJECT' --project-directory '$ST' -f '$ST/compose.yaml' logs proxy 2>&1 | grep -iE 'obtain|issu|challenge|acme|error' | cut -c1-500"
step bash -c "docker compose -p '$PROJECT' --project-directory '$ST' -f '$ST/compose.yaml' -f '$ST/compose.acme-fixture.yaml' logs acme-ca 2>&1 | cut -c1-500 | tail -40"
step CA rm -sf acme-ca

section 90-image-sbom-and-scan
docker save "$APP_IMAGE" -o "$SCR/app-image.tar"; echo "docker save exit=$?" | tee -a "$LOG"
step docker run --rm --network none -v "$SCR:/work" "$SYFT_IMAGE" \
     docker-archive:/work/app-image.tar -o cyclonedx-json=/work/app-image.cdx.json -o syft-table=/work/app-image.syft.txt
step sha256sum "$SCR/app-image.cdx.json"
step python3 -c "import json;d=json.load(open('$SCR/app-image.cdx.json'));c=d['components'];print(len(c),'components');[print(x.get('type'),x.get('name'),x.get('version'),x.get('purl','')[:90],[l.get('license',{}).get('id') or l.get('license',{}).get('name') or l.get('expression') for l in x.get('licenses',[])]) for x in c if x.get('name') in ('psycopg','psycopg-binary','django','gunicorn','libpq5','openssl','libssl3t64','libgssapi-krb5-2','libldap2','libsasl2-2','python')]"
cp "$SCR/app-image.syft.txt" "$LOGS/" 2>/dev/null
note "Vulnerability scan (Grype; downloads its vulnerability database)"
GRYPE_ENV=(); [ -f "$HOME/.ccr/ca-bundle.crt" ] && GRYPE_ENV=(-e HTTPS_PROXY -e https_proxy -e NO_PROXY -e no_proxy -e SSL_CERT_FILE=/ca.crt -v "$HOME/.ccr/ca-bundle.crt:/ca.crt:ro")
GRYPE_WANT="=0"; [ "${#GRYPE_ENV[@]}" -eq 0 ] || GRYPE_WANT="~"  # DEV container: database host blocked
step "$GRYPE_WANT" timeout 600 docker run --rm --network host "${GRYPE_ENV[@]}" -v "$SCR:/work" "$GRYPE_IMAGE" \
     sbom:/work/app-image.cdx.json -o json --file /work/grype.json
step "$GRYPE_WANT" python3 -c "import json,collections;d=json.load(open('$SCR/grype.json'));m=d['matches'];db=d.get('descriptor',{}).get('db',{});print('db',json.dumps({k:db.get(k) for k in ('built','schemaVersion','status')}) if db else d.get('descriptor',{}).get('db'));print(len(m),'matches',dict(collections.Counter(x['vulnerability']['severity'] for x in m)));[print(x['vulnerability']['severity'],x['vulnerability']['id'],x['artifact']['name'],x['artifact']['version'],(x['vulnerability'].get('fix') or {}).get('state')) for x in sorted(m,key=lambda x:x['artifact']['name']) if x['vulnerability']['severity'] in ('Critical','High') or x['artifact']['name'] in ('libpq5','psycopg','django','gunicorn')]"

section 99-teardown
step '~' docker rm -f "$OPERATOR_PROXY"
step CA --profile caddy down -v --remove-orphans
step docker image rm "$APP_IMAGE"
step docker ps -aq --filter "label=com.docker.compose.project=$PROJECT"
step docker volume ls -q --filter "label=com.docker.compose.project=$PROJECT"
echo "done: logs in $LOGS"
if [ -s "$LOGS/expectations.txt" ]; then echo "EXPECTATION MISMATCHES:"; cat "$LOGS/expectations.txt"; exit 1; fi
echo "all checked steps matched their expected exit status"
