# SPDX-License-Identifier: AGPL-3.0-only
"""Unit tests of the release gate decision logic (ADR-033 r3). Synthetic records only.

The deployment suite (deploy/tests) exercises the same gate against real PostgreSQL databases;
these tests pin every binding and classification rule without a database.
"""

import copy
import hashlib
import json
from typing import Any

import pytest

from aegis.ops import gate

H = {n: hashlib.sha256(n.encode()).hexdigest() for n in ("m1", "m2", "m3", "m2fix")}
UPDATE_ID = "00000000-0000-4000-8000-000000000001"
INSTALL_ID = "00000000-0000-4000-8000-0000000000aa"
TABLES = {"app_item": "shape-1", "django_migrations": "shape-m", "aegis_migration_integrity": "i"}
DATA = {
    "app_item": {"rows": 3, "md5": "d1"},
    "django_migrations": {"rows": 1, "md5": "dm"},
    "aegis_migration_integrity": {"rows": 1, "md5": "di"},
}
ACL = {
    "database:": "aegis_bootstrap {aegis_bootstrap=CTc/aegis_bootstrap}",
    "relation:aegis.app_item": "r aegis_migrator {aegis_app=arwd/aegis_migrator}",
}


def record(**over: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "format": gate.RECORD_FORMAT,
        "update_id": UPDATE_ID,
        "installation_id": INSTALL_ID,
        "database": {"name": "aegis", "oid": 16384, "schema": "aegis"},
        "previous": {
            "release": "r1",
            "image_id": "sha256:" + "a" * 64,
            "signed_image_id": "sha256:" + "a" * 64,
            "release_sha256": "1" * 64,
            "migrations": {"app.0001": H["m1"]},
            "expand_safe": [],
            "non_atomic": [],
        },
        "target": {
            "release": "r2",
            "image_id": "sha256:" + "b" * 64,
            "signed_image_id": "sha256:" + "b" * 64,
            "release_sha256": "2" * 64,
            "migrations": {"app.0001": H["m1"], "app.0002": H["m2"]},
            "expand_safe": ["app.0002"],
            "non_atomic": [],
        },
        "state": {
            "applied": ["app.0001"],
            "integrity": {"app.0001": H["m1"]},
            "tables": dict(TABLES),
            "data": copy.deepcopy(DATA),
            "acl": dict(ACL),
        },
        "consistency": {"writers_stopped": True, "runtime_sessions": 0},
        "backup": {"sha256": "c" * 64, "bytes": 1234, "toc_sha256": "d" * 64},
    }
    rec.update(over)
    return rec


def encode(rec: dict[str, Any]) -> tuple[bytes, str]:
    raw = json.dumps(rec, sort_keys=True).encode()
    return raw, hashlib.sha256(raw).hexdigest()


def live(digest: str, **over: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "identity": {
            "database": "aegis",
            "schema": "aegis",
            "database_oid": 16384,
            "installation_id": INSTALL_ID,
            "update": {"update_id": UPDATE_ID, "record_sha256": digest, "outcome": None},
            "recovery": [],
        },
        "applied": ["app.0001"],
        "integrity": {"app.0001": H["m1"]},
        "tables": dict(TABLES),
        "data": copy.deepcopy(DATA),
        "acl": dict(ACL),
    }
    state.update(over)
    return state


def artifact(release: str = "r2", migrations: dict[str, str] | None = None) -> dict[str, Any]:
    files = migrations if migrations is not None else {"app.0001": H["m1"], "app.0002": H["m2"]}
    return {
        "release": release,
        "migrations": files,
        "manifest_migrations": sorted(files),
        "expand_safe": [],
        "non_atomic": [],
    }


def selected(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        role: {k: rec[role][k] for k in ("release", *gate.ARTIFACT_FIELDS)}
        for role in ("previous", "target")
    }


def run_update(
    rec: dict[str, Any] | None = None, lv: Any = None, art: Any = None, sel: Any = None
) -> gate.Decision:
    rec = rec or record()
    raw, digest = encode(rec)
    return gate.evaluate(
        "update",
        raw,
        digest,
        lv(digest) if callable(lv) else (lv or live(digest)),
        art or artifact(),
        sel(rec) if callable(sel) else (sel or selected(rec)),
    )


def test_nothing_applied_allows_previous_exact() -> None:
    d = run_update()
    assert (d.decision, d.exit_code, d.reasons) == (gate.PREVIOUS_EXACT, 0, [])


