#!/usr/bin/env bash
# LOCAL HARNESS (evidence only, not part of the product or CI): evaluates the suite's helper lines and
# sections from deploy/tests/run-deployment-tests.sh at this revision on a local Docker engine with
# fixture releases built by build-fixture-releases.sh (REL=/tmp/fx2). Line ranges match this revision.
# local harness: suite helpers + section 87 verbatim (scratch)
REPO=/home/user/AEGIS; HERE=$REPO/deploy/tests; S=$HERE/run-deployment-tests.sh
WORK=/tmp/lt/w87; LOGS=/tmp/lt/l87; RUN_ID=lt87local0000; PROJECT=lt87
rm -rf "$WORK" "$LOGS"; mkdir -p "$WORK/bootstrap" "$LOGS"
cp "$REPO/deploy/bundle/aegisctl" "$WORK/bootstrap/aegisctl"
eval "$(sed -n '56,58p;62,325p' "$S" | grep -v '^DIST\|^STOP_AFTER')"
REL=/tmp/fx2; APP_TAG=aegis-app-test:b07d2cda8107
eval "$(sed -n "494,496p" "$S")"
section 00-local
newca "AEGIS test synthetic server CA" "$SCR/server-ca"
leaf aegis.test "$SCR/server-ca" "$SCR/server" $'subjectAltName=DNS:aegis.test\nextendedKeyUsage=serverAuth'
cp /tmp/lt/allowed "$SCR/allowed_signers"
eval "$(sed -n '/^section 87-edge-integration/,/^if \[ "\${AEGIS_TEST_SCAN/p' "$S" | sed '$d')"
echo "MISMATCHES:"; cat "$LOGS/expectations.txt" 2>/dev/null
