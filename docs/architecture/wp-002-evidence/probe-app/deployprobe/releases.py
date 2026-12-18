# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - not product code.
# Release manifests. Every release ships the complete list of migrations it knows, the subset of
# its new migrations that are expand-safe (the previous release keeps working when they are
# applied) and the subset that is non-atomic (side effects survive a failure). The migration
# gate (release_gate) compares the live database with these lists and a recorded known state.
BASE = ["probecore.0001_initial"]
R2 = BASE + ["probeupgrade.0001_initial"]
PARTIAL = ["probepartial.0001_event_table", "probepartial.0002_backfill"]

RELEASES = {
    "1": {"migrations": BASE, "expand_safe": [], "non_atomic": []},
    "2": {"migrations": R2, "expand_safe": ["probeupgrade.0001_initial"], "non_atomic": []},
    # 0001 of probefail is atomic and fails as a whole.
    "fail": {"migrations": R2 + ["probefail.0001_initial"], "expand_safe": [], "non_atomic": []},
    # 0001 (expand: new table) commits, 0002 fails. "partialfix" ships a corrected 0002 file under
    # the same name and a byte-identical 0001, so the remaining migration can be resumed.
    "partial": {"migrations": R2 + PARTIAL, "expand_safe": [PARTIAL[0]], "non_atomic": []},
    "partialfix": {"migrations": R2 + PARTIAL, "expand_safe": [PARTIAL[0]], "non_atomic": []},
    # atomic = False: the incompatible rename survives the later failure.
    "nonatomic": {"migrations": R2 + ["probenonatomic.0001_rename"], "expand_safe": [],
                  "non_atomic": ["probenonatomic.0001_rename"]},
}


def apps_for(release: str) -> list[str]:
    labels: list[str] = []
    for name in RELEASES[release]["migrations"]:
        label = name.split(".", 1)[0]
        if label not in labels:
            labels.append(label)
    return labels
