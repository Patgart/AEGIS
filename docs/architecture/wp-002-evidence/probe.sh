#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT DESIGN PROBE RUNNER - not product tooling (COORD-20261214-PO-007).
# Usage: AEGIS_PROBE_DISPOSABLE=1 probe.sh <evidence-dir> <new-scratch-dir> <new-log-dir>
# Requires: docker engine + compose, pip (to fetch hash-locked wheels), openssl, curl, python3.
# Synthetic data and a synthetic CA only. No public ACME call. Runs only on a disposable Docker
# host and reuses the WP-001 fail-closed preflight (generated, unchoosable project name; refusal
# on failed inventory; per-run scratch). Teardown removes only this run's project and image tag.
set -u
EV0=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=../wp-001-evidence/replay-lib.sh
. "$EV0/../wp-001-evidence/replay-lib.sh" || { echo "REFUSED: cannot load replay-lib.sh" >&2; exit 64; }
[ "$#" -eq 3 ] || refuse "usage: AEGIS_PROBE_DISPOSABLE=1 $0 <evidence-dir> <scratch-dir> <log-dir>"
[ "${AEGIS_PROBE_DISPOSABLE:-}" = "1" ] || refuse "set AEGIS_PROBE_DISPOSABLE=1 to confirm this Docker host is disposable"
[ -z "${AEGIS_PROBE_PROJECT+x}" ] || refuse "AEGIS_PROBE_PROJECT is not supported"
[ -z "${COMPOSE_PROJECT_NAME+x}" ] || refuse "unset COMPOSE_PROJECT_NAME"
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

APP_IMAGE="aegisprobe-app:$PROJECT"; export APP_IMAGE
ST="$SCR/stack"; SEC="$SCR/secrets"; CERTS="$SCR/certs"
export SECRETS_DIR="$SEC" AEGIS_CERT_DIR="$CERTS" AEGIS_SITE=aegis.test AEGIS_ALLOWED_HOSTS=aegis.test
export AEGIS_HTTPS_PORT=${AEGIS_HTTPS_PORT:-8443} AEGIS_HTTP_PORT=${AEGIS_HTTP_PORT:-18000}
LOG=/dev/null
section(){ LOG="$LOGS/$1.log"; : > "$LOG"; echo "### $1 — started $(date -u +%FT%TZ)" | tee -a "$LOG"; }
step(){ local t; t=$(date -u +%FT%TZ); echo "--- [$t] \$ $*" >> "$LOG"; "$@" >> "$LOG" 2>&1; local rc=$?; echo "--- exit=$rc" >> "$LOG"; echo "[$t] exit=$rc :: $*"; return 0; }
note(){ echo "# $*" | tee -a "$LOG"; }
C(){ docker compose -p "$PROJECT" --project-directory "$ST" -f "$ST/compose.yaml" "$@"; }
CX(){ C -f "$ST/compose.external-proxy.yaml" "$@"; }
psql_q(){ C exec -T db psql -U aegis -d aegis -Atc "$1"; }
ready(){ curl -sS --noproxy '*' -o - -w ' http=%{http_code}\n' "$@"; }
client_get(){ # GET a path through Django's test client inside a one-off app container
  C run --rm -T --no-deps -e PROBE_RELEASE="$1" -e DJANGO_SETTINGS_MODULE=deployprobe.settings app python -c "import django,os;django.setup();from django.test import Client;r=Client(HTTP_HOST='aegis.test').get('$2');print(r.status_code, r.content.decode())"; }

section 00-environment
step git -C "$EV" rev-parse HEAD
step git -C "$EV" status --porcelain
step uname -a
step docker version --format '{{.Server.Version}} / client {{.Client.Version}}'
step docker compose version
step openssl version
for i in postgres:18-trixie caddy:2 python:3.14-slim-trixie busybox:1.37; do step docker image inspect "$i" --format '{{.RepoTags}} {{index .RepoDigests 0}} {{.Os}}/{{.Architecture}}'; done

section 10-build
cp -r "$EV/probe-stack" "$ST"
CTX="$SCR/app-context"; cp -r "$EV/probe-app" "$CTX"; rm -rf "$CTX/wheels"
step sha256sum "$CTX/requirements.lock"
step pip download --no-deps --only-binary=:all: --platform manylinux_2_34_x86_64 --platform manylinux_2_28_x86_64 \
     --platform manylinux_2_17_x86_64 --python-version 3.14 --require-hashes -r "$CTX/requirements.lock" -d "$CTX/wheels"
step docker build --network none -t "$APP_IMAGE" "$CTX"
step docker image inspect "$APP_IMAGE" --format 'id={{.Id}} user={{.Config.User}} size={{.Size}}'
step docker run --rm --network none "$APP_IMAGE" python -c "import django,psycopg,gunicorn,sys;print(sys.version.split()[0],django.__version__,psycopg.__version__,psycopg.pq.__impl__,psycopg.pq.version(),gunicorn.__version__)"

