# SPDX-License-Identifier: AGPL-3.0-only
"""PO-002 reproductions (F-086, F-087, F-088) against a WP-014 model tree.

Usage: python3 -I -B po002_probe.py [ROOT]
ROOT is a repository tree (default: this checkout); the before evidence runs it against
`git archive 842c68d docs/architecture` extracted elsewhere. Synthetic, no sockets.
"""

from __future__ import annotations

import sys
from pathlib import Path


def load(root: Path):
    sys.path.insert(0, str(root / "docs" / "architecture" / "wp-014-evidence"))
    import policy_model as pm
    import scope_model as sm
    import wp014_cases as c

    return pm, sm, c


def attempt(fn):
    try:
        return fn()
    except Exception as exc:  # the before tree raises; show the class
        return f"{type(exc).__name__}"


def main(argv: list[str]) -> int:
    here = Path(__file__).resolve().parents[3]
    root = Path(argv[1]).resolve() if len(argv) > 1 else here
    pm, sm, c = load(root)
    print(f"models under: {'this checkout' if root == here else root}")

    def world():
        w = c._world({}, {"www.a.example": [[c.PUB]], "b.example": [[c.PUB]]})
        w.authorise("org_admin", "www.a.example", ("active",), ((0, 60),))
        return w

    def show(j, w) -> str:
        n = sum(w.resolutions.values())
        a = getattr(w, "attempts", "not counted")
        return f"{j.status} {j.reason or '-'}; steps {len(j.executed)}; resolutions {n}; dials {a}"

    print("F-086 step target binding (only www.a.example authorised):")
    for label, steps in (
        ("direct step to b.example", [("connect", "b.example", 3)]),
        (
            "redirect to https://www.a.example:0/",
            [("connect", "www.a.example", 3), ("redirect", "https://www.a.example:0/", 3)],
        ),
        (
            "redirect to https://www.a.example:abc/",
            [("connect", "www.a.example", 3), ("redirect", "https://www.a.example:abc/", 3)],
        ),
        ("direct step to WWW.A.EXAMPLE. (noncanonical)", [("connect", "WWW.A.EXAMPLE.", 3)]),
        ("control: same target", [("connect", "www.a.example", 3)]),
    ):
        w = world()
        j = sm.Job("J1", "www.a.example", "web.tls", steps)
        r = attempt(lambda w=w, j=j: sm.run(w, [j], [], horizon=30))
        print(f"  {label:45}: {r if isinstance(r, str) else show(j, w)}")
    w = c._world({}, {"www.a.example": [["127.0.0.1"]]})
    g = w.authorise("org_admin", "www.a.example", ("active",), ((0, 60),), ("127.0.0.1/32",))
    j = sm.Job("J1", "www.a.example", "web.tls", [("connect", "www.a.example", 3)])
    sm.run(w, [j], [], horizon=30)
    print(f"  loopback /32 grant: {g}; step {j.status} {j.reason or '-'}")

    print("F-087 worker capacity and result commitment (one worker):")
    w = world()
    j1 = sm.Job("J1", "www.a.example", "web.tls", [("connect", "www.a.example", 11)])
    j2 = sm.Job("J2", "www.a.example", "web.tls", [("connect", "www.a.example", 1)])
    sm.run(w, [j1, j2], [], horizon=40)
    spans = [(s, e) for s, e, _ in j1.executed]
    j2_starts = [s for s, _, _ in j2.executed]
    print(f"  J1 11 s step: {j1.status} {j1.reason or '-'} {spans}; J2 starts at {j2_starts}")
    w = world()
    j = sm.Job("J1", "www.a.example", "web.tls", [("connect", "www.a.example", 5)])
    sm.run(w, [j], [(2, "set_kill", ("org_admin", True))], horizon=30)
    print(
        f"  kill at 2 during sole 5 s step: {j.status} {j.reason or '-'}; outcome {sm.outcome(j)}"
    )

    print("F-088 restriction validation (org_admin, web.tls):")
    for f, v in (
        ("max_interval", -1),
        ("mandatory", "false"),
        ("min_severity", "urgent"),
        ("max_interval", True),
    ):
        p = pm.PolicyStore()
        r = attempt(lambda p=p, f=f, v=v: p.restrict("org_admin", "web.tls", f, v))
        stored = p.org_restrictions.get("web.tls", {}).get(f, "-")
        eff = attempt(lambda p=p: p.resolve("a.example")["checks"]["web.tls"])
        if isinstance(eff, dict):
            eff = f"enabled {eff['enabled']['value']}, interval {eff['interval']['value']}"
        print(f"  {f}={v!r}: {r}; stored {stored!r}; effective {eff}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    raise SystemExit(main(sys.argv))
