# SPDX-License-Identifier: AGPL-3.0-only
"""WP-009 discovery (COORD-20261222-PO-015, corrected for F-070 under COORD-20261222-PO-018):
offline check of the proposed backup set rules R1-R11 (WP-009-backup-discovery.md section 5)
against synthetic manifests. Not product code; no archive, database, key or file is read: each
manifest describes a synthetic backup set. Its "observed" section stands in for what a restore
would read from the authenticated, decrypted container (member list as found, dump facts, the
key ring as found in keyring.tar), and its optional "post_restore" section for what the
fresh-install verification (section 4.5, R11) would measure before cutover.

Completeness is decided against the member set REQUIRED for the backup kind, never against the
manifest's own list: a manifest that omits a member and an archive that omits the same member
agree with each other but not with the kind (F-070).

Usage: python3 -I -B check_manifests.py [manifest dir]
Each manifest names the outcome it must produce ("expect": "ok" or a refusal class). Exit 1 if
any manifest's result differs from its expectation. Malformed input (wrong types, missing
fields) is refused as format-unsupported, never accepted.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FORMAT = "aegis-backup/1"
SHA = re.compile(r"^[0-9a-f]{64}$")
KEY_ID = re.compile(r"^[0-9a-f]{16}$")
TARGET_MIGRATIONS = {"aegis_ops": 3, "identity": 4}  # synthetic target release

# Required, unique members per backup kind (section 4.3). Nothing else may be present.
REQUIRED_MEMBERS = {
    "full": ("db.dump", "config.tar", "keyring.tar", "caddy.tar"),
    "database": ("db.dump", "keyring.tar"),
    "configuration": ("config.tar",),
}
# Sections each kind must carry (besides format, kind, set_id, created, binding, members, observed).
KIND_SECTIONS = {
    "full": ("database", "keyring"),
    "database": ("database", "keyring"),
    "configuration": (),
}
# Consistency prerequisites recorded by the backup (DEC-031/034 D1); every one must hold.
MAINTENANCE = {
    "installer_lock": True,
    "journal": "none",
    "writers_stopped": True,
    "workers_quiesced": True,
    "proxy_stopped": True,
    "host_mutations_blocked": True,
}
LOGIN_ROLES = ["aegis_app", "aegis_migrator"]  # db-init/10-aegis-roles.sh
MALFORMED = (KeyError, TypeError, AttributeError, ValueError)
REVOCATION = ("sessions_remaining", "pending_second_factors", "open_enrolment", "open_recovery")


class RefusalError(Exception):
    pass


def _ids(value: object) -> list[str]:
    if not isinstance(value, list) or not all(
        isinstance(k, str) and KEY_ID.fullmatch(k) for k in value
    ):
        raise RefusalError("format-unsupported")
    return value


def _members(value: object) -> list[tuple[str, int, str]]:
    if not isinstance(value, list):
        raise RefusalError("format-unsupported")
    out = []
    for x in value:
        if not isinstance(x, dict) or set(x) != {"name", "bytes", "sha256"}:
            raise RefusalError("format-unsupported")
        n, b, s = x["name"], x["bytes"], x["sha256"]
        if not isinstance(n, str) or type(b) is not int or b < 0 or not isinstance(s, str):
            raise RefusalError("format-unsupported")
        out.append((n, b, s))
    return out


def _ring(r: object) -> tuple[str, list[str], dict[str, list[str]]]:
    """(active id, live ids, historical ids by attempt) of a ring description."""
    if not isinstance(r, dict) or not isinstance(r.get("active_id"), str):
        raise RefusalError("format-unsupported")
    live = _ids(r.get("live_ids"))
    hist_list = r.get("historical")
    if not isinstance(hist_list, list):
        raise RefusalError("format-unsupported")
    hist: dict[str, list[str]] = {}
    for h in hist_list:
        if not isinstance(h, dict) or not isinstance(h.get("attempt"), str) or h["attempt"] in hist:
            raise RefusalError("format-unsupported")
        hist[h["attempt"]] = _ids(h.get("ids"))
    return r["active_id"], live, hist


def check_set(m: dict) -> None:
    # R1 format, kind and the sections that kind needs
    if not isinstance(m, dict) or m.get("format") != FORMAT:
        raise RefusalError("format-unsupported")
    kind = m.get("kind")
    if kind not in REQUIRED_MEMBERS:
        raise RefusalError("format-unsupported")
    for section in ("set_id", "created", "binding", "members", "observed", *KIND_SECTIONS[kind]):
        if section not in m:
            raise RefusalError("format-unsupported")
    obs, binding = m["observed"], m["binding"]
    if not isinstance(obs, dict) or not isinstance(binding, dict):
        raise RefusalError("format-unsupported")

    # R2 member set: unique names, exactly the kind's required set, in the manifest AND as read
    listed, found = _members(m["members"]), _members(obs.get("members"))
    for entries in (listed, found):
        names = [n for n, _, _ in entries]
        if len(names) != len(set(names)):
            raise RefusalError("archive-duplicate")
    required = set(REQUIRED_MEMBERS[kind])
    for entries in (listed, found):
        names = {n for n, _, _ in entries}
        if names - required:
            raise RefusalError("archive-unexpected")
        if required - names:
            raise RefusalError("archive-incomplete")
    by_name = {n: (b, s) for n, b, s in found}
    for n, b, s in listed:
        if not SHA.match(s) or by_name[n][0] != b:
            raise RefusalError("archive-incomplete")
        if by_name[n][1] != s:
            raise RefusalError("archive-corrupt")

    # R3 consistency prerequisites of the maintenance window
    maint = binding.get("maintenance")
    if not isinstance(maint, dict) or any(maint.get(k) != v for k, v in MAINTENANCE.items()):
        raise RefusalError("inconsistent-set")

    # R4 one installation across every part the kind contains
    inst = binding.get("installation_id")
    parts = []
    if "db.dump" in required:
        parts.append(obs.get("dump_installation_id"))
    if "config.tar" in required:
        parts.append(obs.get("config_installation_id"))
    if not isinstance(inst, str) or any(p != inst for p in parts):
        raise RefusalError("mixed-set")

    if "keyring.tar" in required:
        ring = m["keyring"]
        active, live, hist = _ring(ring)
        # R5 the ring and the newest completed reset event in the dump are one pair
        newest, event_key = obs.get("dump_newest_reset_event"), obs.get("event_key_id")
        if newest != ring.get("marker_event") or event_key != active:
            raise RefusalError("stale-pair")
        # R6 live custody is separate from historical custody, and the ring found in
        # keyring.tar is the one the manifest describes
        o_active, o_live, o_hist = _ring(obs.get("keyring"))
        if (o_active, sorted(o_live), {a: sorted(v) for a, v in o_hist.items()}) != (
            active,
            sorted(live),
            {a: sorted(v) for a, v in hist.items()},
        ):
            raise RefusalError("keyring-mismatch")
        historical = [k for v in hist.values() for k in v]
        unique = len(live) == len(set(live)) and len(historical) == len(set(historical))
        if not unique or set(live) & set(historical):
            raise RefusalError("keyring-inconsistent")
        if active not in live:
            raise RefusalError("active-key-not-live")
        # R7 live credentials only from the live ring; historical records from live or historical
        live_refs = _ids(obs.get("live_referenced_ids"))
        hist_refs = _ids(obs.get("historical_referenced_ids"))
        if set(live_refs) - set(live) or set(hist_refs) - set(live) - set(historical):
            raise RefusalError("missing-key")
        # R8 no pending activation; declared losses carried with their lost record
        pending, declared = ring.get("pending_activation"), ring.get("declared_lost")
        if not isinstance(pending, list) or not isinstance(declared, list):
            raise RefusalError("format-unsupported")
        if pending or any(not isinstance(d, dict) or not d.get("lost_record") for d in declared):
            raise RefusalError("pending-activation")

    if "db.dump" in required:
        # R9 schema state supported by the target release
        migrations = m["database"].get("migrations") if isinstance(m["database"], dict) else None
        if not isinstance(migrations, dict) or any(
            type(n) is not int or n > TARGET_MIGRATIONS.get(app, -1)
            for app, n in migrations.items()
        ):
            raise RefusalError("incompatible-release")

    # R10 restore journal of the target
    if obs.get("restore_journal") not in (None, "completed"):
        raise RefusalError("interrupted-restore")


def check_restored(m: dict) -> None:
    """R11 fresh-install verification before cutover (section 4.5 steps 6-8)."""
    p = m["post_restore"]
    if not isinstance(p, dict):
        raise RefusalError("format-unsupported")
    # ACLs and roles: grants equal the target release's migrated state; only the installer's
    # roles can log in
    acl = p.get("acl_sha256")
    if not isinstance(acl, str) or acl != p.get("expected_acl_sha256"):
        raise RefusalError("acl-mismatch")
    if p.get("login_roles") != LOGIN_ROLES or p.get("nologin_roles_missing") != []:
        raise RefusalError("acl-mismatch")
    # credentials: each login role authenticates with the restored secret; K1 opens one sealed
    # secret per live-referenced key id
    if p.get("role_auth") != {"aegis_app": True, "aegis_migrator": True}:
        raise RefusalError("credential-check-failed")
    if set(_ids(m["observed"].get("live_referenced_ids", []))) - set(_ids(p.get("k1_opened_ids"))):
        raise RefusalError("credential-check-failed")
    # revocation (D6): no restored session, enrolment or recovery authority remains usable
    if any(type(p.get(k)) is not int or p[k] != 0 for k in REVOCATION):
        raise RefusalError("revocation-incomplete")


def decide(m: dict) -> str:
    try:
        check_set(m)
        if "post_restore" in m:
            check_restored(m)
    except RefusalError as r:
        return str(r)
    except MALFORMED:
        return "format-unsupported"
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
        verdict = "PASS" if ok else "FAIL"
        print(f"{verdict} {f.name}: {got} (expected {m.get('expect')}) - {m.get('case', '')}")
    print(f"{len(files) - bad}/{len(files)} manifests as expected")
    return 1 if bad or not files else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