section 20-secrets-and-certs
mkdir -p "$SEC" "$CERTS"; chmod 0700 "$SEC"
python3 -c 'import secrets;print(secrets.token_urlsafe(64))' > "$SEC/aegis_secret_key"
python3 -c 'import secrets;print(secrets.token_urlsafe(32))' > "$SEC/db_password"
cp "$SEC/db_password" "$SEC/db_password_db"
chown 10001:10001 "$SEC/aegis_secret_key" "$SEC/db_password"; chown 999:999 "$SEC/db_password_db"; chmod 0400 "$SEC"/*
step stat -c '%n uid=%u mode=%a' "$SEC/aegis_secret_key" "$SEC/db_password" "$SEC/db_password_db"
note "Synthetic CA and leaf for aegis.test (custom-certificate mode)"
step openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj "/CN=AEGIS probe synthetic CA" \
     -keyout "$SCR/ca.key" -out "$CERTS/ca.pem"
step openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=aegis.test" -keyout "$CERTS/key.pem" -out "$SCR/leaf.csr"
printf 'subjectAltName=DNS:aegis.test\nextendedKeyUsage=serverAuth\n' > "$SCR/leaf.ext"
step openssl x509 -req -in "$SCR/leaf.csr" -CA "$CERTS/ca.pem" -CAkey "$SCR/ca.key" -CAcreateserial -days 2 -extfile "$SCR/leaf.ext" -out "$CERTS/cert.pem"
chown 10002:10002 "$CERTS/key.pem"; chmod 0400 "$CERTS/key.pem"; chmod 0444 "$CERTS/cert.pem" "$CERTS/ca.pem"

section 30-install-integrated-proxy-custom-cert
export PROBE_RELEASE=1 AEGIS_TLS="/certs/cert.pem /certs/key.pem"
step C --profile caddy config --quiet
step C --profile caddy up -d --wait
step C --profile caddy ps -a --format '{{.Service}} {{.State}} {{.ExitCode}} {{.Ports}}'
step ready --cacert "$CERTS/ca.pem" --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz" -D -
note "Negative: system trust store only (expected curl exit 60)"
step curl -sS --noproxy '*' --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz" -o /dev/null
step psql_q "select name from probecore_item order by id"
step C logs migrate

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
               published=ports, networks=nets, docker_sock=any("docker.sock" in m for m in mounts))
    print(json.dumps(row))
    bad = []
    if hc["Privileged"]: bad.append("privileged")
    if not hc["ReadonlyRootfs"]: bad.append("writable rootfs")
    if hc["CapDrop"] != ["ALL"]: bad.append("cap_drop")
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
step docker network inspect "${PROJECT}_backend" --format 'backend internal={{.Internal}}'
note "Integrated mode: app has no default route and cannot resolve external names (internal networks only)"
step C exec -T app python -c "r=[l.split()[1] for l in open('/proc/net/route').read().splitlines()[1:]];print('default route present' if '00000000' in r else 'no default route');raise SystemExit(0 if '00000000' not in r else 1)"
step C exec -T app python -c "import socket;socket.getaddrinfo('pypi.org',443)"
step docker network inspect "${PROJECT}_edge" --format 'edge internal={{.Internal}}'
step docker network inspect "${PROJECT}_ingress" --format 'ingress internal={{.Internal}}'
note "Database is not reachable from the host"
step C port db 5432
step timeout 5 bash -c "exec 3<>/dev/tcp/127.0.0.1/5432"

section 50-serialised-migrations
note "Two migration jobs started together; the second must wait for the advisory lock"
( C run --rm -T migrate python manage.py migrate_locked --hold-seconds 6 > "$SCR/mig-a.txt" 2>&1; echo "exit=$?" >> "$SCR/mig-a.txt" ) &
sleep 1
( C run --rm -T migrate python manage.py migrate_locked > "$SCR/mig-b.txt" 2>&1; echo "exit=$?" >> "$SCR/mig-b.txt" ) &
wait
step cat "$SCR/mig-a.txt" "$SCR/mig-b.txt"
step psql_q "select app, name, count(*) from django_migrations group by app, name having count(*) > 1"

section 60-upgrade-release-2
note "Pre-update backup (host-side, administrator-initiated)"
C exec -T db pg_dump -U aegis -d aegis -Fc > "$SCR/backup-release1.dump"; echo "pg_dump exit=$?" | tee -a "$LOG"
step sha256sum "$SCR/backup-release1.dump"
export PROBE_RELEASE=2
step C --profile caddy up -d --wait
step C logs migrate
step ready --cacert "$CERTS/ca.pem" --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz"
step psql_q "select label from probeupgrade_tag order by id"

section 70-failed-migration-and-recovery
note "Recommended update order: run the new release's migration job first, touch the app only if it succeeds"
step C --profile caddy up -d --wait
export PROBE_RELEASE=fail
step C run --rm -T migrate
note "Release-2 app was not touched and keeps serving"
step ready --cacert "$CERTS/ca.pem" --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz"
note "The failed migration rolled back completely (no partial table, no mutated rows, not recorded)"
step psql_q "select to_regclass('public.probefail_partial') is null as partial_table_absent"
step psql_q "select count(*) as mutated_rows from probecore_item where name like '%-mutated'"
step psql_q "select count(*) as recorded from django_migrations where app = 'probefail'"
note "An app process of the failed release reports not-ready (pending migration) instead of serving"
step client_get fail /readyz
note "Contrast: a plain 'compose up' of the failing release recreates the app before the migration result is known"
step C --profile caddy up -d
step C ps -a --format '{{.Service}} {{.State}} {{.ExitCode}}'
step ready --cacert "$CERTS/ca.pem" --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz"
note "Recovery: return to the last good release; no schema repair needed because nothing was applied"
export PROBE_RELEASE=2
step C --profile caddy up -d --wait
step ready --cacert "$CERTS/ca.pem" --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz"

section 75-restore-backup
note "Restore the pre-update backup into a scratch database and compare (mechanics only; product recovery is WP-009)"
step C exec -T db createdb -U aegis aegis_restore
C exec -T db pg_restore -U aegis -d aegis_restore --no-owner < "$SCR/backup-release1.dump"; echo "pg_restore exit=$?" | tee -a "$LOG"
step C exec -T db psql -U aegis -d aegis_restore -Atc "select string_agg(name, ',' order by id) from probecore_item"
step C exec -T db psql -U aegis -d aegis_restore -Atc "select to_regclass('public.probeupgrade_tag') is null as release2_table_absent"
step C exec -T db dropdb -U aegis aegis_restore

section 80-existing-proxy-mode
note "Switch to operator-proxy mode: no Caddy, app published on loopback only"
step C --profile caddy stop proxy
step C --profile caddy rm -f proxy proxy-init
step CX up -d --wait
step CX ps -a --format '{{.Service}} {{.State}} {{.Ports}}'
note "Existing-proxy mode: the published network gives the app a default route (egress is a WP-007 control)"
step CX exec -T app python -c "r=[l.split()[1] for l in open('/proc/net/route').read().splitlines()[1:]];print('default route present' if '00000000' in r else 'no default route')"
note "Request as an operator proxy would send it (TLS terminated upstream, header overwritten)"
step ready -H 'Host: aegis.test' -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$AEGIS_HTTP_PORT/readyz"
note "Without the header the app sees plain HTTP (proxy must set it; see design section on trusted proxies)"
step ready -H 'Host: aegis.test' "http://127.0.0.1:$AEGIS_HTTP_PORT/readyz"
note "Unknown Host is rejected"
step ready -H 'Host: evil.test' "http://127.0.0.1:$AEGIS_HTTP_PORT/readyz"

section 85-integrated-proxy-internal-ca
export AEGIS_TLS=internal
step CX down
step C --profile caddy up -d --wait
sleep 2
step C --profile caddy cp proxy:/data/caddy/pki/authorities/local/root.crt "$SCR/caddy-root.crt"
step ready --cacert "$SCR/caddy-root.crt" --resolve "aegis.test:$AEGIS_HTTPS_PORT:127.0.0.1" "https://aegis.test:$AEGIS_HTTPS_PORT/readyz"

section 86-acme-configuration-only
note "ACME is configuration-only here: adapt the Caddyfile offline (no network) and show the issuers"
step docker run --rm --network none -e AEGIS_SITE=aegis.example -e AEGIS_TLS=admin@aegis.example \
     -v "$ST/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7 \
     caddy adapt --config /etc/caddy/Caddyfile --pretty

section 90-image-sbom-and-scan
docker save "$APP_IMAGE" -o "$SCR/app-image.tar"; echo "docker save exit=$?" | tee -a "$LOG"
step docker run --rm --network none -v "$SCR:/work" anchore/syft@sha256:e97e20b6e6d1699c60296b66ab337941724f9bd06ac279d893eda89601fc4b2a \
     docker-archive:/work/app-image.tar -o cyclonedx-json=/work/app-image.cdx.json -o syft-table=/work/app-image.syft.txt
step python3 -c "import json,sys;d=json.load(open('$SCR/app-image.cdx.json'));c=d['components'];print(len(c),'components');[print(x.get('name'),x.get('version'),[l.get('license',{}).get('id') or l.get('license',{}).get('name') or l.get('expression') for l in x.get('licenses',[])]) for x in c if x.get('name') in ('psycopg','psycopg-binary','django','gunicorn','libpq5','openssl','libssl3t64','python')]"
cp "$SCR/app-image.cdx.json" "$SCR/app-image.syft.txt" "$LOGS/" 2>/dev/null
note "Vulnerability scan attempt (needs a vulnerability database download)"
step timeout 300 docker run --rm --network host -e HTTPS_PROXY -e https_proxy -e NO_PROXY -e no_proxy \
     -e SSL_CERT_FILE=/ca.crt -v "$HOME/.ccr/ca-bundle.crt:/ca.crt:ro" -v "$SCR:/work" \
     anchore/grype@sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c docker-archive:/work/app-image.tar -o table

section 99-teardown
step C --profile caddy -f "$ST/compose.external-proxy.yaml" down -v --remove-orphans
step docker image rm "$APP_IMAGE"
step docker ps -aq --filter "label=com.docker.compose.project=$PROJECT"
step docker volume ls -q --filter "label=com.docker.compose.project=$PROJECT"
echo "done: logs in $LOGS"
