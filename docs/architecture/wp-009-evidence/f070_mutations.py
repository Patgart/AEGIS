# SPDX-License-Identifier: AGPL-3.0-only
"""F-070 regression (COORD-20261222-PO-018): mutations of manifests/full-ok.json that must be
refused by check_manifests.py, deterministically, with the stated refusal class.

The first four cases are the PO's F-070 reproductions. With --legacy OLD_CHECKER OLD_FULL_OK the
same four mutations are applied to the pre-correction manifest shape and the old checker's
results are printed (they were all "ok": the false passes). Synthetic data only.

Since the F-071/F-072 correction (PO-022) the base carries a protected operator record (R0);
the two kind mutations change the record's kind with the manifest's, so that completeness is
still decided against the kind (preflight stage).

Usage (repository root):
  python3 -I -B docs/architecture/wp-009-evidence/f070_mutations.py
  python3 -I -B docs/architecture/wp-009-evidence/f070_mutations.py --legacy OLD_CHECKER OLD_FULL_OK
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
NEW_ATTEMPT = "kr1-00000000000000000000000000000099"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"checker_{abs(hash(str(path)))}", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _both(m: Manifest, fn: Callable[[list], None]) -> None:
    fn(m["members"])
    fn(m["observed"]["members"])


def _rings(m: Manifest) -> list[dict]:
    return [m["keyring"], m["observed"]["keyring"]]


def all_keys_retired(m: Manifest) -> None:
    for r in _rings(m):
        r["historical"].append({"attempt": NEW_ATTEMPT, "ids": r["live_ids"]})
        r["live_ids"] = []
    m["keyring"]["historical"][-1]["state"] = "retired"


def keyring_member_removed(m: Manifest) -> None:
    _both(m, lambda ms: ms.remove(next(x for x in ms if x["name"] == "keyring.tar")))


def first_member_duplicated(m: Manifest) -> None:
    _both(m, lambda ms: ms.append(dict(ms[0])))


def writers_running(m: Manifest) -> None:
    m["binding"]["maintenance"]["writers_stopped"] = False


def _maint(key: str, value: object) -> Callable[[Manifest], None]:
    def f(m: Manifest) -> None:
        if value is None:
            del m["binding"]["maintenance"][key]
        else:
            m["binding"]["maintenance"][key] = value

    return f


def dup_observed_only(m: Manifest) -> None:
    m["observed"]["members"].append(dict(m["observed"]["members"][0]))


def dup_manifest_only(m: Manifest) -> None:
    m["members"].append(dict(m["members"][0]))


def extra_member(m: Manifest) -> None:
    _both(m, lambda ms: ms.append({"name": "../etc/passwd", "bytes": 1, "sha256": "0" * 64}))


def caddy_removed(m: Manifest) -> None:
    _both(m, lambda ms: ms.remove(next(x for x in ms if x["name"] == "caddy.tar")))


def retired_in_manifest_only(m: Manifest) -> None:
    r = m["keyring"]
    r["historical"].append({"attempt": NEW_ATTEMPT, "state": "retired", "ids": r["live_ids"]})
    r["live_ids"] = []


def live_also_historical(m: Manifest) -> None:
    for r in _rings(m):
        r["historical"][0]["ids"].append(r["active_id"])


def live_ref_only_historical(m: Manifest) -> None:
    m["observed"]["live_referenced_ids"].append(m["keyring"]["historical"][0]["ids"][0])


def hist_ref_unknown(m: Manifest) -> None:
    m["observed"]["historical_referenced_ids"].append("ffffffffffffffff")


def duplicate_live_id(m: Manifest) -> None:
    for r in _rings(m):
        r["live_ids"].append(r["live_ids"][0])


def active_not_live(m: Manifest) -> None:
    for r in _rings(m):
        r["live_ids"] = ["b2c3d4e5f6071829"]
    m["observed"]["live_referenced_ids"] = []


def database_without_ring(m: Manifest) -> None:
    # the operator record names the same kind (otherwise R0/R1 refuse the identity first)
    m["kind"] = m["operator_record"]["kind"] = "database"
    keep = ("db.dump",)
    m["members"] = [x for x in m["members"] if x["name"] in keep]
    m["observed"]["members"] = [x for x in m["observed"]["members"] if x["name"] in keep]


def configuration_with_ring(m: Manifest) -> None:
    m["kind"] = m["operator_record"]["kind"] = "configuration"


def unknown_kind(m: Manifest) -> None:
    m["kind"] = "partial"


def members_as_dict(m: Manifest) -> None:
    m["observed"]["members"] = {x["name"]: x for x in m["observed"]["members"]}


def bytes_as_string(m: Manifest) -> None:
    m["members"][0]["bytes"] = str(m["members"][0]["bytes"])


def lost_without_record(m: Manifest) -> None:
    m["keyring"]["declared_lost"].append({"attempt": "kr1-00000000000000000000000000000008"})


CASES: list[tuple[str, Callable[[Manifest], None], str]] = [
    (
        "F-070 a: every key moved to retired, live ring empty",
        all_keys_retired,
        "active-key-not-live",
    ),
    (
        "F-070 b: keyring.tar removed from manifest and archive",
        keyring_member_removed,
        "archive-incomplete",
    ),
    (
        "F-070 c: first member duplicated in manifest and archive",
        first_member_duplicated,
        "archive-duplicate",
    ),
    ("F-070 d: writers_stopped false", writers_running, "inconsistent-set"),
    ("duplicate member in the archive only", dup_observed_only, "archive-duplicate"),
    ("duplicate member in the manifest only", dup_manifest_only, "archive-duplicate"),
    ("unexpected member (path) in manifest and archive", extra_member, "archive-unexpected"),
    ("caddy.tar missing from a full set", caddy_removed, "archive-incomplete"),
    ("installer lock not held", _maint("installer_lock", False), "inconsistent-set"),
    ("update journal open", _maint("journal", "open"), "inconsistent-set"),
    ("workers not quiesced", _maint("workers_quiesced", False), "inconsistent-set"),
    ("proxy not stopped", _maint("proxy_stopped", False), "inconsistent-set"),
    ("host mutations not blocked", _maint("host_mutations_blocked", False), "inconsistent-set"),
    (
        "prerequisite missing (writers_stopped absent)",
        _maint("writers_stopped", None),
        "inconsistent-set",
    ),
    (
        "ring retired in the manifest but not in keyring.tar",
        retired_in_manifest_only,
        "keyring-mismatch",
    ),
    ("active key also listed as historical", live_also_historical, "keyring-inconsistent"),
    ("duplicate live key id", duplicate_live_id, "keyring-inconsistent"),
    ("active id absent from the live ring", active_not_live, "active-key-not-live"),
    ("live credential references a retired-only key", live_ref_only_historical, "missing-key"),
    ("historical record references an unknown key", hist_ref_unknown, "missing-key"),
    ("declared loss without its lost record", lost_without_record, "pending-activation"),
    ("database kind without keyring.tar", database_without_ring, "archive-incomplete"),
    (
        "configuration kind carrying database and ring",
        configuration_with_ring,
        "archive-unexpected",
    ),
    ("unknown kind", unknown_kind, "format-unsupported"),
    ("observed members as a mapping (duplicates invisible)", members_as_dict, "format-unsupported"),
    ("member size as a string", bytes_as_string, "format-unsupported"),
]


def legacy(old_checker: Path, old_full_ok: Path) -> int:
    old = _load(old_checker)
    base = json.loads(old_full_ok.read_text(encoding="utf-8"))

    def a(m: Manifest) -> None:
        k = m["keyring"]
        k["retired"].append({"attempt": NEW_ATTEMPT, "keys": k["keys"]})
        k["keys"] = []

    def b(m: Manifest) -> None:
        m["members"] = [x for x in m["members"] if x["name"] != "keys.enc"]
        del m["observed"]["members"]["keys.enc"]

    def c(m: Manifest) -> None:
        m["members"].append(dict(m["members"][0]))

    def d(m: Manifest) -> None:
        m["binding"]["maintenance"]["writers_stopped"] = False

    print(f"unmodified: {old.decide(copy.deepcopy(base))}")
    for name, fn in (("F-070 a", a), ("F-070 b", b), ("F-070 c", c), ("F-070 d", d)):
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
    base = json.loads((HERE / "manifests" / "full-ok.json").read_text(encoding="utf-8"))
    bad = 0
    got0 = checker.decide(copy.deepcopy(base))
    print(f"{'PASS' if got0 == 'ok' else 'FAIL'} unmodified full-ok.json: {got0}")
    bad += got0 != "ok"
    for name, fn, expected in CASES:
        m = copy.deepcopy(base)
        fn(m)
        results = {checker.decide(copy.deepcopy(m)) for _ in range(3)}
        ok = results == {expected}
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'} {name}: {sorted(results)} (expected {expected})")
    print(f"{len(CASES) + 1 - bad}/{len(CASES) + 1} as expected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
