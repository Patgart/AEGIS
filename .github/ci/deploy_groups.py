# SPDX-License-Identifier: AGPL-3.0-only
"""F-100 (PO-013): the deployment suite runs as three independent groups per architecture.

Every section of deploy/tests/run-deployment-tests.sh belongs to exactly one group or to the
prologue/epilogue that every group runs. A group job passes only if its summary lists exactly its
sections, in order, ending with a completed teardown, so a skipped or missing section cannot pass.
The matrix in deploy.yml must name every group on both architectures.
Run from the repository root with Python 3.11+.
"""
import os
from pathlib import Path
import re
import sys

SUITE = Path("deploy/tests/run-deployment-tests.sh")
WORKFLOW = Path(".github/workflows/deploy.yml")
ALWAYS_FIRST = ("00-environment", "10-build", "15-release-verification", "20-install")
ALWAYS_LAST = ("99-teardown",)
GROUPS = {
    "core": ("25-upgrade", "30-database-principals", "35-containers-and-network", "37-api-preview",
             "38-packaged-preview", "40-serialization-and-interruption", "45-capture-refusal",
             "50-atomic-failure", "55-partial-and-resume", "60-evidence-binding",
             "65-non-atomic-failure-and-recovery", "66-cross-image-restore",
             "68-database-pin-finalization", "69-resolve-preflight", "70-relay-mode",
             "75-internal-ca", "80-acme-local-ca", "85-ipv6", "86-identity-proxy-peer",
             "95-clean-host-official-images"),
    "identity": ("87-edge-integration", "88-identity-integration"),
    "scan": ("90-sbom-and-scan",),
}
RUNNERS = ("ubuntu-24.04", "ubuntu-24.04-arm")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def suite_sections(text):
    return re.findall(r"(?m)^section (\d\d-[a-z0-9-]+)\s*$", text)


def expected(group):
    """Sections of one group in suite order (with IPv6 and scan enabled, as in deploy.yml)."""
    require(group in GROUPS, "Unknown group " + repr(group))
    order = {name: i for i, name in enumerate(full_order())}
    mine = sorted(GROUPS[group], key=order.__getitem__)
    return list(ALWAYS_FIRST) + mine + list(ALWAYS_LAST)


def full_order():
    return sorted(set(ALWAYS_FIRST) | set(ALWAYS_LAST) | {s for v in GROUPS.values() for s in v})


def check_partition(text):
    """Every section in the suite is assigned exactly once; no assigned section is missing."""
    found = suite_sections(text)
    require(len(found) == len(set(found)), "Duplicate section in the suite")
    assigned = list(ALWAYS_FIRST) + list(ALWAYS_LAST) + [s for v in GROUPS.values() for s in v]
    require(len(assigned) == len(set(assigned)), "Section assigned to more than one group")
    require(set(found) == set(assigned),
            "Unassigned or unknown sections: " + ", ".join(sorted(set(found) ^ set(assigned))))
    require(found == sorted(found), "Suite sections out of order")


def check_matrix(text):
    """deploy.yml runs every group on both runners and passes the group to the suite."""
    runners = re.search(r"(?m)^\s+runner: \[([^\]]*)\]", text)
    groups = re.search(r"(?m)^\s+group: \[([^\]]*)\]", text)
    require(runners and groups, "Missing deployment matrix")
    split = lambda m: tuple(x.strip() for x in m[1].split(","))
    require(set(split(runners)) == set(RUNNERS) and len(split(runners)) == len(RUNNERS), "Runner matrix")
    require(set(split(groups)) == set(GROUPS) and len(split(groups)) == len(GROUPS), "Group matrix")
    require("AEGIS_TEST_GROUP=" in text and "include:" not in text and "exclude:" not in text,
            "Group not passed to the suite, or the matrix is filtered")


def check_summary(group, summary, console):
    """A completed group run: exactly its sections, in order, teardown last, suite finished."""
    rows = [line.split()[0] for line in summary.splitlines() if line.strip()]
    require(rows == expected(group), f"{group}: sections {rows} differ from {expected(group)}")
    require(re.search(r"(?m)^done: logs in ", console), f"{group}: suite did not finish")
    require(re.search(r"(?m)^### 00-environment", console) and
            re.search(rf"(?m)^.*section group: {re.escape(group)}$", console),
            f"{group}: the run does not report this group")


def main(argv):
    if argv[1:] == ["static"]:
        check_partition(SUITE.read_text())
        check_matrix(WORKFLOW.read_text())
        print("Deployment groups: every section assigned once; matrix covers",
              len(GROUPS), "groups on", len(RUNNERS), "runners")
    elif len(argv) == 3 and argv[1] == "check":
        root = Path(os.environ["RUNNER_TEMP"])
        check_summary(argv[2], (root / "deploy-logs" / "summary.txt").read_text(),
                      (root / "console.txt").read_text(errors="replace"))
        print("Deployment group", argv[2], "ran exactly", len(expected(argv[2])), "sections")
    else:
        raise SystemExit("usage: deploy_groups.py static | check <group>")


if __name__ == "__main__":
    main(sys.argv)