def test_expand_safe_migration_allows_previous_compatible() -> None:
    def lv(dg: str) -> dict[str, Any]:
        return live(
            dg,
            applied=["app.0001", "app.0002"],
            integrity={"app.0001": H["m1"], "app.0002": H["m2"]},
        )

    d = run_update(lv=lv)
    assert d.decision == gate.PREVIOUS_COMPATIBLE
    assert d.info["applied_since_record"] == ["app.0002"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"data": {**DATA, "app_item": {"rows": 3, "md5": "changed"}}}, "changed content"),
        ({"tables": {**TABLES, "app_item": "shape-2"}}, "changed shape"),
        ({"applied": [], "integrity": {}}, "recorded migrations missing"),
        ({"acl": {**ACL, "relation:aegis.app_item": "r aegis_migrator {}"}}, "privileges"),
    ],
)
def test_incompatible_state_requires_restore(change: dict[str, Any], reason: str) -> None:
    d = run_update(lv=lambda dg: live(dg, **change))
    assert d.decision == gate.RESTORE_REQUIRED and d.exit_code == 3
    assert any(reason in r for r in d.reasons), d.reasons


def test_meta_tables_may_change_without_restore() -> None:
    data = {
        **DATA,
        "django_migrations": {"rows": 2, "md5": "x"},
        "aegis_migration_integrity": {"rows": 2, "md5": "y"},
    }
    d = run_update(lv=lambda dg: live(dg, data=data))
    assert d.decision == gate.PREVIOUS_EXACT


def test_non_expand_safe_and_non_atomic_require_restore() -> None:
    rec = record()
    rec["target"]["expand_safe"] = []
    rec["target"]["non_atomic"] = ["app.0002"]

    def lv(dg: str) -> dict[str, Any]:
        return live(
            dg,
            applied=["app.0001", "app.0002"],
            integrity={"app.0001": H["m1"], "app.0002": H["m2"]},
        )

    d = run_update(rec, lv)
    assert d.decision == gate.RESTORE_REQUIRED
    assert any("not expand-safe" in r for r in d.reasons)
    # A recorded non-atomic migration that is not applied may still have left side effects.
    rec2 = record()
    rec2["target"]["non_atomic"] = ["app.0002"]
    d2 = run_update(rec2)
    assert d2.decision == gate.RESTORE_REQUIRED
    assert any("non-atomic" in r for r in d2.reasons)


def _stop(d: gate.Decision, text: str) -> None:
    assert d.decision == gate.STOP_UNVERIFIED and d.exit_code == 4, d.as_dict()
    assert any(text in r for r in d.reasons), d.reasons


def test_missing_tampered_and_malformed_records_stop() -> None:
    _stop(gate.evaluate("update", b"", "0" * 64, live("x"), artifact()), "no update record")
    raw, digest = encode(record())
    _stop(
        gate.evaluate("update", raw + b" ", digest, live(digest), artifact()),
        "does not match the installer's digest",
    )
    _stop(
        gate.evaluate("update", raw, "not-a-digest", live(digest), artifact()),
        "does not match the installer's digest",
    )
    bad = json.dumps({"format": gate.RECORD_FORMAT}).encode()
    _stop(
        gate.evaluate("update", bad, hashlib.sha256(bad).hexdigest(), live("x"), artifact()),
        "unreadable or incomplete",
    )
    other = record(format="aegis-update-record/0")
    raw2, d2 = encode(other)
    _stop(gate.evaluate("update", raw2, d2, live(d2), artifact()), "unsupported record format")


@pytest.mark.parametrize(
    ("ident_change", "text"),
    [
        ({"installation_id": "00000000-0000-4000-8000-0000000000bb"}, "installation mismatch"),
        ({"installation_id": None}, "installation mismatch"),
        ({"database": "aegis_r1"}, "wrong database"),
        ({"database_oid": 99999}, "wrong database"),
        ({"schema": "public"}, "schema mismatch"),
    ],
)
def test_foreign_or_wrong_database_stops(ident_change: dict[str, Any], text: str) -> None:
    def lv(dg: str) -> dict[str, Any]:
        state = live(dg)
        state["identity"].update(ident_change)
        return state

    _stop(run_update(lv=lv), text)


def test_stale_record_and_marker_binding_stop() -> None:
    def stale(dg: str) -> dict[str, Any]:
        state = live(dg)
        state["identity"]["update"] = {
            "update_id": "00000000-0000-4000-8000-000000000002",
            "record_sha256": dg,
            "outcome": None,
        }
        return state

    _stop(run_update(lv=stale), "stale or foreign record")

    def other_digest(dg: str) -> dict[str, Any]:
        state = live(dg)
        state["identity"]["update"]["record_sha256"] = "e" * 64
        return state

    _stop(run_update(lv=other_digest), "stored with the update marker")

    def closed(dg: str) -> dict[str, Any]:
        state = live(dg)
        state["identity"]["update"]["outcome"] = "completed"
        return state

    _stop(run_update(lv=closed), "already closed")


def test_capture_without_writers_stopped_stops() -> None:
    _stop(
        run_update(record(consistency={"writers_stopped": True, "runtime_sessions": 1})),
        "writers stopped",
    )
    _stop(run_update(record(backup={"sha256": "", "bytes": 1})), "backup digest")


