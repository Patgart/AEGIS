# SPDX-License-Identifier: AGPL-3.0-only
"""F-100: deployment group partition, matrix and completion checks fail closed."""
from pathlib import Path
import runpy
import unittest

api = runpy.run_path(str(Path(__file__).with_name("deploy_groups.py")))
ROOT = Path(__file__).resolve().parents[2]
SUITE = (ROOT / "deploy/tests/run-deployment-tests.sh").read_text()
WORKFLOW = (ROOT / ".github/workflows/deploy.yml").read_text()
partition, matrix, summary, expected = (api[k] for k in ("check_partition", "check_matrix",
                                                         "check_summary", "expected"))


def rows(sections):
    return "\n".join(f"{s:36s} ok=1    mismatch=0   info=0" for s in sections) + "\n"


def console(group):
    return f"### 00-environment — started x\n# Psycopg variant: system; stop after section: 99; section group: {group}\ndone: logs in /x\n"


class Groups(unittest.TestCase):
    def test_repository(self):
        partition(SUITE)
        matrix(WORKFLOW)
        union = set()
        for group in api["GROUPS"]:
            union |= set(expected(group))
        self.assertEqual(union, set(api["suite_sections"](SUITE)))

    def test_partition_fails_closed(self):
        for bad in (SUITE + "\nsection 91-new-unassigned\n",                      # unassigned
                    SUITE.replace("section 88-identity-integration\n", ""),       # assigned, missing
                    SUITE + "\nsection 87-edge-integration\n"):                   # duplicate
            with self.assertRaises(ValueError):
                partition(bad)

    def test_matrix_fails_closed(self):
        for bad in (WORKFLOW.replace("group: [core, identity, scan]", "group: [core, identity]"),
                    WORKFLOW.replace("runner: [ubuntu-24.04, ubuntu-24.04-arm]", "runner: [ubuntu-24.04]"),
                    WORKFLOW.replace("group: [core, identity, scan]", "group: [core, identity, scan]\n        exclude: []"),
                    WORKFLOW.replace('AEGIS_TEST_GROUP="$GROUP"', ""),
                    WORKFLOW.replace("group: [core, identity, scan]", "")):
            with self.assertRaises(ValueError):
                matrix(bad)

    def test_summary(self):
        for group in api["GROUPS"]:
            want = expected(group)
            summary(group, rows(want), console(group))
            bad = [rows(want[:-1]),                                  # teardown missing
                   rows([s for s in want if s != want[-2]]),         # a group section skipped
                   rows(want[:2] + [want[3], want[2]] + want[4:]),   # out of order
                   rows(want + ["91-extra"]),                        # unexpected section
                   ""]                                               # no summary
            for text in bad:
                with self.assertRaises(ValueError):
                    summary(group, text, console(group))
            with self.assertRaises(ValueError):
                summary(group, rows(want), console(group).replace("done: logs in /x\n", ""))
            other = next(g for g in api["GROUPS"] if g != group)
            with self.assertRaises(ValueError):
                summary(group, rows(want), console(other))
        with self.assertRaises(ValueError):
            expected("all")


if __name__ == "__main__":
    unittest.main()
