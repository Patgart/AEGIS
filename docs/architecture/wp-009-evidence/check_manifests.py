# SPDX-License-Identifier: AGPL-3.0-only
"""WP-009 discovery (COORD-20261222-PO-015): offline check of the proposed backup manifest rules
R1-R8 (WP-009-backup-discovery.md section 5) against synthetic manifests. Not product code; no
archive, database, key or file is read: each manifest describes a synthetic backup set, and its
"observed" section stands in for what a restore would read from the decrypted members.

Usage: python3 -I -B check_manifests.py [manifest dir]
Each manifest names the refusal it must produce ("expect": "ok" or a refusal class). Exit 1 if
any manifest's result differs from its expectation.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FORMAT = re.compile(r"^aegis-backup/(\d+)$")
SHA = re.compile(r"^[0-9a-f]{64}$")
REQUIRED = ("format", "created", "binding", "members", "database", "keyring", "observed")
TARGET_MIGRATIONS = {"aegis_ops": 3, "identity": 4}  # synthetic target release


def decide(m: dict) -> str:
    # R1 format and sections
    fm = FORMAT.match(str(m.get("format", "")))
    if not fm or fm.group(1) != "1" or any(k not in m for k in REQUIRED):
        return "format-unsupported"
    obs = m["observed"]
    # R2 member set, sizes and digests
    listed = {x["name"]: x for x in m["members"]}
    if set(listed) != set(obs["members"]):
        return "archive-incomplete"
    for name, x in listed.items():
        o = obs["members"][name]
        if not SHA.match(x["sha256"]) or o["bytes"] != x["bytes"]:
            return "archive-incomplete"
        if o["sha256"] != x["sha256"]:
            return "archive-corrupt"
    b = m["binding"]
    # R3 one installation
    if not b["installation_id"] == obs["dump_installation_id"] == obs["config_installation_id"]:
        return "mixed-set"
    # R4 ring and newest reset event agree
    ring = m["keyring"]
    if obs["dump_newest_reset_event"] != ring["marker_event"] or ring["active_id"] != obs["event_key_id"]:
        return "stale-pair"
    # R5 every referenced key present
    have = set(ring["keys"]) | {k for r in ring.get("retired", []) for k in r["keys"]}
    if set(obs["referenced_key_ids"]) - have:
        return "missing-key"
    # R6 no pending activation; declared losses carried with their record
    if ring.get("pending_activation"):
        return "pending-activation"
    if any(not d.get("lost_record") for d in ring.get("declared_lost", [])):
        return "pending-activation"
    # R7 schema state supported by the target release
    if any(n > TARGET_MIGRATIONS.get(app, -1) for app, n in m["database"]["migrations"].items()):
        return "incompatible-release"
    # R8 restore journal
    if obs.get("restore_journal") not in (None, "completed"):
        return "interrupted-restore"
    return "ok"


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent / "manifests"
    bad = 0
    files = sorted(root.glob("*.json"))
    for f in files:
        m = json.loads(f.read_text(encoding="utf-8"))
        got = decide(m)
        ok = got == m.get("expect")
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'} {f.name}: {got} (expected {m.get('expect')}) - {m.get('case', '')}")
    print(f"{len(files) - bad}/{len(files)} manifests as expected")
    return 1 if bad or not files else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