def test_wrong_artifact_stops() -> None:
    _stop(run_update(art=artifact(release="r3")), "record expects target release")
    _stop(
        run_update(art=artifact(migrations={"app.0001": H["m1"], "app.0002": H["m2fix"]})),
        "differ from the recorded target artifact",
    )
    art = artifact()
    art["manifest_migrations"] = ["app.0001"]
    _stop(run_update(art=art), "differ from its release manifest")


def test_applied_migration_integrity_is_bound_to_recorded_artifacts() -> None:
    def no_row(dg: str) -> dict[str, Any]:
        return live(dg, applied=["app.0001", "app.0002"], integrity={"app.0001": H["m1"]})

    _stop(run_update(lv=no_row), "has no integrity record")

    def other_file(dg: str) -> dict[str, Any]:
        return live(dg, integrity={"app.0001": H["m2fix"]})

    _stop(run_update(lv=other_file), "does not match the recorded artifact")
    rec = record()
    rec["state"]["integrity"] = {"app.0001": H["m3"]}
    _stop(
        run_update(rec, lambda dg: live(dg, integrity={"app.0001": H["m3"]})),
        "does not match the previous artifact",
    )


def _recovery_live(digest: str, rec: dict[str, Any], **over: Any) -> dict[str, Any]:
    state = live(digest, **over)
    state["identity"].update(
        {
            "database": "aegis_r1",
            "database_oid": 20000,
            "update": {"update_id": UPDATE_ID, "record_sha256": None, "outcome": None},
            "recovery": [
                {
                    "update_id": UPDATE_ID,
                    "dump_sha256": rec["backup"]["sha256"],
                    "record_sha256": digest,
                }
            ],
        }
    )
    return state


def test_attested_restore_is_verified_for_cutover() -> None:
    rec = record()
    raw, digest = encode(rec)
    d = gate.evaluate(
        "recovery",
        raw,
        digest,
        _recovery_live(digest, rec),
        artifact("r1", {"app.0001": H["m1"]}),
        selected(rec),
    )
    assert d.decision == gate.RESTORED_VERIFIED and d.exit_code == 0, d.as_dict()
    assert d.info["database"] == "aegis_r1"


def test_recovery_refusals() -> None:
    rec = record()
    raw, digest = encode(rec)
    prev = artifact("r1", {"app.0001": H["m1"]})
    same = live(digest)
    _stop(
        gate.evaluate("recovery", raw, digest, same, prev, selected(rec)), "newly restored database"
    )
    unattested = _recovery_live(digest, rec)
    unattested["identity"]["recovery"] = []
    _stop(
        gate.evaluate("recovery", raw, digest, unattested, prev, selected(rec)),
        "no recovery attestation",
    )
    _stop(
        gate.evaluate(
            "recovery", raw, digest, _recovery_live(digest, rec), artifact(), selected(rec)
        ),
        "record expects previous release",
    )
    changed = _recovery_live(digest, rec, data={**DATA, "app_item": {"rows": 2, "md5": "x"}})
    _stop(gate.evaluate("recovery", raw, digest, changed, prev, selected(rec)), "data differs")
    acl = _recovery_live(digest, rec, acl={**ACL, "relation:aegis.app_item": "r x {}"})
    _stop(gate.evaluate("recovery", raw, digest, acl, prev, selected(rec)), "privileges differ")
    dbacl = _recovery_live(digest, rec, acl={**ACL, "database:": "aegis_bootstrap {=Tc/x}"})
    _stop(gate.evaluate("recovery", raw, digest, dbacl, prev, selected(rec)), "database ownership")


@pytest.mark.parametrize("field", ["release", *gate.ARTIFACT_FIELDS])
@pytest.mark.parametrize("role", ["previous", "target"])
def test_selected_artifacts_must_be_the_recorded_ones(role: str, field: str) -> None:
    """F-016: same release name and migrations, but another signed image or manifest."""

    def swapped(rec: dict[str, Any]) -> dict[str, Any]:
        sel = selected(rec)
        sel[role][field] = "sha256:" + "e" * 64 if field != "release_sha256" else "e" * 64
        return sel

    _stop(run_update(sel=swapped), f"selected {role} release")
    rec = record()
    raw, digest = encode(rec)
    _stop(
        gate.evaluate(
            "recovery",
            raw,
            digest,
            _recovery_live(digest, rec),
            artifact("r1", {"app.0001": H["m1"]}),
            swapped(rec),
        ),
        f"selected {role} release",
    )


def test_missing_selected_artifacts_stop() -> None:
    raw, digest = encode(record())
    _stop(gate.evaluate("update", raw, digest, live(digest), artifact()), "no selected release")


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="sideways"):
        gate.evaluate("sideways", b"", "", {}, {})
