# SPDX-License-Identifier: AGPL-3.0-only
from pathlib import Path
import runpy
import unittest

api = runpy.run_path(str(Path(__file__).with_name("delivery.py")))
level, expected, check = (api[key] for key in ("level", "expected", "check_results"))


class Routing(unittest.TestCase):
    def test_metrics(self):
        metrics = runpy.run_path(str(Path(__file__).with_name("metrics.py")))
        jobs = [{"status": "completed", "conclusion": "success",
                 "started_at": "2026-12-25T10:00:00Z", "completed_at": "2026-12-25T10:05:00Z"}]
        self.assertIn("5.0 elapsed min, 10.0 runner min", metrics["timings"](jobs * 2))
        counts, waits = metrics["reviews"](
            "| COORD-20261225-PO-001 | Review Response | PO → DEV | WP-004 | P0 | Recorded | ok |\n"
            "### COORD-20261225-DEV-098 — request\n2026-12-25 20:09\n"
            "### COORD-20261225-PO-012 — CI review\n2026-12-25T20:52:00Z DEV-098\n")
        self.assertEqual((counts["WP-004"], waits), (1, [43]))

    def test_routes(self):
        doc = ["project/status/DEVELOPER.md"]
        pr = "pull_request"
        self.assertEqual(level("push", "refs/heads/work", False, []), "fast")
        self.assertEqual(level(pr, "", False, doc), "fast")
        self.assertEqual(level(pr, "", True, ["backend/file"]), "integration")
        for paths in ([], ["unknown"], doc + ["old.py"], [".github/workflows/ci.yml"],
                      ["deploy/tests/check.sh"], ["docs/architecture/probe.py"]):
            self.assertEqual(level(pr, "", False, paths), "comprehensive")
        for event in ("workflow_dispatch", "schedule", "push"):
            self.assertEqual(level(event, "refs/heads/main", False, doc), "comprehensive")

    def test_fail_closed(self):
        for expanded in (False, True):
            for tier in ("fast", "integration", "comprehensive"):
                required = expected(tier, expanded)
                results = {k: {"result": "success" if k in required else "skipped"}
                           for k in expected("comprehensive", expanded)}
                check(tier, expanded, results)
                for k in required:
                    for state in ("cancelled", "skipped", "failure", "timed_out"):
                        with self.assertRaises(ValueError):
                            check(tier, expanded, {**results, k: {"result": state}})
                    with self.assertRaises(ValueError):
                        check(tier, expanded, {n: v for n, v in results.items() if n != k})
        with self.assertRaises(ValueError):
            check("", True, {})

    def test_coverage(self):
        self.assertEqual(expected("fast", True), {"quality", "secret-scan"})
        self.assertIn("backend-postgres", expected("integration", True))
        self.assertNotIn("deployment", expected("integration", True))
        self.assertIn("deployment", expected("comprehensive", True))


if __name__ == "__main__":
    unittest.main()
