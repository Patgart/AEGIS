#!/usr/bin/env bash
# shellcheck disable=SC2034  # variables are read by the sourced suite helpers and section 88
# SPDX-License-Identifier: AGPL-3.0-only
# Local reproduction of deployment suite section 88 (COORD-20261225-PO-004), as used for the DEV-095
# evidence. Loads the suite's helper definitions (everything before section 00) and runs section 88
# only. Disposable: uses Docker on this host, project prefix lt88, ports 8460/8461/9461.
# Required: REPO (checkout), REL (output of build-fixture-releases.sh), APP_TAG (product image),
# ALLOWED (allowed_signers file for the fixture signing key), NGINX_IMAGE (the suite's pinned nginx).
# Optional browser step: BROOT (dir with node/ and node_modules/ incl. playwright), EXE (Chromium),
# BUSER (unprivileged account); without them the browser step is reported as not run.
set -u
FIXREL=$REL FIXAPP=$APP_TAG
HERE=$REPO/deploy/tests; S=$HERE/run-deployment-tests.sh
WORK=${WORK:-/tmp/lt/w88}; LOGS=${LOGS:-/tmp/lt/l88}; RUN_ID=lt88local0000; PROJECT=lt88
rm -rf "$WORK" "$LOGS"; mkdir -p "$WORK/bootstrap" "$LOGS"
cp "$REPO/deploy/bundle/aegisctl" "$WORK/bootstrap/aegisctl"
END=$(( $(grep -n '^section 00-environment' "$S" | cut -d: -f1) - 1 ))
eval "$(sed -n "53p;56,58p;62,${END}p" "$S" | grep -v '^DIST\|^STOP_AFTER')"
REL=$FIXREL; APP_TAG=$FIXAPP; PRODUCT=$(cat "$REL/PRODUCT_RELEASE")
eval "$(grep -E '^(newca|leaf)\(\)|^  printf .%s\\n. "\$4" > "\$3.ext"' "$S")"
section 00-local
newca "AEGIS test synthetic server CA" "$SCR/server-ca"
leaf aegis.test "$SCR/server-ca" "$SCR/server" $'subjectAltName=DNS:aegis.test\nextendedKeyUsage=serverAuth'
cp "$ALLOWED" "$SCR/allowed_signers"
if [ -n "${BROOT:-}" ] && [ -n "${EXE:-}" ]; then BSTATE=run; BUSER=${BUSER:-nobody}; fi
section 88-identity-integration
. "$HERE/identity-integration.sh"
echo "MISMATCHES:"; cat "$LOGS/expectations.txt" 2>/dev/null; true
