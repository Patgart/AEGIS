#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE STUDY (COORD-20261214-PO-013, F-018 bounded fallback comparison). Not product CI and
# not a product build: the derived images are built, scanned and smoke-tested on a disposable
# runner, then discarded. Nothing is pushed or published, and the bundle keeps the official images.
#
# For the pinned official PostgreSQL and Caddy images and a minimal derived build of each:
# image identity, CycloneDX SBOM, raw Grype report, fixable Critical/High count, Critical/High
# keys compared with the official image, component changes, and functional smoke tests
# (PostgreSQL: the derived server opens a data directory written by the official one; Caddy: same
# version and module set, serves a request under the bundle's user and hardening).
#
# Usage: AEGIS_TEST_DISPOSABLE=1 run-study.sh <new-work-dir> <new-log-dir>
set -uo pipefail
refuse(){ echo "refused: $*" >&2; exit 64; }
[ "${AEGIS_TEST_DISPOSABLE:-}" = 1 ] || refuse "set AEGIS_TEST_DISPOSABLE=1 (disposable Docker host only)"
[ "$#" -eq 2 ] || refuse "usage: $0 <new-work-dir> <new-log-dir>"
for d in "$1" "$2"; do [ ! -e "$d" ] || refuse "$d must not exist"; done
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P); REPO=$(cd "$HERE/../../.." && pwd -P)
mkdir -p "$1" "$2"; WORK=$(cd "$1" && pwd -P); LOGS=$(cd "$2" && pwd -P)
RUN_ID=$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n'); P="aegisstudy$RUN_ID"
SYFT_IMAGE=anchore/syft@sha256:e97e20b6e6d1699c60296b66ab337941724f9bd06ac279d893eda89601fc4b2a
GRYPE_IMAGE=anchore/grype@sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c
GOLANG_IMAGE=golang:1.27.5-trixie@sha256:0927a69e8e51ee2a7c8a9eebd81faf0dc9b363f3192a7e84f8c9b41635565f3c
ref_of(){ python3 -c "import re,sys;t=open(sys.argv[1]).read();s=t[t.index('  '+sys.argv[2]+':\n'):];print(re.search(r'image: (\S+@sha256:[0-9a-f]{64})',s).group(1))" "$REPO/deploy/bundle/compose.yaml" "$1"; }
PG_UP=$(ref_of db); CADDY_UP=$(ref_of proxy)
PG_DER="aegis-study-postgres:$RUN_ID"; CADDY_DER="aegis-study-caddy:$RUN_ID"
LOG="$LOGS/study.log"; : > "$LOG"
step(){ local want="=0" t rc v; case "$1" in =*|'!0') want=$1; shift ;; esac
  t=$(date -u +%FT%TZ); echo "--- [$t] \$ $*" >> "$LOG"; "$@" >> "$LOG" 2>&1; rc=$?
  case "$want" in '!0') [ "$rc" -ne 0 ] && v=ok || v=MISMATCH ;; *) [ "$rc" -eq "${want#=}" ] && v=ok || v=MISMATCH ;; esac
  echo "--- exit=$rc expected=$want $v" >> "$LOG"; echo "[$t] exit=$rc expected=$want $v :: $*"
  [ "$v" != MISMATCH ] || echo "exit=$rc expected=$want :: $*" >> "$LOGS/expectations.txt"; return 0; }
note(){ echo "# $*" | tee -a "$LOG"; }
cleanup(){ docker rm -f "$P-pg" "$P-caddy" >/dev/null 2>&1; docker volume rm -f "$P-pgdata" >/dev/null 2>&1
  docker image rm -f "$PG_DER" "$CADDY_DER" >/dev/null 2>&1; }
trap cleanup EXIT

note "Platform $(docker version --format '{{.Server.Os}}/{{.Server.Arch}}'); official images $PG_UP and $CADDY_UP"
step docker pull -q "$PG_UP"; step docker pull -q "$CADDY_UP"; step docker pull -q "$GOLANG_IMAGE"
note "Derived builds (study only)"
step docker build --pull=false -f "$HERE/postgres.Dockerfile" --build-arg "UPSTREAM=$PG_UP" -t "$PG_DER" "$HERE"
step docker build --pull=false -f "$HERE/caddy.Dockerfile" --build-arg "UPSTREAM=$CADDY_UP" --build-arg "GOLANG=$GOLANG_IMAGE" -t "$CADDY_DER" "$HERE"

