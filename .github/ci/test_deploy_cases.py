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


def step(cmd, outcome="ok", output=(), expected="=0"):
    return [f"--- [2026-12-26T00:00:00Z] $ {cmd}", *output, f"--- exit=0 expected={expected} {outcome}"]


def manifest_for(logs):
    return {"g": {s: dict(zip(("cases", "results"), map(sorted, parse(lines)))) for s, lines in logs.items()}}


GOOD = {
    "00-environment": step("uname -a") + step("docker version"),
    "88-identity-integration": step("idbrowser /tmp/aegis-browser-ident.AbC123/browser-identity.mjs https://aegis.test:8460")
    + ["14/14 browser identity checks passed", "--- exit=0 expected==0 ok"][:1] + step("cy update fidnext", "ok")
    + step("python3 check-scan.py app linux/amd64", "MISMATCH")
    + step("y_browser y-old check 401") + step("curl -s -o /dev/null -w %{http_code} --max-time 5 https://aegis.test:8465/")
    + step("aegisctl identity init", expected="=4"),
}


class Cases(unittest.TestCase):
    def test_committed_manifest_matches_the_groups(self):
        for group, sections in MANIFEST.items():
            self.assertEqual(sorted(sections), sorted(groups["expected"](group)), group)
            for name, section in sections.items():
                self.assertTrue(section["cases"], f"{group}/{name} has no cases")
        browser = MANIFEST["identity"]["88-identity-integration"]["results"]
        self.assertIn("9/9 browser session checks passed", browser)      # section 88 Y, real browser
        self.assertTrue(any(c[1] == "=0 MISMATCH" for c in MANIFEST["scan"]["90-sbom-and-scan"]["cases"]))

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
        # F-100 (PO-002): semantic numbers are part of the case, digests with letters are not.
        self.assertNotEqual(normalise("y_browser y-old check 401"), normalise("y_browser y-old check 200"))
        self.assertNotEqual(normalise("curl --max-time 5 x:8465"), normalise("curl --max-time 50 x:8465"))
        self.assertNotEqual(normalise("cmp 1234567 7654321"), normalise("cmp 7654321 1234567"))
        self.assertEqual(normalise("key 0a1b2c3d4e5f"), normalise("key ffeedd001122"))
        # recorded container start times differ per run; the date shape alone is not a number rule
        self.assertEqual(normalise("same_value w 2026-12-26T08:24:59.702695884Z running"),
                         normalise("same_value w 2026-12-26T08:31:52.425457086Z running"))
        self.assertNotEqual(normalise("ttl 2026-12-26"), normalise("ttl 2026-12-27"))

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
            "status substituted (PO-002 replay)": {
                **GOOD, "88-identity-integration": [l.replace("check 401", "check 200") for l in s88]},
            "expected exit changed": {
                **GOOD, "88-identity-integration": [l.replace("expected==4 ok", "expected==0 ok") for l in s88]},
            "port substituted": {**GOOD, "88-identity-integration": [l.replace(":8465/", ":8466/") for l in s88]},
            "interrupted": {**GOOD, "00-environment": GOOD["00-environment"] + ["--- [t] $ sleep 9"]},
        }
        for name, logs in bad.items():
            with self.subTest(name), self.assertRaises(ValueError):
                check("g", m, logs)
        with self.assertRaises(ValueError):
            check("other", m, GOOD)
        with self.assertRaises(ValueError):  # a manifest without cases is refused, not trivially met
            check("g", {"g": {"00-environment": {"cases": [], "results": []}}}, {"00-environment": []})


class Replay(unittest.TestCase):
    """PO-002 negative replay on the committed manifest: the identity group's own section 88 cases
    with the reviewed substitution (``check 401`` -> ``check 200``) are refused."""

    def test_manifest_keeps_the_status_and_exit_condition(self):
        s88 = MANIFEST["identity"]["88-identity-integration"]["cases"]
        target = [c for c in s88 if c[2] == "y_browser y-old check 401"]
        self.assertTrue(target, "the manifest has no y-old 401 check")
        self.assertTrue({c[1] for c in s88} >= {"=0 ok", "=4 ok"})
        # Labels are cut at 100 characters, so the replay uses the cases with complete labels.
        cases = sorted(c for c in s88 if len(c[2]) < 100)
        manifest = {"identity": {"88-identity-integration": {"cases": cases, "results": []}}}
        keep = [line for _id, outcome, label in cases
                for line in step(label, outcome.split()[1], expected=outcome.split()[0])]
        check("identity", manifest, {"88-identity-integration": keep})  # the faithful replay passes
        for old, new in (("check 401", "check 200"), ("expected==4 ok", "expected==0 ok")):
            replay = [l.replace(old, new) for l in keep]
            self.assertNotEqual(replay, keep, old)
            with self.subTest(old), self.assertRaises(ValueError) as caught:
                check("identity", manifest, {"88-identity-integration": replay})
            self.assertIn("missing", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
