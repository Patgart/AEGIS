# SPDX-License-Identifier: AGPL-3.0-only
"""PO-008 reproductions (F-079, F-080, DEC-063 I-3 and I-6) against any revision of the WP-012
model, side by side. Synthetic data only, standard library only.

Usage (repository root):
  python3 -I -B docs/architecture/wp-012-evidence/po008_probe.py [path/to/inventory_model.py]
  git show c9ead6f:docs/architecture/wp-012-evidence/inventory_model.py \
    > /tmp/old_inventory_model.py
  python3 -I -B docs/architecture/wp-012-evidence/po008_probe.py /tmp/old_inventory_model.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "wp-011-evidence"))  # the unchanged WP-011 model


def load(path: Path):
    spec = importlib.util.spec_from_file_location("probed_inventory_model", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[spec.name] = mod  # type: ignore[union-attr]  (dataclasses look the module up)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def base(im):
    inv = im.Inventory()
    inv.m.op_register("a.example", "public", "admin", "GA")
    inv.m.op_register("b.example", "public", "admin", "GB")
    return inv


def doc(domains) -> bytes:
    return json.dumps({"format": "aegis.domains.v1", "domains": domains}).encode()


def answer(fn) -> str:
    try:
        return str(fn())
    except Exception as exc:  # the probe reports whatever escapes
        return f"{type(exc).__name__}: {exc}"[:80]


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else HERE / "inventory_model.py"
    im = load(path)
    print(f"model: {path.name if len(argv) < 2 else path}")
    deep = b'{"format": "aegis.domains.v1", "domains": ' + b"[" * 600 + b"]" * 600 + b"}"

    def f079():
        try:
            return f"rows={len(im.parse_json(deep))}"
        except im.FileRefusedError as exc:
            return f"refused {exc}"

    print(f"F-079 600 nested arrays: {answer(f079)}")
    for tags in ("blue", [""], ["blue green"]):

        def f080(tags=tags):
            inv = base(im)
            rows = im.parse_json(doc([{"name": "n1.example", "tags": tags}]))
            rep = inv.import_rows(rows, "admin", "atomic")
            a = inv.m._find("public", "n1.example")
            return f"{rep.rows[0].outcome} stored={sorted(a.tags) if a else None}"

        print(f"F-080 tags {json.dumps(tags)}: {answer(f080)}")
    for name in ("b.example", "zz9.example"):

        def i3(name=name):
            inv = base(im)
            rows = im.parse_csv(f"name,group\r\n{name},GA\r\n".encode())
            rep = inv.import_rows(rows, "mgr_a", "preview")
            return [(r.outcome, r.field) for r in rep.rows]

        kind = "hidden (GB)" if name == "b.example" else "absent"
        print(f"I-3 preview as mgr_a, {kind} name: {answer(i3)}")
    for value in ("\nx", " =1", "\uff1d1"):
        print(f"I-6 safe_cell({value!r}): {answer(lambda value=value: repr(im.safe_cell(value)))}")
    return 0


if __name__ == "__main__":
    # F-085: output is UTF-8 whatever the console or locale default (cp1252 on Windows)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.exit(main(sys.argv))