scan(){ # scan <label> <image>
  step docker image inspect "$2" --format "$1: id={{.Id}} platform={{.Os}}/{{.Architecture}} repodigests={{json .RepoDigests}}"
  step docker save -o "$WORK/$1.tar" "$2"
  step docker run --rm --network none -v "$WORK:/work" "$SYFT_IMAGE" "docker-archive:/work/$1.tar" \
       -o "cyclonedx-json=/work/$1.cdx.json" -o "syft-table=/work/$1.syft.txt"
  step timeout 900 docker run --rm -v "$WORK:/work" "$GRYPE_IMAGE" "sbom:/work/$1.cdx.json" -o json --file "/work/$1.grype.json"
  cp "$WORK/$1.cdx.json" "$WORK/$1.syft.txt" "$WORK/$1.grype.json" "$LOGS/" 2>/dev/null; rm -f "$WORK/$1.tar"
}
note "SBOM and scan: official and derived"
scan postgres-official "$PG_UP"; scan postgres-derived "$PG_DER"
scan caddy-official "$CADDY_UP"; scan caddy-derived "$CADDY_DER"
note "Comparison: the derived image must have no fixable Critical/High and no Critical/High the official image lacks"
for img in postgres caddy; do
  step python3 "$HERE/compare.py" "$LOGS/$img-official" "$LOGS/$img-derived"
done

note "PostgreSQL smoke test: the derived server opens a data directory created by the official image (bundle user and hardening)"
pg_run(){ docker run -d --name "$P-pg" --user 999:999 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --tmpfs /var/run/postgresql:uid=999,gid=999,mode=0700 --tmpfs /tmp:uid=999,gid=999,mode=1777 \
  -v "$P-pgdata:/var/lib/postgresql" -e POSTGRES_PASSWORD=study-only -e POSTGRES_USER=study -e POSTGRES_DB=study "$1"; }
pg_ready(){ for _ in $(seq 1 60); do docker exec "$P-pg" pg_isready -U study -d study >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
step docker volume create "$P-pgdata"
step docker run --rm -v "$P-pgdata:/var/lib/postgresql" --entrypoint chown "$PG_UP" 999:999 /var/lib/postgresql
step pg_run "$PG_UP"; step pg_ready
step docker exec "$P-pg" psql -X -U study -d study -Atc "create table t (v text); insert into t values ('written-by-official'); select version()"
step docker stop -t 30 "$P-pg"; step docker rm "$P-pg"
step pg_run "$PG_DER"; step pg_ready
step docker exec "$P-pg" psql -X -U study -d study -Atc "select v from t; select version(); show data_checksums; select datcollate from pg_database where datname = 'study'"
step docker exec "$P-pg" sh -c 'postgres --version; test ! -e /usr/local/bin/gosu && echo "gosu removed"; dpkg-query -W libc6 libssl3t64 openssl'
step docker run --rm --entrypoint postgres "$PG_UP" --version
step docker logs "$P-pg"
step docker rm -f "$P-pg"

note "Caddy smoke test: same version and module set; serves a request as the bundle's user with its hardening"
step bash -c "diff <(docker run --rm '$CADDY_UP' caddy list-modules) <(docker run --rm '$CADDY_DER' caddy list-modules) && echo 'identical module set'"
step docker run --rm "$CADDY_UP" caddy version
step docker run --rm "$CADDY_DER" caddy version
step docker run --rm "$CADDY_DER" caddy build-info
step docker run -d --name "$P-caddy" --user 10002:10002 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --tmpfs /data:uid=10002,gid=10002 --tmpfs /config:uid=10002,gid=10002 "$CADDY_DER" caddy respond --listen :8080 --body study-ok
sleep 3
step docker exec "$P-caddy" wget -qO- http://127.0.0.1:8080/
step docker exec "$P-caddy" sh -c 'apk list --installed 2>/dev/null | grep -E "^(libssl3|libcrypto3|busybox|zlib|ssl_client)-"'
step docker rm -f "$P-caddy"

if [ -s "$LOGS/expectations.txt" ]; then echo "STUDY EXPECTATION MISMATCHES:"; cat "$LOGS/expectations.txt"; exit 1; fi
echo "study complete: logs in $LOGS"
