#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# R15 evidence (COORD-20261222-PO-007): synthetic cases with mutation controls, then the
# rule on rows written by the real identity code. Run from backend/ with the K1 test
# environment (UV_PROJECT_ENVIRONMENT=<k1 env>) and AEGIS_TEST_PG_DSN pointing at a
# disposable PostgreSQL. Synthetic data only.
#   bash ../docs/architecture/wp-005-evidence/r15/run.sh
set -u
here="$(cd "$(dirname "$0")" && pwd)"
failed=0
echo "== synthetic cases"
python3 -X warn_default_encoding -W error::EncodingWarning -I -B "$here/check_r15.py" || failed=1
probe=(uv run --no-sync pytest -c pyproject.toml --rootdir=. -p no:cacheprovider
  -p identity_tests.conftest --ds=apidev.identity_settings "$here/test_r15_real_events.py")
echo "== rows written by the real identity code (expected: all pass)"
AEGIS_TEST_PG_REQUIRED=1 "${probe[@]}" -v -s -rp > /tmp/r15-probe.out 2>&1 || failed=1
grep -E "^PASSED |^FAILED |^ERROR |^R15 real|[0-9]+ passed|[0-9]+ failed" /tmp/r15-probe.out
echo "== mutation controls on real rows (expected: each makes the probe fail)"
for m in recovery-counts drop-restrictions; do
  out=$(AEGIS_TEST_PG_REQUIRED=1 AEGIS_R15_MUTATION="$m" "${probe[@]}" -q 2>&1 | tail -1)
  case "$out" in
    *failed*) echo "PASS mutation caught: $m ($out)";;
    *) echo "FAIL mutation NOT caught: $m ($out)"; failed=1;;
  esac
done
[ "$failed" = 0 ] && echo "R15 evidence: PASS" || echo "R15 evidence: FAIL"
exit "$failed"
