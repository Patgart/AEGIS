#!/usr/bin/env bash
# LOCAL HARNESS (PO-013 item 1 repeat) (evidence only, not part of the product or CI): evaluates the suite's helper lines and
# sections from deploy/tests/run-deployment-tests.sh at this revision on a local Docker engine with
# fixture releases built by build-fixture-releases.sh (REL=/tmp/fx2). Line ranges match this revision.
# local harness: suite helpers + section 87 verbatim (scratch)
REPO=/home/user/AEGIS; HERE=$REPO/deploy/tests; S=$HERE/run-deployment-tests.sh
WORK=/tmp/lt/wrd; LOGS=/tmp/lt/lrd; RUN_ID=ltrdlocal0000; PROJECT=ltrd
rm -rf "$WORK" "$LOGS"; mkdir -p "$WORK/bootstrap" "$LOGS"
cp "$REPO/deploy/bundle/aegisctl" "$WORK/bootstrap/aegisctl"
eval "$(sed -n '56,58p;62,325p' "$S" | grep -v '^DIST\|^STOP_AFTER')"
REL=/tmp/fx2; APP_TAG=aegis-app-test:b07d2cda8107
eval "$(sed -n "494,496p" "$S")"
section 00-local
newca "AEGIS test synthetic server CA" "$SCR/server-ca"
leaf aegis.test "$SCR/server-ca" "$SCR/server" $'subjectAltName=DNS:aegis.test\nextendedKeyUsage=serverAuth'
cp /tmp/lt/allowed "$SCR/allowed_signers"
section 37r-readiness-repeat
HR="$WORK/home-rd"; PR="${PROJECT}rd"; PORTR=8451
cr(){ python3 "$WORK/bootstrap/aegisctl" --home "$HR" "$@"; }
step cr init --site aegis.test --proxy-mode integrated --tls-mode files --trusted-signers "$SCR/allowed_signers" --https-bind 127.0.0.1 --https-port "$PORTR" --project "$PR" --ipv4-edge 10.174.105.0/24
cp "$SCR/server.pem" "$HR/certs/cert.pem"; cp "$SCR/server.key" "$HR/certs/key.pem"; chown 10002:10002 "$HR/certs/key.pem"; chmod 0400 "$HR/certs/key.pem"
step cr release-add "$REL/fedge"
step cr install fedge
note "the local fixture image predates F-064's JSON readiness events: recreate the app with this checkout's aegis package mounted read-only (same Django 6.1.4, Python 3.14)"
printf 'services:\n  app:\n    volumes:\n      - %s:/app/src/aegis:ro\n' "$REPO/backend/src/aegis" > "$SCR/src-overlay.yaml"
RDB=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["db"])' "$HR/state/current.json")
step DC "$HR" "$PR" fedge "$RDB" -f "$SCR/src-overlay.yaml" up -d --no-deps --force-recreate --wait app
for i in $(seq 1 "${ROUNDS:-10}"); do
  note "round $i: database stopped, 6 probes, database started, bounded wait for every outage worker's recovery"
  step DC "$HR" "$PR" fedge "$RDB" -f "$SCR/src-overlay.yaml" up -d --no-deps --force-recreate --wait app   # fresh worker-local state per round
  step bash -c "for i in \$(seq 30); do curl -sS --noproxy '*' --cacert '$SCR/server-ca.pem' --resolve 'aegis.test:$PORTR:127.0.0.1' --fail -o /dev/null 'https://aegis.test:$PORTR/readyz' && exit 0; sleep 1; done; exit 1"
  step docker stop "$PR-db-1"
  step bash -c "for i in 1 2 3 4 5 6; do curl -sS --noproxy '*' --cacert '$SCR/server-ca.pem' --resolve 'aegis.test:$PORTR:127.0.0.1' -o /dev/null -w '%{http_code} ' 'https://aegis.test:$PORTR/readyz'; sleep 1; done; echo"
  step docker start "$PR-db-1"
  step python3 -I -B "$REPO/deploy/tests/f064-readiness.py" wait --container "$PR-app-1" --attempts 60 --pause 1 --deadline 120 --call-timeout 10 --curl --noproxy '*' --cacert "$SCR/server-ca.pem" --resolve "aegis.test:$PORTR:127.0.0.1" "https://aegis.test:$PORTR/readyz"
done
step cr stop --all
step bash -c "docker ps -aq --filter label=com.docker.compose.project=$PR | xargs -r docker rm -f; docker volume ls -q --filter label=com.docker.compose.project=$PR | xargs -r docker volume rm; docker network ls -q --filter label=com.docker.compose.project=$PR | xargs -r docker network rm"
echo "MISMATCHES:"; cat "$LOGS/expectations.txt" 2>/dev/null; true
