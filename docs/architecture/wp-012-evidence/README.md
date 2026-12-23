# WP-012 import and inventory view evidence (COORD-20261223-PO-006, DEV-080; revision 2 COORD-20261223-PO-008, DEV-081)

Offline, synthetic, standard library only. Supports
[WP-012-import-and-inventory-design.md](../WP-012-import-and-inventory-design.md). No schema,
product code, API, dependency, network traffic or real data. Names are under reserved example
domains.

- `inventory_model.py`: reference model for import (file limits F1, rows R1–R7, the DEC-063 I-3
  review of scoped submissions) and scoped views (V1–V3, stored exports with the all-of re-check,
  both CSV writers). It runs on the WP-011 model (`../wp-011-evidence/asset_model.py`), which it
  does not change. It adds one synthetic actor, `mgr_a_view_b` (views GA and GB, manages GA),
  and a per-instance export scope. Weakening flags exist only for the mutation check.
- `inventory_cases.py`: the synthetic base world and 94 hand-written cases, each with its
  requirement references and expected outcome.
- `check_cases.py`: checks the following, and writes [case-matrix.md](case-matrix.md) with
  `--markdown`:
  - the cases against the model;
  - traceability;
  - the properties V, H, G, G2, I, A, T, X and S;
  - 25 weakened rules;
  - determinism across hash seeds, and that the committed matrix is current.
- `po008_probe.py`: the PO-008 reproductions (F-079, F-080, I-3, I-6) against any revision of the
  model, side by side.
- `logs/`: recorded output:
  - `check-cases.txt`;
  - `po008-probe.txt` (this revision);
  - `po008-legacy-c9ead6f.txt` (the DEV-080 model).

Commands (repository root; Python 3.10+):

```
python3 -I -B docs/architecture/wp-012-evidence/check_cases.py
python3 -I -B docs/architecture/wp-012-evidence/po008_probe.py
git show c9ead6f:docs/architecture/wp-012-evidence/inventory_model.py > /tmp/old_inventory_model.py
python3 -I -B docs/architecture/wp-012-evidence/po008_probe.py /tmp/old_inventory_model.py
python3 -I -B docs/architecture/wp-012-evidence/check_cases.py --markdown > docs/architecture/wp-012-evidence/case-matrix.md
```

Results for DEV-081 ([log](logs/check-cases.txt)):
- 94/94 cases.
- All properties: 0 violations.
- 25/25 mutations detected.
- The matrix is identical under `PYTHONHASHSEED` 0 and 1.

The DEV-080 model at `c9ead6f` ([legacy log](logs/po008-legacy-c9ead6f.txt)):
- raised `RecursionError` for 600 nested arrays;
- accepted the tags `"blue"`, `[""]` and `["blue green"]`;
- answered `name-unavailable` for a hidden name versus `ok` for an absent one in preview;
- left LF, leading-space and full-width formula prefixes unescaped.

Limits: a specification aid only. It has none of the following:
- persistence, transactions or concurrency;
- a reviewer workflow beyond one decision;
- a streaming parser;
- performance measurement;
- tests against real spreadsheet applications.

The WP-011 limits (no real IDNA tables) apply.
