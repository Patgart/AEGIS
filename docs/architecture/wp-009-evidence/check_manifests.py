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
F-071/F-072 correction (COORD-20261222-PO-022, DEC-031/034 D10/D11):
- two stages: "preflight" (R0 to R10, before anything is restored) and "cutover" (preflight plus
  R11 measured on the restored target). Missing R11 evidence never authorises cutover
  (verification-missing);
- R0: the set's origin and expected identity come from a protected operator record outside the
  archive (top-level "operator_record"; an archive cannot vouch for itself, D11);
- strict types: canonical set_id (UUID) and created (UTC), real booleans, valid SHA-256
  digests, explicit supported migration states of the target release;
- R3: actual lock and quiescence observations before and after capture, not only booleans;
- R10: the restore target must suit the kind (D10: full onto a fresh host; database and
  configuration only onto the same installation);
- R11: cluster roles modelled with their attributes and their local and network access
  separately; the bootstrap superuser must work over the local socket and be refused over the
  network; extra roles and attribute drift are refused regardless of order.

Each manifest names the outcome per stage it must produce ("expect": {"preflight": ...,
"cutover": ...}). Exit 1 if any result differs. Malformed input (wrong types, missing fields)
is refused, never accepted.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FORMAT = "aegis-backup/1"
SHA = re.compile(r"[0-9a-f]{64}")
KEY_ID = re.compile(r"[0-9a-f]{16}")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
UTC = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
STAGES = ("preflight", "cutover")
# Schema states the synthetic target release can migrate forward from: every app of the target,
# each at one of the listed states (0 = the app did not exist yet in that release). Nothing else.
SUPPORTED_MIGRATIONS = {"aegis_ops": frozenset({1, 2, 3}), "identity": frozenset({0, 1, 2, 3, 4})}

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
# Cluster roles after reconstruction (db-init/10-aegis-roles.sh, pg_hba.conf): attributes and
# measured access. aegis_bootstrap is the image's superuser (Compose POSTGRES_USER): a LOGIN role
# that must authenticate over the container-local socket and must be refused over the network
# (F-071). pg_hba "local all all trust" lets every role in over the private socket; only the
# two service roles are allowed over the database network. Built-in pg_* roles are excluded
# from the measurement. WP-006 NOLOGIN roles join this table when implemented.
FLAGS = ("login", "superuser", "createrole", "createdb", "replication", "bypassrls")
ACCESS = ("local_auth", "network_auth")
_SERVICE = dict.fromkeys(FLAGS, False) | {"login": True, "local_auth": True, "network_auth": True}
EXPECTED_ROLES = {
    "aegis_bootstrap": dict.fromkeys(FLAGS, True) | {"local_auth": True, "network_auth": False},
    "aegis_migrator": _SERVICE,
    "aegis_app": _SERVICE,
}
MALFORMED = (KeyError, TypeError, AttributeError, ValueError)
REVOCATION = ("sessions_remaining", "pending_second_factors", "open_enrolment", "open_recovery")


class RefusalError(Exception):
    pass


def _strict_true(value: object) -> bool:
    return value is True


def _digest(value: object, refusal: str = "format-unsupported") -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise RefusalError(refusal)
    return value


def _utc(value: object) -> str:
    if not isinstance(value, str) or not UTC.fullmatch(value):
        raise RefusalError("format-unsupported")
    return value


def check_origin(m: dict) -> None:
    """R0 trusted origin (D11): before decryption the archive's digest must equal the protected
    operator record's; after decryption the set's identity must equal the record's."""
    record, obs = m.get("operator_record"), m.get("observed")
    if not isinstance(record, dict) or not isinstance(obs, dict):
        raise RefusalError("origin-unverified")
    expected = record.get("archive_sha256")
    if not isinstance(expected, str) or not SHA.fullmatch(expected):
        raise RefusalError("origin-unverified")
    if obs.get("archive_sha256") != expected:
        raise RefusalError("origin-unverified")


def check_identity(m: dict) -> None:
    record = m["operator_record"]
    for key in ("set_id", "kind", "created"):
        if record.get(key) != m[key]:
            raise RefusalError("set-identity-mismatch")
    if record.get("installation_id") != m["binding"].get("installation_id"):
        raise RefusalError("set-identity-mismatch")


