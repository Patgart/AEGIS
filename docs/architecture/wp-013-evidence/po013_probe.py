# SPDX-License-Identifier: AGPL-3.0-only
"""PO-013 reproductions for WP-013 (F-083, F-084) against any revision of the model, so the same
script prints the before and the after answers. Synthetic data only, standard library only,
output explicitly UTF-8 (F-085). Times are T0 + seconds, as in the PO's notes (80, 85, 90, 110).

Usage (repository root; ROOT is a checkout or an extracted tree, default this one):
  python3 -I -B docs/architecture/wp-013-evidence/po013_probe.py [ROOT]
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
T0 = 1_798_000_000
REJECT = ["v=DMARC1; p=reject"]
FAILING = ["v=DMARC1; p=maybe"]


def load(root: Path):
    path = root / "docs/architecture/wp-013-evidence/assessment_model.py"
    spec = importlib.util.spec_from_file_location("probed_assessment_model", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[spec.name] = mod  # type: ignore[union-attr]  (dataclasses look the module up)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def answer(fn) -> str:
    try:
        return str(fn())
    except Exception as exc:  # the probe reports whatever escapes
        return f"{type(exc).__name__}: {exc}"[:90]


def show(label: str, fn) -> None:
    print(f"{label}{answer(fn)}")


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else HERE.parents[2]
    am = load(root)
    new = hasattr(am, "Ledger")  # the DEC-064 revision
    print(f"model under: {'this checkout' if len(argv) < 2 else root}")
    policy = am.Policy(perspectives=("east", "west")) if new else None

    def ev(p, t, payload=REJECT, status="ok", **over):
        return am.ev(p, T0 + t, status, payload, **over)

    def bad(p, t, **over):
        raw = dict(ev(p, t).raw if not new else json.loads(ev(p, t).data), **over)
        if new:
            return am.Evidence(am.canonical(raw))
        return am.Evidence(raw)

    def agg(evidence, as_of=100):
        res = am.Assessor().evaluate("dmarc.policy", "1.0.0", "A1", evidence, T0 + as_of, policy)
        a = res[-1]
        return f"{a['state']} {a['reason']} {a['confidence']} id={a['id'][7:19]}"

    unsupported = bad("west", 90, contract="aegis.evidence.dns.v2")
    malformed = bad("west", 90, payload="v=DMARC1")
    east = ev("east", 80)
    print("F-083 west unsupported and malformed records at 90, east PASS at 80, as_of 100:")
    show("  order unsupported, malformed: ", lambda: agg([east, unsupported, malformed]))
    show("  order malformed, unsupported: ", lambda: agg([east, malformed, unsupported]))
    print("F-083 the same two west records alone:")
    show("  order unsupported, malformed: ", lambda: agg([unsupported, malformed]))
    show("  order malformed, unsupported: ", lambda: agg([malformed, unsupported]))
    west = ev("west", 80)
    future = bad("west", 110, payload="v=DMARC1")
    print("F-083 east and west PASS at 80, as_of 100:")
    show("  without a later record:       ", lambda: agg([east, west]))
    show("  plus malformed west at 110:   ", lambda: agg([east, west, future]))
    show("  east alone:                   ", lambda: agg([east]))
    show("  east plus malformed west 110: ", lambda: agg([east, future]))
    show(
        "F-083 Evidence(None) beside east and west: ", lambda: agg([east, west, am.Evidence(None)])
    )

    def finding(steps):
        a = am.Assessor()
        book = am.Ledger() if new else {}
        for evidence, as_of in steps:
            r = a.evaluate("dmarc.policy", "1.0.0", "A1", evidence, T0 + as_of, policy)[-1]
            a.apply(book, r)
        if new:
            f = book.finding("A1", "dmarc.policy")
            return f"finding {f.status if f else None}"
        f = book.get(("A1", "dmarc.policy"))
        return f"finding {f.status if f else None}"

    fail = [ev("east", 89, FAILING), ev("west", 89, FAILING)]
    full_pass = [ev("east", 84), ev("west", 84)]
    print("F-084 FAIL at as_of 90 opens a finding, then:")
    show("  an earlier PASS (as_of 85):          ", lambda: finding([(fail, 90), (full_pass, 85)]))
    timeout = [ev("east", 95), ev("west", 95, [], "timeout")]
    show("  east PASS + west timeout (as_of 100): ", lambda: finding([(fail, 90), (timeout, 100)]))
    show(
        "  east PASS + west missing (as_of 100): ",
        lambda: finding([(fail, 90), ([ev("east", 95)], 100)]),
    )
    both = [ev("east", 95), ev("west", 95)]
    show("  east and west PASS (as_of 100):       ", lambda: finding([(fail, 90), (both, 100)]))
    return 0


if __name__ == "__main__":
    # F-085: output is UTF-8 whatever the console or locale default (cp1252 on Windows)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.exit(main(sys.argv))
