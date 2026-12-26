# SPDX-License-Identifier: AGPL-3.0-only
"""F-100 (PO-001): per-case completion evidence fails closed on every kind of incomplete evidence."""
import json
from pathlib import Path
import runpy
import unittest

api = runpy.run_path(str(Path(__file__).with_name("deploy_cases.py")))
groups = runpy.run_path(str(Path(__file__).with_name("deploy_groups.py")))
check, parse, normalise = api["check"], api["parse_section"], api["normalise"]
MANIFEST = json.loads(api["MANIFEST"].read_text(encoding="utf-8"))


def step(cmd, outcome="ok", output=()):
    return [f"--- [2026-12-26T00:00:00Z] $ {cmd}", *output, f"--- exit=0 expected==0 {outcome}"]


def manifest_for(logs):
    return {"g": {s: dict(zip(("cases", "results"), map(sorted, parse(lines)))) for s, lines in logs.items()}}


GOOD = {
    "00-environment": step("uname -a") + step("docker version"),
    "88-identity-integration": step("idbrowser /tmp/aegis-browser-ident.AbC123/browser-identity.mjs https://aegis.test:8460")
    + ["14/14 browser identity checks passed", "--- exit=0 expected==0 ok"][:1] + step("cy update fidnext", "ok")
    + step("python3 check-scan.py app linux/amd64", "MISMATCH"),
}


class Cases(unittest.TestCase):
    def test_committed_manifest_matches_the_groups(self):
        for group, sections in MANIFEST.items():
            self.assertEqual(sorted(sections), sorted(groups["expected"](group)), group)
            for name, section in sections.items():
                self.assertTrue(section["cases"], f"{group}/{name} has no cases")
        browser = MANIFEST["identity"]["88-identity-integration"]["results"]
        self.assertIn("9/9 browser session checks passed", browser)      # section 88 Y, real browser
        self.assertTrue(any(c[1] == "MISMATCH" for c in MANIFEST["scan"]["90-sbom-and-scan"]["cases"]))

    def test_normalisation_keeps_identity(self):
        a = "D fpartialfix aegis_r1a2b3c4d_1 exec /home/runner/work/_temp/x linux/amd64 aegistest6123456789abapi"
        b = "D fpartialfix aegis_r9f8e7d6c_1 exec /home/runner/work/_temp/x linux/arm64 aegistestba9876543210api"
        pa = ("aegistest66123456789ab", "aegistest6123456789ab")
        pb = ("aegistest6ba9876543210", "aegistestba9876543210")
        self.assertEqual(normalise(a, pa), normalise(b, pb))
        self.assertIn("Papi", normalise(a, pa))  # a run id starting with 6 keeps the suffix (DEV-100)
        with self.assertRaises(ValueError):
            api["projects_of"](["no project line"])
        self.assertNotEqual(normalise("cy update fidnext"), normalise("cy update fidbroken"))
        self.assertNotEqual(normalise("ci recover"), normalise("ci resolve"))

    def test_complete_evidence_passes(self):
        check("g", manifest_for(GOOD), GOOD)

    def test_incomplete_evidence_fails(self):
        m = manifest_for(GOOD)
        s88 = GOOD["88-identity-integration"]
        bad = {
            "empty section": {**GOOD, "88-identity-integration": []},
            "skipped section": {"00-environment": GOOD["00-environment"]},
            "unexpected section": {**GOOD, "90-sbom-and-scan": step("x")},
            "partial": {**GOOD, "88-identity-integration": s88[:-3]},
            "duplicate": {**GOOD, "00-environment": GOOD["00-environment"] + step("uname -a")},
            "substituted": {**GOOD, "00-environment": step("uname -a") + step("true")},
            "outcome changed": {**GOOD, "88-identity-integration": [l.replace("MISMATCH", "ok") for l in s88]},
            "result line missing": {**GOOD, "88-identity-integration": [l for l in s88 if "checks passed" not in l]},
            "result line short": {**GOOD, "88-identity-integration":
                                  [l.replace("14/14", "13/14") for l in s88]},
            "interrupted": {**GOOD, "00-environment": GOOD["00-environment"] + ["--- [t] $ sleep 9"]},
        }
        for name, logs in bad.items():
            with self.subTest(name), self.assertRaises(ValueError):
                check("g", m, logs)
        with self.assertRaises(ValueError):
            check("other", m, GOOD)
        with self.assertRaises(ValueError):  # a manifest without cases is refused, not trivially met
            check("g", {"g": {"00-environment": {"cases": [], "results": []}}}, {"00-environment": []})


if __name__ == "__main__":
    unittest.main()