def check_maintenance(binding: dict) -> None:
    """R3: recorded prerequisites (real booleans) and the observations taken under the lock
    before and after capture, with the capture inside that window (D1, D11)."""
    maint = binding.get("maintenance")
    if not isinstance(maint, dict):
        raise RefusalError("inconsistent-set")
    for key, want in MAINTENANCE.items():
        got = maint.get(key)
        if (want is True and not _strict_true(got)) or (want is not True and got != want):
            raise RefusalError("inconsistent-set")
    capture, observations = maint.get("capture"), maint.get("observations")
    if not isinstance(capture, dict) or not isinstance(observations, list):
        raise RefusalError("inconsistent-set")
    phases: dict[str, dict] = {}
    for o in observations:
        if not isinstance(o, dict) or o.get("phase") in phases:
            raise RefusalError("inconsistent-set")
        phases[o.get("phase")] = o
    if set(phases) != {"before-capture", "after-capture"}:
        raise RefusalError("inconsistent-set")
    for o in phases.values():
        quiet = (
            _strict_true(o.get("lock_held"))
            and o.get("journal") == "none"
            and type(o.get("writers")) is int
            and o["writers"] == 0
            and type(o.get("workers")) is int
            and o["workers"] == 0
            and o.get("proxy") == "stopped"
            and o.get("host_mutations") == "blocked"
        )
        if not quiet:
            raise RefusalError("inconsistent-set")
    times = (
        _utc(phases["before-capture"].get("at")),
        _utc(capture.get("started")),
        _utc(capture.get("finished")),
        _utc(phases["after-capture"].get("at")),
    )
    if list(times) != sorted(times):
        raise RefusalError("inconsistent-set")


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
    if not isinstance(m["set_id"], str) or not UUID.fullmatch(m["set_id"]):
        raise RefusalError("format-unsupported")
    _utc(m["created"])
    release, encryption = m.get("release"), m.get("encryption")
    if not isinstance(release, dict) or not isinstance(encryption, dict):
        raise RefusalError("format-unsupported")
    _digest(release.get("manifest_sha256"))
    _digest(encryption.get("recipient_policy_sha256"))
    if "db.dump" in REQUIRED_MEMBERS[kind]:
        if not isinstance(m["database"], dict):
            raise RefusalError("format-unsupported")
        _digest(m["database"].get("toc_sha256"))
        _digest(m["database"].get("acl_sha256"))
    check_identity(m)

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

    # R3 consistency prerequisites and observations of the maintenance window
    check_maintenance(binding)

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
        # R9 schema state: exactly the target's apps, each at an explicitly supported state
        migrations = m["database"].get("migrations")
        if (
            not isinstance(migrations, dict)
            or set(migrations) != set(SUPPORTED_MIGRATIONS)
            or any(
                type(n) is not int or n not in SUPPORTED_MIGRATIONS[app]
                for app, n in migrations.items()
            )
        ):
            raise RefusalError("incompatible-release")

    # R10 target state: no interrupted restore, and a target that suits the kind (D10)
    if obs.get("restore_journal") not in (None, "completed"):
        raise RefusalError("interrupted-restore")
    target = m.get("target")
    if not isinstance(target, dict) or not all(
        type(target.get(k)) is bool for k in ("fresh", "has_database")
    ):
        raise RefusalError("format-unsupported")
    if kind == "full":
        # a fresh installation: no database selected, no installation identity yet
        paired = target["fresh"] and not target["has_database"]
        paired = paired and target.get("installation_id") is None
    else:
        # database or configuration only into the installation they were taken from
        paired = not target["fresh"] and target["has_database"]
        paired = paired and target.get("installation_id") == inst
    if not paired:
        raise RefusalError("inconsistent-pairing")


def _roles(value: object) -> dict[str, dict]:
    """Measured cluster roles by name; every flag and access result a real boolean."""
    if not isinstance(value, list):
        raise RefusalError("verification-invalid")
    roles: dict[str, dict] = {}
    for r in value:
        if not isinstance(r, dict) or set(r) != {"name", *FLAGS, *ACCESS}:
            raise RefusalError("verification-invalid")
        name = r["name"]
        if not isinstance(name, str) or name in roles or name.startswith("pg_"):
            raise RefusalError("verification-invalid")
        if any(type(r[k]) is not bool for k in (*FLAGS, *ACCESS)):
            raise RefusalError("verification-invalid")
        roles[name] = r
    return roles


def check_restored(m: dict) -> None:
    """R11 fresh-install verification before cutover (section 4.5 steps 6-8), measured on the
    restored target for this set."""
    p = m.get("post_restore")
    if p is None:
        raise RefusalError("verification-missing")
    if not isinstance(p, dict) or p.get("set_id") != m["set_id"]:
        raise RefusalError("verification-invalid")
    # ACLs: grants equal the target release's migrated state (both digests well formed)
    acl = _digest(p.get("acl_sha256"), "verification-invalid")
    if acl != _digest(p.get("expected_acl_sha256"), "verification-invalid"):
        raise RefusalError("acl-mismatch")
    # roles: exactly the expected set (no extra role, LOGIN or not) with exactly the expected
    # attributes; access boundaries: network refusals are part of the model
    roles = _roles(p.get("roles"))
    if set(roles) != set(EXPECTED_ROLES):
        raise RefusalError("acl-mismatch")
    for name, want in EXPECTED_ROLES.items():
        got = roles[name]
        if any(got[k] != want[k] for k in FLAGS):
            raise RefusalError("acl-mismatch")
        for k in ACCESS:
            if got[k] != want[k]:
                # an access that must be refused but succeeded is a boundary failure; an access
                # that must succeed but failed is a credential failure
                raise RefusalError("acl-mismatch" if got[k] else "credential-check-failed")
    if "db.dump" in REQUIRED_MEMBERS[m["kind"]]:
        # K1 opens one sealed secret per live-referenced key id with the live ring only
        if set(_ids(m["observed"].get("live_referenced_ids"))) - set(_ids(p.get("k1_opened_ids"))):
            raise RefusalError("credential-check-failed")
        # revocation (D6): no restored session, enrolment or recovery authority remains usable
        if any(type(p.get(k)) is not int or p[k] != 0 for k in REVOCATION):
            raise RefusalError("revocation-incomplete")


def decide(m: dict, stage: str = "preflight") -> str:
    """ "ok" or the refusal class. "preflight" (R0-R10) may start a restore into a new database;
    only "cutover" (R0-R11) may select it."""
    if stage not in STAGES:
        raise ValueError(stage)
    try:
        if not isinstance(m, dict):
            raise RefusalError("format-unsupported")
        check_origin(m)
        check_set(m)
        if stage == "cutover":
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
        expect = m.get("expect")
        got = {stage: decide(m, stage) for stage in STAGES}
        ok = isinstance(expect, dict) and got == expect
        bad += not ok
        verdict = "PASS" if ok else "FAIL"
        shown = " ".join(f"{k}={v}" for k, v in got.items())
        print(f"{verdict} {f.name}: {shown} (expected {expect}) - {m.get('case', '')}")
    print(f"{len(files) - bad}/{len(files)} manifests as expected")
    return 1 if bad or not files else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
