# SPDX-License-Identifier: AGPL-3.0-only
"""Release gate decision logic (ADR-033 r3, F-011, F-014). Pure functions, no database access.

The installer captures an update record (``aegis-update-record/1``) with all writers stopped,
keeps the record on the host and its SHA-256 in two independent places: on the host and in the
installer-owned ``aegis_ops.update_marker`` row (or, for a restored database, in the recovery
attestation). The gate first binds every piece of evidence to this installation, database,
update, image artifact and backup; anything missing, stale, mismatched or unverifiable is
``STOP_UNVERIFIED``. Only then is the database state classified.

Modes:
  ``update``    after a failed (or interrupted) migration job, run from the TARGET image against
                the database being updated.
  ``recovery``  before cutover, run from the PREVIOUS image against a newly restored database
                that carries the installer's recovery attestation.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from aegis.ops.state import META_TABLES

RECORD_FORMAT = "aegis-update-record/1"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
ARTIFACT_FIELDS = ("signed_image_id", "image_id", "release_sha256")

PREVIOUS_EXACT = "PREVIOUS_EXACT"
PREVIOUS_COMPATIBLE = "PREVIOUS_COMPATIBLE"
RESTORED_VERIFIED = "RESTORED_VERIFIED"
RESTORE_REQUIRED = "RESTORE_REQUIRED"
STOP_UNVERIFIED = "STOP_UNVERIFIED"
EXIT_CODES = {
    PREVIOUS_EXACT: 0,
    PREVIOUS_COMPATIBLE: 0,
    RESTORED_VERIFIED: 0,
    RESTORE_REQUIRED: 3,
    STOP_UNVERIFIED: 4,
}

_REQUIRED = (
    ("format",),
    ("update_id",),
    ("installation_id",),
    ("database", "name"),
    ("database", "oid"),
    ("database", "schema"),
    ("previous", "release"),
    ("previous", "image_id"),
    ("previous", "signed_image_id"),
    ("previous", "release_sha256"),
    ("previous", "migrations"),
    ("target", "release"),
    ("target", "image_id"),
    ("target", "signed_image_id"),
    ("target", "release_sha256"),
    ("target", "migrations"),
    ("target", "expand_safe"),
    ("target", "non_atomic"),
    ("state", "applied"),
    ("state", "integrity"),
    ("state", "tables"),
    ("state", "data"),
    ("state", "acl"),
    ("consistency", "writers_stopped"),
    ("consistency", "runtime_sessions"),
    ("backup", "sha256"),
    ("backup", "bytes"),
)


@dataclass
class Decision:
    mode: str
    decision: str
    reasons: list[str] = field(default_factory=list)
    info: dict[str, Any] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.decision]

    def as_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "decision": self.decision, "reasons": self.reasons, **self.info}


def _get(rec: dict[str, Any], path: tuple[str, ...]) -> Any:
    cur: Any = rec
    for key in path:
        cur = cur[key]
    return cur


def parse_record(raw: bytes, host_sha256: str) -> tuple[dict[str, Any] | None, list[str]]:
    """Parse the record and check it against the installer's host-side digest."""
    if not raw:
        return None, ["no update record supplied"]
    digest = hashlib.sha256(raw).hexdigest()
    if not _HEX64.match(host_sha256 or "") or digest != host_sha256:
        return None, ["update record does not match the installer's digest"]
    try:
        rec = json.loads(raw)
        for path in _REQUIRED:
            _get(rec, path)
    except (ValueError, KeyError, TypeError) as exc:
        return None, [f"update record unreadable or incomplete: {type(exc).__name__} {exc}"]
    if rec["format"] != RECORD_FORMAT:
        return None, [f"unsupported record format {rec['format']!r}"]
    return rec, []


