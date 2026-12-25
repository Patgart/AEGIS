# SPDX-License-Identifier: AGPL-3.0-only
"""F-077 regression (COORD-20261223-PO-003, ADM-008/SEC-001, DEC-031/034 D12): decryption byte
counts and limits must be positive, bounded by the restore host's trusted staging budget and
consistent with the named archive members; impossible observations are refused at preflight and
cutover for every backup kind, and failed output is discarded.

Bases: manifests/restored-ok.json (full), database-restored-ok.json and
configuration-restored-ok.json, all "ok" at preflight and cutover. Each mutation is applied to
every base and decided at both stages. With --legacy OLD_CHECKER OLD_MANIFEST_DIR the same
mutations are applied to that revision's bases and the old results are printed (fields the old
checker does not know are ignored by it). Synthetic data only.

Usage (repository root):
  python3 -I -B docs/architecture/wp-009-evidence/f077_count_mutations.py
  python3 -I -B docs/architecture/wp-009-evidence/f077_count_mutations.py --legacy OLD DIR
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASES = {
    "full": "restored-ok.json",
    "database": "database-restored-ok.json",
    "configuration": "configuration-restored-ok.json",
}
OK = {"preflight": "ok", "cutover": "ok"}


def both(outcome: str) -> dict[str, str]:
    return {"preflight": outcome, "cutover": outcome}


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"checker_{abs(hash(str(path)))}", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CHECK = _load(HERE / "check_manifests.py")
BUDGET, RECORD, MANIFEST_MAX = CHECK.STAGING_BUDGET, CHECK.RECORD, CHECK.MANIFEST_MAX


def dec(**values: object) -> Callable[[dict], None]:
    """Set decryption fields; a callable value is computed from the current decryption."""

    def f(m: dict) -> None:
        d = m["observed"]["decryption"]
        for k, v in values.items():
            if v is DROP:
                d.pop(k, None)
            else:
                d[k] = v(d) if callable(v) else v

    return f


DROP = object()


def resized_manifest(n: int) -> Callable[[dict], None]:
    """manifest.json of n bytes with the byte count recomputed (consistent observation)."""

    def f(m: dict) -> None:
        d = m["observed"]["decryption"]
        d["manifest_bytes"] = n
        d["bytes"] = CHECK.tar_bytes([n, *(x["bytes"] for x in m["observed"]["members"])])

    return f


def member_grown(m: dict) -> None:
    """A member recorded and read 20000 bytes larger (same digest), byte count unchanged: the
    plaintext cannot hold the named members."""
    for entries in (m["members"], m["observed"]["members"]):
        entries[0]["bytes"] += 20000


CASES: list[tuple[str, Callable[[dict], None], dict[str, str]]] = [
    # the PO's probes: exit 0, output quarantined
    (
        "PO probe (bytes, limit) = (-1, 100)",
        dec(bytes=-1, limit=100),
        both("decrypt-failed"),
    ),
    (
        "PO probe (bytes, limit) = (-1, -1)",
        dec(bytes=-1, limit=-1),
        both("decrypt-failed"),
    ),
    ("PO probe (bytes, limit) = (0, 0)", dec(bytes=0, limit=0), both("decrypt-failed")),
    # limit
    ("exact limit (limit = bytes)", dec(limit=lambda d: d["bytes"]), OK),
    (
        "overflow by one byte, output kept",
        dec(limit=lambda d: d["bytes"] - 1),
        both("decrypt-output-retained"),
    ),
    (
        "overflow by one byte, output discarded",
        dec(limit=lambda d: d["bytes"] - 1, output="discarded"),
        both("decrypt-failed"),
    ),
    ("limit = trusted budget", dec(limit=BUDGET), OK),
    ("limit above the trusted budget", dec(limit=BUDGET + 1), both("decrypt-failed")),
    ("limit zero", dec(limit=0), both("decrypt-failed")),
    ("limit negative", dec(limit=-1073741824), both("decrypt-failed")),
    # byte count
    ("bytes zero", dec(bytes=0), both("decrypt-failed")),
    ("bytes negative", dec(bytes=-81920), both("decrypt-failed")),
    (
        "bytes not whole tar records (+1)",
        dec(bytes=lambda d: d["bytes"] + 1),
        both("decrypt-failed"),
    ),
    (
        "one record of trailing data",
        dec(bytes=lambda d: d["bytes"] + RECORD),
        both("decrypt-failed"),
    ),
    (
        "one record short",
        dec(bytes=lambda d: d["bytes"] - RECORD),
        both("decrypt-failed"),
    ),
    (
        "members larger than the plaintext can hold",
        member_grown,
        both("decrypt-failed"),
    ),
    ("manifest.json zero bytes", dec(manifest_bytes=0), both("decrypt-failed")),
    ("manifest.json negative", dec(manifest_bytes=-1), both("decrypt-failed")),
    (
        "manifest.json above its bound",
        dec(manifest_bytes=MANIFEST_MAX + 1),
        both("decrypt-failed"),
    ),
    ("manifest.json at its bound (consistent)", resized_manifest(MANIFEST_MAX), OK),
    (
        "manifest.json size inconsistent with bytes",
        dec(manifest_bytes=RECORD * 3),
        both("decrypt-failed"),
    ),
    # types
    ("bytes boolean", dec(bytes=True), both("format-unsupported")),
    ("limit float", dec(limit=1073741824.0), both("format-unsupported")),
    ("bytes string", dec(bytes="81920"), both("format-unsupported")),
    ("manifest_bytes missing", dec(manifest_bytes=DROP), both("format-unsupported")),
    # failure disposal
    (
        "exit 1, output discarded",
        dec(exit_code=1, output="discarded"),
        both("decrypt-failed"),
    ),
    ("exit 1, output kept", dec(exit_code=1), both("decrypt-output-retained")),
    (
        "killed (exit -9), output discarded",
        dec(exit_code=-9, output="discarded"),
        both("decrypt-failed"),
    ),
    (
        "killed (exit -9), output kept",
        dec(exit_code=-9),
        both("decrypt-output-retained"),
    ),
    ("exit 0, output streamed onward", dec(output="streamed"), both("decrypt-failed")),
    (
        "exit 0, output discarded anyway",
        dec(output="discarded"),
        both("decrypt-failed"),
    ),
]


def run(checker, bases: dict[str, dict]) -> list[tuple[str, str, dict[str, str], dict[str, str]]]:
    rows = []
    for name, mutate, want in CASES:
        for kind, base in bases.items():
            got = None
            for _ in range(3):  # deterministic: the same result every time
                m = copy.deepcopy(base)
                mutate(m)
                again = {s: checker.decide(m, s) for s in ("preflight", "cutover")}
                if got is not None and again != got:
                    raise AssertionError(f"non-deterministic: {name} [{kind}]")
                got = again
            rows.append((name, kind, got, want))
    return rows


def load_bases(directory: Path) -> dict[str, dict]:
    return {k: json.loads((directory / f).read_text(encoding="utf-8")) for k, f in BASES.items()}


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "--legacy":
        old = _load(Path(argv[2]))
        rows = run(old, load_bases(Path(argv[3])))
        false_pass = 0
        for name, kind, got, want in rows:
            accepted = [s for s in got if got[s] == "ok" and want[s] != "ok"]
            false_pass += bool(accepted)
            mark = "FALSE PASS" if accepted else "refused" if got != OK else "ok"
            shown = " ".join(f"{k}={v}" for k, v in got.items())
            print(f"{mark:10} {name} [{kind}]: {shown} (now {want['cutover']})")
        print(f"{false_pass}/{len(rows)} accepted by the old checker where they must be refused")
        return 0
    bases = load_bases(HERE / "manifests")
    for kind, base in bases.items():
        if {s: CHECK.decide(base, s) for s in ("preflight", "cutover")} != OK:
            print(f"FAIL base {kind} is not ok")
            return 1
    rows = run(CHECK, bases)
    bad = 0
    for name, kind, got, want in rows:
        ok = got == want
        bad += not ok
        shown = " ".join(f"{k}={v}" for k, v in got.items())
        print(f"{'PASS' if ok else 'FAIL'} {name} [{kind}]: {shown}")
    print(f"{len(rows) - bad}/{len(rows)} as expected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
