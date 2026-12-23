# SPDX-License-Identifier: AGPL-3.0-only
"""Second F-072 regression (COORD-20261222-PO-024/025, DEC-031/034 D12): the PO's remaining
false passes and the D12 custody and decryption rules, each applied to the cutover-ok set of
every backup kind (full, database, configuration) with the outcome both stages must give.

Bases: manifests/restored-ok.json (full), database-restored-ok.json and
configuration-restored-ok.json, all "ok" at preflight and cutover. Every mutation is run three
times per kind (deterministic). With --legacy OLD_CHECKER OLD_MANIFEST_DIR the same mutations are
applied to the bases of that revision and the old checker's result per stage is printed (the
old outcomes; fields the old checker did not know are ignored by it). Synthetic data only.

Usage (repository root):
  python3 -I -B docs/architecture/wp-009-evidence/f072_kinds_mutations.py
  python3 -I -B docs/architecture/wp-009-evidence/f072_kinds_mutations.py --legacy OLD DIR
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
BASES = {
    "full": "restored-ok.json",
    "database": "database-restored-ok.json",
    "configuration": "configuration-restored-ok.json",
}
EMPTY = ""
NIL = "00000000-0000-0000-0000-000000000000"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"checker_{abs(hash(str(path)))}", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def both(m: Manifest, key: str, value: object) -> None:
    """Set a top-level field and mirror it in the operator record (the PO's 'mirrored' case)."""
    m[key] = value
    m["operator_record"][key] = value


def impossible_date(m: Manifest) -> None:
    both(m, "created", "2026-02-30T16:00:00Z")


def impossible_time(m: Manifest) -> None:
    both(m, "created", "2026-12-22T25:61:00Z")


def _installation_everywhere(value: str) -> Callable[[Manifest], None]:
    def f(m: Manifest) -> None:
        m["binding"]["installation_id"] = value
        m["operator_record"]["installation_id"] = value
        for key in ("dump_installation_id", "config_installation_id"):
            if key in m["observed"]:
                m["observed"][key] = value
        if m["target"].get("installation_id") is not None:
            m["target"]["installation_id"] = value

    return f


def set_id_upper(m: Manifest) -> None:
    both(m, "set_id", "ABCDEF00-0000-4000-9000-000000000001")  # canonical form is lower case
    m["post_restore"]["set_id"] = m["set_id"]


def set_id_nil(m: Manifest) -> None:
    both(m, "set_id", NIL)
    m["post_restore"]["set_id"] = NIL


def member_digest_newline(m: Manifest) -> None:
    for entries in (m["members"], m["observed"]["members"]):
        entries[0]["sha256"] += "\n"


def member_digest_short(m: Manifest) -> None:
    for entries in (m["members"], m["observed"]["members"]):
        entries[0]["sha256"] = entries[0]["sha256"][:63]


def image_id_malformed(m: Manifest) -> None:
    m["release"]["image_id"] = "sha256:not-a-digest"
    m["operator_record"]["release"]["image_id"] = "sha256:not-a-digest"


def image_id_prefixless(m: Manifest) -> None:
    value = m["release"]["image_id"].removeprefix("sha256:")
    m["release"]["image_id"] = value
    m["operator_record"]["release"]["image_id"] = value


def image_id_other(m: Manifest) -> None:
    m["release"]["image_id"] = "sha256:" + "1" * 64  # well formed, not the recorded image


def release_manifest_other(m: Manifest) -> None:
    m["release"]["manifest_sha256"] = "2" * 64


def recipient_policy_changed(m: Manifest) -> None:
    m["encryption"]["recipient_policy_sha256"] = "3" * 64  # valid shape, not the approved one


def decrypt_failed_discarded(m: Manifest) -> None:
    m["observed"]["decryption"].update(exit_code=1, output="discarded")


def decrypt_failed_retained(m: Manifest) -> None:
    m["observed"]["decryption"].update(exit_code=1, output="quarantined")


def decrypt_over_limit(m: Manifest) -> None:
    d = m["observed"]["decryption"]
    d.update(bytes=d["limit"] + 1, output="discarded")


def decrypt_not_quarantined(m: Manifest) -> None:
    m["observed"]["decryption"]["output"] = "streamed"


def off_host_unavailable(m: Manifest) -> None:
    m["record_sources"]["off_host"] = "unavailable"


def off_host_conflict(m: Manifest) -> None:
    m["record_sources"]["off_host"] = "conflict"


def local_conflict(m: Manifest) -> None:
    m["record_sources"]["local"] = "conflict"


def local_absent(m: Manifest) -> None:
    m["record_sources"]["local"] = "absent"


def observation_time_impossible(m: Manifest) -> None:
    m["binding"]["maintenance"]["observations"][0]["at"] = "2026-12-22T24:00:00Z"


FMT = "format-unsupported"
# (name, mutation, outcome per kind; the same at preflight and cutover)
CASES: list[tuple[str, Callable[[Manifest], None], dict[str, str]]] = [
    ("PO: impossible UTC date, mirrored in the record", impossible_date, dict.fromkeys(BASES, FMT)),
    ("impossible UTC time, mirrored", impossible_time, dict.fromkeys(BASES, FMT)),
    (
        "PO: empty installation id in every compared field",
        _installation_everywhere(EMPTY),
        dict.fromkeys(BASES, FMT),
    ),
    (
        "nil installation id in every compared field",
        _installation_everywhere(NIL),
        dict.fromkeys(BASES, FMT),
    ),
    ("non-canonical (upper-case) set id, mirrored", set_id_upper, dict.fromkeys(BASES, FMT)),
    ("nil set id, mirrored", set_id_nil, dict.fromkeys(BASES, FMT)),
    (
        "PO: member SHA-256 with a trailing newline in both lists",
        member_digest_newline,
        dict.fromkeys(BASES, "archive-incomplete"),
    ),
    (
        "member SHA-256 one digit short in both lists",
        member_digest_short,
        dict.fromkeys(BASES, "archive-incomplete"),
    ),
    (
        "PO: malformed release image_id (record mirrors it)",
        image_id_malformed,
        dict.fromkeys(BASES, FMT),
    ),
    (
        "image_id without the sha256: prefix (record mirrors it)",
        image_id_prefixless,
        dict.fromkeys(BASES, FMT),
    ),
    (
        "well-formed image_id other than the recorded pin",
        image_id_other,
        dict.fromkeys(BASES, "release-mismatch"),
    ),
    (
        "release manifest digest other than recorded",
        release_manifest_other,
        dict.fromkeys(BASES, "release-mismatch"),
    ),
    (
        "PO: changed, valid-shaped recipient policy digest",
        recipient_policy_changed,
        dict.fromkeys(BASES, "recipient-policy-mismatch"),
    ),
    (
        "decryption failed, output discarded",
        decrypt_failed_discarded,
        dict.fromkeys(BASES, "decrypt-failed"),
    ),
    (
        "decryption failed, output kept",
        decrypt_failed_retained,
        dict.fromkeys(BASES, "decrypt-output-retained"),
    ),
    (
        "decrypted output over the staging limit",
        decrypt_over_limit,
        dict.fromkeys(BASES, "decrypt-failed"),
    ),
    (
        "output not quarantined (streamed onward)",
        decrypt_not_quarantined,
        dict.fromkeys(BASES, "decrypt-failed"),
    ),
    (
        "off-host trust record unavailable",
        off_host_unavailable,
        dict.fromkeys(BASES, "trust-record-unavailable"),
    ),
    ("off-host record differs", off_host_conflict, dict.fromkeys(BASES, "origin-conflict")),
    ("local record differs", local_conflict, dict.fromkeys(BASES, "origin-conflict")),
    (
        "local record absent (fresh host only for a full set)",
        local_absent,
        {"full": "ok", "database": "origin-unverified", "configuration": "origin-unverified"},
    ),
    (
        "maintenance observation at 24:00:00",
        observation_time_impossible,
        dict.fromkeys(BASES, FMT),
    ),
]


def bases(root: Path) -> dict[str, Manifest]:
    return {k: json.loads((root / f).read_text(encoding="utf-8")) for k, f in BASES.items()}


def legacy(old_checker: Path, old_dir: Path) -> int:
    old = _load(old_checker)
    stages = getattr(old, "STAGES", ("preflight",))
    for kind, base in bases(old_dir).items():
        got = {s: old.decide(copy.deepcopy(base), s) for s in stages}
        print(f"unmodified {kind}: {got}")
    for name, fn, _ in CASES:
        for kind, base in bases(old_dir).items():
            m = copy.deepcopy(base)
            m.setdefault("record_sources", {"local": "match", "off_host": "match"})
            m["observed"].setdefault(
                "decryption", {"exit_code": 0, "bytes": 1, "limit": 2, "output": "quarantined"}
            )
            m["operator_record"].setdefault("release", dict(m["release"]))
            try:
                fn(m)
            except (KeyError, TypeError, AttributeError) as exc:
                print(f"LEGACY {name} [{kind}]: not applicable ({type(exc).__name__})")
                continue
            got = " ".join(f"{s}={old.decide(copy.deepcopy(m), s)}" for s in stages)
            print(f"LEGACY {name} [{kind}]: {got}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "--legacy":
        return legacy(Path(argv[2]), Path(argv[3]))
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 64
    checker = _load(HERE / "check_manifests.py")
    loaded = bases(HERE / "manifests")
    bad = total = 0
    for kind, base in loaded.items():
        total += 1
        got0 = {s: checker.decide(copy.deepcopy(base), s) for s in checker.STAGES}
        ok0 = got0 == {"preflight": "ok", "cutover": "ok"}
        bad += not ok0
        print(f"{'PASS' if ok0 else 'FAIL'} unmodified {kind}: {got0}")
    for name, fn, expected in CASES:
        for kind, base in loaded.items():
            total += 1
            m = copy.deepcopy(base)
            fn(m)
            want = dict.fromkeys(checker.STAGES, expected[kind])
            runs = [
                {s: checker.decide(copy.deepcopy(m), s) for s in checker.STAGES} for _ in range(3)
            ]
            ok = all(r == want for r in runs)
            bad += not ok
            shown = " ".join(f"{k}={v}" for k, v in runs[0].items())
            print(f"{'PASS' if ok else 'FAIL'} {name} [{kind}]: {shown} (expected {want})")
    print(f"{total - bad}/{total} as expected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
