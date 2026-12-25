#!/usr/bin/env bash
# LOCAL HARNESS (evidence only, not part of the product or CI): evaluates the suite's helper lines and
# section 87 from deploy/tests/run-deployment-tests.sh of this checkout on a local Docker engine with
# fixture releases built by build-fixture-releases.sh (FIXTURES, default /tmp/fx3). The helper range is
# found by pattern: lines 56-58 and 62 up to the line before "section 00-environment", and the
# newca/leaf helpers of section 00. COMPOSE selects the Compose binary (default: docker compose).
REPO=${REPO:-/home/user/AEGIS}; HERE=$REPO/deploy/tests; S=$HERE/run-deployment-tests.sh
WORK=/tmp/lt/w87; LOGS=${LOGS:-/tmp/lt/l87}; RUN_ID=lt87local0000; PROJECT=lt87
rm -rf "$WORK" "$LOGS"; mkdir -p "$WORK/bootstrap" "$LOGS"
cp "$REPO/deploy/bundle/aegisctl" "$WORK/bootstrap/aegisctl"
END=$(( $(grep -n '^section 00-environment' "$S" | cut -d: -f1) - 1 ))
eval "$(sed -n "56,58p;62,${END}p" "$S" | grep -v '^DIST\|^STOP_AFTER')"
REL=${FIXTURES:-/tmp/fx3}; APP_TAG=aegis-app-test:b07d2cda8107
eval "$(grep -E '^(newca|leaf)\(\)|^  printf .%s\\n. "\$4" > "\$3.ext"' "$S")"
section 00-local
step docker compose version
newca "AEGIS test synthetic server CA" "$SCR/server-ca"
leaf aegis.test "$SCR/server-ca" "$SCR/server" $'subjectAltName=DNS:aegis.test\nextendedKeyUsage=serverAuth'
cp /tmp/lt/allowed "$SCR/allowed_signers"
eval "$(sed -n '/^section 87-edge-integration/,/^if \[ "\${AEGIS_TEST_SCAN/p' "$S" | sed '$d')"
echo "MISMATCHES:"; cat "$LOGS/expectations.txt" 2>/dev/null; true
