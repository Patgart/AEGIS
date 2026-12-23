# SPDX-License-Identifier: AGPL-3.0-only
"""PO-013 reproductions for WP-011/WP-012 (F-082, DEC-064 I-3b/I-3c/I-8) against any revision
of the models, so the same script prints the before and the after answers. Synthetic data only,
standard library only, output explicitly UTF-8 (F-085).

Usage (repository root; ROOT is a checkout or an extracted tree, default this one):
  python3 -I -B docs/architecture/wp-012-evidence/po013_probe.py [ROOT]
  mkdir /tmp/before && git archive 06eed6f docs/architecture | tar -x -C /tmp/before
  python3 -I -B docs/architecture/wp-012-evidence/po013_probe.py /tmp/before
"""

from __future__ import annotations

import csv
import importlib.util
import io
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(root: Path):
    path = root / "docs/architecture/wp-012-evidence/inventory_model.py"
    spec = importlib.util.spec_from_file_location("probed_inventory_model", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[spec.name] = mod  # type: ignore[union-attr]  (dataclasses look the module up)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]  (it adds its own wp-011 model)
    return mod


def answer(fn) -> str:
    try:
        return str(fn())
    except Exception as exc:  # the probe reports whatever escapes, refusals included
        return f"{type(exc).__name__}: {exc}"[:90]


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else HERE.parents[2]
    im = load(root)
    am = im.am
    print(f"models under: {'this checkout' if len(argv) < 2 else root}")

    def world():
        inv = im.Inventory()
        m = inv.m
        m.op_register("a.example", "public", "admin", "GA")  # A1
        m.op_register("b.example", "public", "admin", "GB")  # A2, hidden from mgr_a
        m.op_group_add("A1", "GB", "admin")  # A1 in GA and GB
        return inv

    # ---- F-082: stored export bound to one authorised snapshot ---------------------------
    def export(change, filters=None, ident=None):
        saved = {k: dict(v) for k, v in am.ACTORS.items()}
        try:
            inv = world()
            xid = inv.create_export("mgr_ab", **(filters or {}))
            stored = inv.exports[xid].text.splitlines()[1:]
            change(inv)
            text = inv.retrieve_export(ident or xid, "mgr_ab")
            table = list(csv.reader(io.StringIO(text, newline="")))
            col = table[0].index("groups")
            groups = [row[col] for row in table[1:]]
            return f"retrieved rows={len(stored)} groups column={groups}"
        finally:
            am.ACTORS.clear()
            am.ACTORS.update(saved)

    def view(scope):
        return lambda inv: am.ACTORS["mgr_ab"].__setitem__("domains.view", scope)

    def unchanged(inv):
        return None

    def no_export(inv):
        inv.export["mgr_ab"] = None

    print("F-082 A1 in GA+GB exported by mgr_ab:")
    print(f"  view limited to GA (PO case, partial):  {answer(lambda: export(view({'GA'})))}")
    print(f"  view withdrawn (complete loss):         {answer(lambda: export(view(None)))}")
    print(f"  access unchanged:                       {answer(lambda: export(unchanged))}")
    empty = {"tag": "zz"}
    print(f"  empty export, access unchanged:         {answer(lambda: export(unchanged, empty))}")
    print(f"  empty export, export withdrawn:         {answer(lambda: export(no_export, empty))}")
    print(f"  empty export, view withdrawn:           {answer(lambda: export(view(None), empty))}")
    print(
        f"  never-issued id X99 (missing):          "
        f"{answer(lambda: export(unchanged, None, 'X99'))}"
    )

    # ---- DEC-064 I-3b/I-3c/I-8: uniform refusal before any lookup ------------------------
    def bulk(name: str, mode: str, data: bytes | None = None):
        inv = world()
        data = data or f"name,group\r\n{name},GA\r\n".encode()
        if hasattr(inv, "import_file"):
            rep = inv.import_file("csv", data, "mgr_a", mode)
        else:
            rep = inv.import_rows(im.parse_csv(data, inv.w), "mgr_a", mode)
        pending = len(getattr(inv, "submissions", {}))
        rows = [(r.outcome, r.field) for r in rep.rows]
        return f"{rep.status} {rep.error or ''} rows={rows} pending={pending} events={inv.events}"

    for name, kind in (
        ("b.example", "hidden (GB)"),
        ("zz9.example", "absent"),
        ("a.example", "own visible"),
    ):
        for mode in ("preview", "atomic", "valid-only"):
            got = answer(lambda name=name, mode=mode: bulk(name, mode))
            print(f"I-3b import as mgr_a, {kind:12} {mode:10}: {got}")
    bad = b'name\r\n"unterminated\r\n'
    print(f"I-3b import as mgr_a, malformed CSV atomic: {answer(lambda: bulk('', 'atomic', bad))}")
    for name, kind in (("b.example", "hidden (GB)"), ("zz9.example", "absent")):

        def single(name=name):
            return world().m.op_register(name, "public", "mgr_a", "GA").result

        print(f"I-8 single registration as mgr_a, {kind}: {answer(single)}")

    def visible_manage():
        inv = world()
        return inv.m.op_tag("A1", "web", "mgr_a").result

    print(f"scoped management of a visible asset (tag A1 as mgr_a): {answer(visible_manage)}")
    return 0


if __name__ == "__main__":
    # F-085: output is UTF-8 whatever the console or locale default (cp1252 on Windows)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.exit(main(sys.argv))
