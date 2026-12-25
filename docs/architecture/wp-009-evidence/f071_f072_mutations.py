# SPDX-License-Identifier: AGPL-3.0-only
"""F-071/F-072 regression (COORD-20261222-PO-022): deterministic mutations of
manifests/restored-ok.json with the outcome each stage (preflight, cutover) must give.

The first seven cases are the PO's reproductions (COORD-20261222-PO-020): the bootstrap login
role (F-071), null set_id, integer 1 for writers_stopped, an empty migration map, an unknown
migration at -1, two empty ACL digests and a missing post_restore (F-072). With
--legacy OLD_CHECKER OLD_RESTORED_OK the same seven are applied to the pre-correction shape and
the old checker's single result is printed (the old outcomes). Synthetic data only.

Usage (repository root):
  python3 -I -B docs/architecture/wp-009-evidence/f071_f072_mutations.py
  python3 -I -B docs/architecture/wp-009-evidence/f071_f072_mutations.py --legacy OLD OLD_JSON
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
Manifest = dict
OK = {"preflight": "ok", "cutover": "ok"}


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"checker_{abs(hash(str(path)))}", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _role(m: Manifest, name: str) -> dict:
    return next(r for r in m["post_restore"]["roles"] if r["name"] == name)


def _set(path: tuple, value: object) -> Callable[[Manifest], None]:
    def f(m: Manifest) -> None:
        node = m
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return f


def _maint_obs(phase: str, key: str, value: object) -> Callable[[Manifest], None]:
    def f(m: Manifest) -> None:
        obs = m["binding"]["maintenance"]["observations"]
        target = next(o for o in obs if o["phase"] == phase)
        if value is None:
            del target[key]
        else:
            target[key] = value

    return f


def _role_set(name: str, key: str, value: object) -> Callable[[Manifest], None]:
    return lambda m: _role(m, name).__setitem__(key, value)


# --- the PO's reproductions -------------------------------------------------------------------
def bootstrap_present(m: Manifest) -> None:
    """F-071: the measured cluster roles include aegis_bootstrap (as on every installation)."""
    # restored-ok.json already models it: superuser, local only. Nothing to add.


def set_id_null(m: Manifest) -> None:
    m["set_id"] = None
    m["operator_record"]["set_id"] = None


def writers_one(m: Manifest) -> None:
    m["binding"]["maintenance"]["writers_stopped"] = 1


def migrations_empty(m: Manifest) -> None:
    m["database"]["migrations"] = {}


def unknown_migration(m: Manifest) -> None:
    m["database"]["migrations"]["legacy_app"] = -1


def acl_digests_empty(m: Manifest) -> None:
    m["post_restore"]["acl_sha256"] = ""
    m["post_restore"]["expected_acl_sha256"] = ""


def post_restore_missing(m: Manifest) -> None:
    del m["post_restore"]


# --- corrected cases ---------------------------------------------------------------------------
def roles_reordered(m: Manifest) -> None:
    m["post_restore"]["roles"].reverse()


def extra_nologin_first(m: Manifest) -> None:
    extra = dict(_role(m, "aegis_app"), name="report_reader", login=False, network_auth=False)
    m["post_restore"]["roles"].insert(0, extra)


def extra_login_last(m: Manifest) -> None:
    m["post_restore"]["roles"].append(dict(_role(m, "aegis_app"), name="zz_admin"))


def duplicate_role(m: Manifest) -> None:
    m["post_restore"]["roles"].append(dict(_role(m, "aegis_app")))


def builtin_role_reported(m: Manifest) -> None:
    m["post_restore"]["roles"].append(dict(_role(m, "aegis_app"), name="pg_monitor"))


def migrator_missing(m: Manifest) -> None:
    m["post_restore"]["roles"] = [
        r for r in m["post_restore"]["roles"] if r["name"] != "aegis_migrator"
    ]


def other_set_evidence(m: Manifest) -> None:
    m["post_restore"]["set_id"] = "00000000-0000-4000-9000-000000000002"


def observation_missing(m: Manifest) -> None:
    obs = m["binding"]["maintenance"]["observations"]
    obs[:] = [o for o in obs if o["phase"] != "after-capture"]


def capture_after_lock(m: Manifest) -> None:
    m["binding"]["maintenance"]["capture"]["finished"] = "2026-12-22T16:59:00Z"


def migration_bool(m: Manifest) -> None:
    m["database"]["migrations"]["identity"] = True


def app_missing(m: Manifest) -> None:
    del m["database"]["migrations"]["identity"]


CASES: list[tuple[str, Callable[[Manifest], None], dict[str, str]]] = [
    ("F-071 bootstrap login role present (local only)", bootstrap_present, OK),
    (
        "F-072 a: set_id null",
        set_id_null,
        {"preflight": "format-unsupported", "cutover": "format-unsupported"},
    ),
    (
        "F-072 b: writers_stopped integer 1",
        writers_one,
        {"preflight": "inconsistent-set", "cutover": "inconsistent-set"},
    ),
    (
        "F-072 c: empty migration map",
        migrations_empty,
        {"preflight": "incompatible-release", "cutover": "incompatible-release"},
    ),
    (
        "F-072 d: unknown migration at -1",
        unknown_migration,
        {"preflight": "incompatible-release", "cutover": "incompatible-release"},
    ),
    (
        "F-072 e: two empty ACL digests",
        acl_digests_empty,
        {"preflight": "ok", "cutover": "verification-invalid"},
    ),
    (
        "F-072 f: post_restore missing",
        post_restore_missing,
        {"preflight": "ok", "cutover": "verification-missing"},
    ),
    # F-071: roles, attributes and access, regardless of order
    ("roles listed in reverse order", roles_reordered, OK),
    (
        "bootstrap authenticates over the network",
        _role_set("aegis_bootstrap", "network_auth", True),
        {"preflight": "ok", "cutover": "acl-mismatch"},
    ),
    (
        "bootstrap cannot authenticate locally",
        _role_set("aegis_bootstrap", "local_auth", False),
        {"preflight": "ok", "cutover": "credential-check-failed"},
    ),
    (
        "bootstrap without LOGIN",
        _role_set("aegis_bootstrap", "login", False),
        {"preflight": "ok", "cutover": "acl-mismatch"},
    ),
    (
        "migrator became superuser",
        _role_set("aegis_migrator", "superuser", True),
        {"preflight": "ok", "cutover": "acl-mismatch"},
    ),
    (
        "app gained BYPASSRLS",
        _role_set("aegis_app", "bypassrls", True),
        {"preflight": "ok", "cutover": "acl-mismatch"},
    ),
    (
        "app refused over the network",
        _role_set("aegis_app", "network_auth", False),
        {"preflight": "ok", "cutover": "credential-check-failed"},
    ),
    (
        "extra NOLOGIN role listed first",
        extra_nologin_first,
        {"preflight": "ok", "cutover": "acl-mismatch"},
    ),
    (
        "extra LOGIN role listed last",
        extra_login_last,
        {"preflight": "ok", "cutover": "acl-mismatch"},
    ),
    ("service role missing", migrator_missing, {"preflight": "ok", "cutover": "acl-mismatch"}),
    (
        "duplicate role entry",
        duplicate_role,
        {"preflight": "ok", "cutover": "verification-invalid"},
    ),
    (
        "built-in pg_ role in the measurement",
        builtin_role_reported,
        {"preflight": "ok", "cutover": "verification-invalid"},
    ),
    (
        "role flag as integer 1",
        _role_set("aegis_app", "login", 1),
        {"preflight": "ok", "cutover": "verification-invalid"},
    ),
    # F-072: identity, booleans, digests, migrations, evidence binding
    (
        "set_id not a canonical UUID",
        _set(("set_id",), "00000000-0000-4000-9000-00000000000G"),
        {"preflight": "format-unsupported", "cutover": "format-unsupported"},
    ),
    (
        "created without UTC designator",
        _set(("created",), "2026-12-22T16:00:00"),
        {"preflight": "format-unsupported", "cutover": "format-unsupported"},
    ),
    (
        "writers_stopped string true",
        _set(("binding", "maintenance", "writers_stopped"), "true"),
        {"preflight": "inconsistent-set", "cutover": "inconsistent-set"},
    ),
    (
        "writers observed after capture",
        _maint_obs("after-capture", "writers", 1),
        {"preflight": "inconsistent-set", "cutover": "inconsistent-set"},
    ),
    (
        "lock not held before capture",
        _maint_obs("before-capture", "lock_held", 1),
        {"preflight": "inconsistent-set", "cutover": "inconsistent-set"},
    ),
    (
        "after-capture observation missing",
        observation_missing,
        {"preflight": "inconsistent-set", "cutover": "inconsistent-set"},
    ),
    (
        "capture finished after the last observation",
        capture_after_lock,
        {"preflight": "inconsistent-set", "cutover": "inconsistent-set"},
    ),
    (
        "migration state as boolean",
        migration_bool,
        {"preflight": "incompatible-release", "cutover": "incompatible-release"},
    ),
    (
        "target app missing from the migration map",
        app_missing,
        {"preflight": "incompatible-release", "cutover": "incompatible-release"},
    ),
    (
        "aegis_ops at state 0 (not supported)",
        _set(("database", "migrations", "aegis_ops"), 0),
        {"preflight": "incompatible-release", "cutover": "incompatible-release"},
    ),
    (
        "TOC digest empty",
        _set(("database", "toc_sha256"), ""),
        {"preflight": "format-unsupported", "cutover": "format-unsupported"},
    ),
    (
        "recipient policy digest uppercase",
        _set(("encryption", "recipient_policy_sha256"), "4C" * 32),
        {"preflight": "format-unsupported", "cutover": "format-unsupported"},
    ),
    (
        "measured ACL digest uppercase",
        _set(("post_restore", "acl_sha256"), "9B" * 32),
        {"preflight": "ok", "cutover": "verification-invalid"},
    ),
    (
        "R11 evidence of another set",
        other_set_evidence,
        {"preflight": "ok", "cutover": "verification-invalid"},
    ),
    (
        "revocation count as boolean false",
        _set(("post_restore", "sessions_remaining"), False),
        {"preflight": "ok", "cutover": "revocation-incomplete"},
    ),
    # D11 origin and D10 pairing
    (
        "operator record missing",
        lambda m: m.pop("operator_record"),
        {"preflight": "origin-unverified", "cutover": "origin-unverified"},
    ),
    (
        "archive digest differs from the record",
        _set(("observed", "archive_sha256"), "3" * 64),
        {"preflight": "origin-unverified", "cutover": "origin-unverified"},
    ),
    (
        "record names another kind",
        _set(("operator_record", "kind"), "database"),
        {"preflight": "set-identity-mismatch", "cutover": "set-identity-mismatch"},
    ),
    (
        "record names another installation",
        _set(("operator_record", "installation_id"), "00000000-0000-4000-8000-000000000002"),
        {"preflight": "set-identity-mismatch", "cutover": "set-identity-mismatch"},
    ),
    (
        "full set onto a target with a database",
        _set(("target", "has_database"), True),
        {"preflight": "inconsistent-pairing", "cutover": "inconsistent-pairing"},
    ),
    (
        "target flags as integers",
        _set(("target", "fresh"), 1),
        {"preflight": "format-unsupported", "cutover": "format-unsupported"},
    ),
]


def legacy(old_checker: Path, old_restored_ok: Path) -> int:
    """The PO's seven reproductions in the pre-correction shape, old checker's result."""
    old = _load(old_checker)
    base = json.loads(old_restored_ok.read_text(encoding="utf-8"))

    def f071(m: Manifest) -> None:
        m["post_restore"]["login_roles"] = ["aegis_app", "aegis_bootstrap", "aegis_migrator"]

    def a(m: Manifest) -> None:
        m["set_id"] = None

    def b(m: Manifest) -> None:
        m["binding"]["maintenance"]["writers_stopped"] = 1

    def c(m: Manifest) -> None:
        m["database"]["migrations"] = {}

    def d(m: Manifest) -> None:
        m["database"]["migrations"]["legacy_app"] = -1

    def e(m: Manifest) -> None:
        m["post_restore"]["acl_sha256"] = ""
        m["post_restore"]["expected_acl_sha256"] = ""

    def f(m: Manifest) -> None:
        del m["post_restore"]

    print(f"unmodified: {old.decide(copy.deepcopy(base))}")
    cases = (
        ("F-071", f071),
        ("F-072 a", a),
        ("F-072 b", b),
        ("F-072 c", c),
        ("F-072 d", d),
        ("F-072 e", e),
        ("F-072 f", f),
    )
    for name, fn in cases:
        m = copy.deepcopy(base)
        fn(m)
        print(f"LEGACY {name}: {old.decide(m)}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "--legacy":
        return legacy(Path(argv[2]), Path(argv[3]))
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 64
    checker = _load(HERE / "check_manifests.py")
    base = json.loads((HERE / "manifests" / "restored-ok.json").read_text(encoding="utf-8"))
    bad = 0
    got0 = {s: checker.decide(copy.deepcopy(base), s) for s in checker.STAGES}
    print(f"{'PASS' if got0 == OK else 'FAIL'} unmodified restored-ok.json: {got0}")
    bad += got0 != OK
    for name, fn, expected in CASES:
        m = copy.deepcopy(base)
        fn(m)
        runs = [{s: checker.decide(copy.deepcopy(m), s) for s in checker.STAGES} for _ in range(3)]
        ok = all(r == expected for r in runs)
        bad += not ok
        shown = " ".join(f"{k}={v}" for k, v in runs[0].items())
        print(f"{'PASS' if ok else 'FAIL'} {name}: {shown} (expected {expected})")
    print(f"{len(CASES) + 1 - bad}/{len(CASES) + 1} as expected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
