#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE PROBE runner (WP-004 I3c discovery). Run from backend/ with the K1 test
# environment (UV_PROJECT_ENVIRONMENT=<k1 env>) and AEGIS_TEST_PG_DSN pointing at a disposable
# PostgreSQL (pytest-django creates and drops its own test database). Synthetic data only.
#   bash ../docs/architecture/wp-004-evidence/i3c/probe/run.sh
set -u
here="$(cd "$(dirname "$0")" && pwd)"
probe=(uv run --no-sync pytest -c pyproject.toml --rootdir=. -p no:cacheprovider
  -p identity_tests.conftest --ds=apidev.identity_settings "$here")
failed=0
echo "== probe (expected: all pass)"
AEGIS_TEST_PG_REQUIRED=1 "${probe[@]}" -v -s -rp > /tmp/i3c-probe.out 2>&1
status=$?
grep -E "^PASSED |^FAILED |^ERROR |^K[0-9]+ |[0-9]+ passed|[0-9]+ failed" /tmp/i3c-probe.out
[ "$status" = 0 ] || { echo "FAIL probe (exit $status)"; failed=1; }
mutations=$(python3 -I - "$here/reset_model.py" <<'PY'
import ast, sys
tree = ast.parse(open(sys.argv[1]).read())
for node in ast.walk(tree):
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "MUTATIONS":
        print(" ".join(e.value for e in node.value.elts))
PY
)
echo "== mutation controls (expected: each makes the probe fail): $mutations"
for m in $mutations; do
  out=$(AEGIS_TEST_PG_REQUIRED=1 AEGIS_RESET_PROBE_MUTATION="$m" "${probe[@]}" -q 2>&1 | tail -1)
  case "$out" in
    *failed*) echo "PASS mutation caught: $m ($out)";;
    *) echo "FAIL mutation NOT caught: $m ($out)"; failed=1;;
  esac
done
[ "$failed" = 0 ] && echo "I3c reset probe: PASS" || echo "I3c reset probe: FAIL"
exit "$failed"