def _binding(
    mode: str, rec: dict[str, Any], digest: str, live: dict[str, Any], art: dict[str, Any]
) -> list[str]:
    bad: list[str] = []
    ident = live["identity"]
    cons = rec["consistency"]
    if cons.get("writers_stopped") is not True or cons.get("runtime_sessions") != 0:
        bad.append("record was not captured with application writers stopped")
    if not _HEX64.match(str(rec["backup"]["sha256"])):
        bad.append("record has no verified backup digest")
    if ident["installation_id"] is None or ident["installation_id"] != rec["installation_id"]:
        bad.append(
            f"installation mismatch: database {ident['installation_id']}, "
            f"record {rec['installation_id']}"
        )
    if ident["schema"] != rec["database"]["schema"]:
        bad.append("schema mismatch")

    role = "target" if mode == "update" else "previous"
    recorded = rec[role]
    if art["release"] != recorded["release"]:
        bad.append(
            f"this image is release {art['release']}, record expects {role} release "
            f"{recorded['release']}"
        )
    if sorted(art["migrations"]) != art["manifest_migrations"]:
        bad.append("this image's migration files differ from its release manifest")
    if art["migrations"] != recorded["migrations"]:
        bad.append(f"this image's migration files differ from the recorded {role} artifact")

    update = ident["update"] or {}
    if mode == "update":
        if (ident["database"], ident["database_oid"]) != (
            rec["database"]["name"],
            rec["database"]["oid"],
        ):
            bad.append(
                f"wrong database: {ident['database']} (oid {ident['database_oid']}), record "
                f"{rec['database']['name']} (oid {rec['database']['oid']})"
            )
        if update.get("update_id") != rec["update_id"]:
            bad.append(
                f"stale or foreign record: current update {update.get('update_id')}, "
                f"record {rec['update_id']}"
            )
        elif update.get("record_sha256") != digest:
            bad.append("record digest differs from the one stored with the update marker")
        elif update.get("outcome") is not None:
            bad.append(f"update {rec['update_id']} is already closed ({update['outcome']})")
    else:
        if ident["database_oid"] == rec["database"]["oid"]:
            bad.append("recovery must use a newly restored database, not the updated one")
        attestation = {
            "update_id": rec["update_id"],
            "dump_sha256": rec["backup"]["sha256"],
            "record_sha256": digest,
        }
        if attestation not in ident["recovery"]:
            bad.append("no recovery attestation for this update, record and verified backup")
        if update.get("update_id") != rec["update_id"]:
            bad.append(
                f"restored database is not at this update's recovery point "
                f"(marker {update.get('update_id')})"
            )

    # Migration integrity. Every migration applied at capture carries an integrity hash; if the
    # previous artifact ships that file the hash must be the previous file's (a migration left
    # applied by an earlier compatible update keeps its recorded hash). Every migration applied
    # in the live database must carry the recorded hash, or the target's hash if it was applied
    # since the record.
    prev, tgt = rec["previous"]["migrations"], rec["target"]["migrations"]
    rec_integrity = rec["state"]["integrity"]
    recorded_applied = set(rec["state"]["applied"])
    for name in sorted(recorded_applied):
        if rec_integrity.get(name) is None or (name in prev and rec_integrity[name] != prev[name]):
            bad.append(f"record: applied {name} does not match the previous artifact")
    for name in live["applied"]:
        expected = rec_integrity.get(name) if name in recorded_applied else tgt.get(name)
        actual = live["integrity"].get(name)
        if actual is None:
            bad.append(f"applied {name} has no integrity record")
        elif actual != expected:
            bad.append(f"applied {name} does not match the recorded artifact")
    return bad


def _selected_artifacts(rec: dict[str, Any], selected: dict[str, Any]) -> list[str]:
    """The installer's currently verified releases must be the exact recorded artifacts."""
    bad: list[str] = []
    for role in ("previous", "target"):
        chosen = selected.get(role) or {}
        if chosen.get("release") != rec[role]["release"]:
            bad.append(
                f"selected {role} release {chosen.get('release')} is not the recorded "
                f"{rec[role]['release']}"
            )
        for key in ARTIFACT_FIELDS:
            if chosen.get(key) != rec[role][key]:
                bad.append(f"selected {role} release artifact differs from the record ({key})")
    return bad


