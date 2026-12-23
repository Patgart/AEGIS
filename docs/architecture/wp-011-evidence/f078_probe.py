# SPDX-License-Identifier: AGPL-3.0-only
"""F-078 probe (COORD-20261223-PO-003): the PO's reproduction against any revision of the model.

For mgr_b (domains.manage on GB only) and an asset A1 in GA, every actor-facing operation is
run once on A1 (hidden from mgr_b) and once on A9 (missing); two admin rows are controls (A1 is
visible to admin, so only the missing id must be refused). Prints both answers per operation
and whether they are the same. The model is loaded from the given path, so the DEV-075 model
can be probed unchanged (only operation forms it knows are used). Synthetic data only.

Usage (repository root):
  python3 -I -B docs/architecture/wp-011-evidence/f078_probe.py [MODEL_PATH]
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

OPS = (
    ("tag", "{id}", "pci", "mgr_b"),
    ("transition", "{id}", "archived", "mgr_b"),
    ("authorise", "{id}", "mgr_b"),
    ("authorise", "{id}", "admin"),
    ("transition", "{id}", "archived", "admin"),
    ("group_add", "{id}", "GB", "mgr_b"),
    ("criticality", "{id}", "high", "mgr_b"),
    ("assign", "{id}", "p_resp", "technical", "mgr_b"),
    ("confirm", "{id}", "sending", "mgr_b"),
)


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent / "asset_model.py"
    spec = importlib.util.spec_from_file_location("probed_model", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["probed_model"] = mod  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(mod)
    same = 0
    for template in OPS:
        answers = []
        for ident in ("A1", "A9"):
            model = mod.Model()
            mod.run(model, ("register", "a.example", "public", "mgr_a", "GA"))
            op = tuple(ident if x == "{id}" else x for x in template)
            try:
                res, changed = mod.run(model, op)
                answers.append((res.result, res.asset, res.event, changed))
            except Exception as exc:  # the defect is an exception
                answers.append(("exception", type(exc).__name__, repr(exc)))
        if template[-1] == "admin":  # A1 is visible to admin: a control, not a hidden pair
            verdict = "control"
        else:
            verdict = "same" if answers[0] == answers[1] else "DIFFERENT"
            same += verdict == "same"
        label = " ".join(x for x in template if x != "{id}")
        print(f"{verdict:9} {label}: hidden A1 -> {answers[0]}; missing A9 -> {answers[1]}")
    pairs = sum(t[-1] != "admin" for t in OPS)
    print(f"{same}/{pairs} operations answer a missing and a hidden asset alike")
    return 0


if __name__ == "__main__":
    # F-085: output is UTF-8 whatever the console or locale default (cp1252 on Windows)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.exit(main(sys.argv))
