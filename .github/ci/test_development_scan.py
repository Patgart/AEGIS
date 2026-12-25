# SPDX-License-Identifier: AGPL-3.0-only
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

gate = runpy.run_path(str(Path(__file__).with_name("development_scan.py")))
row = "High       CVE-1   lib 1 type=deb fix=wont-fix disposition=MISSING"
block = ["artifact: pinned platform: linux/amd64",
         'grype db: {"valid":true,"built":"now","schemaVersion":"v6"}',
         row, "fixable Critical/High: 0; without in-scope disposition: 1"]


class DevelopmentGate(unittest.TestCase):
    def test_exact_set(self):
        found = {}
        for label in gate["LABELS"]:
            cmd = (f"python3 /deploy/security/check-scan.py /{label}.grype.json "
                   "/deploy/security/vulnerability-dispositions.json pinned linux/amd64 system")
            found.update(gate["records"](["--- [now] $ " + cmd, *block, gate["FAIL"]], "linux/amd64"))
        baseline = {k: v[1] for k, v in found.items()}
        failures = [v[0] for v in found.values()]
        compare = gate["compare"]
        compare(found, baseline, failures)
        for bad in (failures[:-1], failures + ["unrelated"], failures + failures[:1]):
            self.assertRaises(ValueError, compare, found, baseline, bad)
        self.assertRaises(ValueError, compare, {}, baseline, [])
        for old, new in (("High ", "Critical "), ("CVE-1", "CVE-2"), ("lib 1", "lib 2"),
                         ("wont-fix", "fixed"), ("pinned", "other"), ("MISSING", "ignored")):
            changed = gate["fingerprint"]([s.replace(old, new) for s in block], "linux/amd64")
            self.assertRaises(ValueError, compare, found, dict(baseline, **{"image-db": changed}), failures)

    def test_reports(self):
        match = {"artifact": {"name": "lib", "version": "1", "type": "deb"},
                 "vulnerability": {"severity": "High", "id": "CVE-1", "fix": {"state": "wont-fix"}}}
        gate["validate_report"]({"matches": [match]}, block)
        for bad in ([], [match, match]):
            self.assertRaises(ValueError, gate["validate_report"], {"matches": bad}, block)
        for bad in (block[:-1], block[1:], [s.replace("true", "false") for s in block]):
            self.assertRaises(ValueError, gate["fingerprint"], bad, "linux/amd64")
        self.assertRaises(ValueError, gate["fingerprint"], block, "linux/arm64")

    def test_strict_context(self):
        for event, base, head in (("push", "", ""), ("workflow_dispatch", "", ""),
                                  ("pull_request", "main", "ci/wp-004-delivery"),
                                  ("pull_request", "claude/project-thread-phgq1p", "feature/wp-075")):
            with patch.dict(os.environ, RUNNER_TEMP=".", RUNNER_ARCH="X64", GITHUB_EVENT_NAME=event,
                            GITHUB_BASE_REF=base, GITHUB_HEAD_REF=head):
                self.assertRaisesRegex(ValueError, "Strict release", gate["main"])


if __name__ == "__main__":
    unittest.main()