def evaluate(
    mode: str,
    raw: bytes,
    host_sha256: str,
    live: dict[str, Any],
    art: dict[str, Any],
    selected: dict[str, Any] | None = None,
) -> Decision:
    """``selected``: the installer's verified previous and target artifacts (release, signed and
    local image id, signed manifest digest). Required; ``None`` stops."""
    if mode not in ("update", "recovery"):
        raise ValueError(mode)
    rec, problems = parse_record(raw, host_sha256)
    if rec is None:
        return Decision(
            mode, STOP_UNVERIFIED, problems, {"action": "start no release; investigate"}
        )
    digest = hashlib.sha256(raw).hexdigest()
    bad = _binding(mode, rec, digest, live, art)
    if selected is None:
        bad.append("no selected release artifacts supplied")
    else:
        bad += _selected_artifacts(rec, selected)
    if bad:
        return Decision(mode, STOP_UNVERIFIED, bad, {"action": "start no release; investigate"})

    state = rec["state"]
    rec_tables: dict[str, str] = state["tables"]
    info: dict[str, Any] = {"update_id": rec["update_id"], "release": art["release"]}

    if mode == "recovery":
        diffs = []
        if live["applied"] != state["applied"] or live["integrity"] != state["integrity"]:
            diffs.append("migrations differ from the recovery point")
        if live["tables"] != rec_tables:
            diffs.append("table shapes differ from the recovery point")
        if live["data"] != state["data"]:
            changed = sorted(t for t in state["data"] if live["data"].get(t) != state["data"][t])
            diffs.append(f"data differs from the recovery point: {changed}")
        acl_diff = sorted(
            k
            for k in set(state["acl"]) | set(live["acl"])
            if state["acl"].get(k) != live["acl"].get(k) and not k.startswith("database:")
        )
        if acl_diff:
            diffs.append(f"ownership or privileges differ from the recovery point: {acl_diff}")
        if state["acl"].get("database:") != live["acl"].get("database:"):
            diffs.append("database ownership or privileges differ from the recovery point")
        if diffs:
            return Decision(mode, STOP_UNVERIFIED, diffs, {**info, "action": "do not cut over"})
        return Decision(
            mode,
            RESTORED_VERIFIED,
            [],
            {
                **info,
                "database": live["identity"]["database"],
                "action": f"cut over to {live['identity']['database']} and start release "
                f"{art['release']}",
            },
        )

    reasons: list[str] = []
    applied = live["applied"]
    missing = sorted(set(state["applied"]) - set(applied))
    extra = sorted(set(applied) - set(state["applied"]))
    if missing:
        reasons.append(f"recorded migrations missing: {missing}")
    changed_shape = sorted(t for t, fp in rec_tables.items() if live["tables"].get(t) != fp)
    if changed_shape:
        reasons.append(f"tables of the previous release changed shape: {changed_shape}")
    changed_data = sorted(
        t
        for t in rec_tables
        if t not in META_TABLES
        and t not in changed_shape
        and live["data"].get(t) != state["data"].get(t)
    )
    if changed_data:
        reasons.append(f"tables of the previous release changed content: {changed_data}")
    changed_acl = sorted(
        k
        for k, v in state["acl"].items()
        if not k.startswith("database:") and live["acl"].get(k) != v
    )
    if changed_acl:
        reasons.append(f"privileges of the previous release changed: {changed_acl}")
    attempted = [m for m in rec["target"]["non_atomic"] if m not in state["applied"]]
    if attempted:
        reasons.append(f"non-atomic migrations may have left side effects: {attempted}")
    not_safe = [m for m in extra if m not in rec["target"]["expand_safe"]]
    if not_safe:
        reasons.append(
            f"applied migrations are not expand-safe for the previous release: {not_safe}"
        )
    info.update(
        {
            "applied_since_record": extra,
            "target_pending": [m for m in rec["target"]["migrations"] if m not in applied],
            "previous_release": rec["previous"]["release"],
        }
    )
    if reasons:
        return Decision(
            mode,
            RESTORE_REQUIRED,
            reasons,
            {
                **info,
                "action": "keep all releases stopped; restore the verified backup into a new "
                "database and pass the recovery gate before cutover",
            },
        )
    if not extra:
        return Decision(
            mode,
            PREVIOUS_EXACT,
            [],
            {
                **info,
                "action": f"previous release {rec['previous']['release']} may start; retry later "
                "with a corrected release",
            },
        )
    return Decision(
        mode,
        PREVIOUS_COMPATIBLE,
        [],
        {
            **info,
            "action": f"previous release {rec['previous']['release']} may start; resume with a "
            "corrected release that keeps the applied migration files unchanged",
        },
    )
