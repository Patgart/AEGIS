# WP-012 import and inventory view evidence (COORD-20261223-PO-006, DEV-080)

This evidence is offline and synthetic, and it uses only the standard library. It supports
[WP-012-import-and-inventory-design.md](../WP-012-import-and-inventory-design.md). It adds no
schema, product code, API, dependency, network traffic or real data. All names are under
reserved example domains.

- `inventory_model.py` is the reference model for import (file limits F1, row rules R1–R6) and
  for scoped views (V1–V3). It runs on the WP-011 model (`../wp-011-evidence/asset_model.py`),
  which it does not change. It adds one synthetic actor, `mgr_a_view_b` (views GA and GB,
  manages GA), and a per-actor export scope. Weakening flags exist only for the mutation check.
- `inventory_cases.py` holds the synthetic base world and 60 hand-written cases, each with its
  requirement references and expected outcome.
- `check_cases.py` checks:
  - the cases against the model;
  - traceability;
  - the properties V, H, G, I and S;
  - 19 weakened rules;
  - determinism across hash seeds, and that the committed matrix is current.

  With `--markdown` it writes [case-matrix.md](case-matrix.md).
- `logs/check-cases.txt` is the recorded output.

Commands (run from the repository root; Python 3.10 or later):

```
python3 -I -B docs/architecture/wp-012-evidence/check_cases.py
python3 -I -B docs/architecture/wp-012-evidence/check_cases.py --markdown > docs/architecture/wp-012-evidence/case-matrix.md
```

Results for DEV-080 ([log](logs/check-cases.txt)):

- 60/60 cases as expected.
- Properties: 1,400 actor × filter views, the hidden-versus-missing check and the
  invisible-versus-absent group check for 7 actors, and 2,304 import runs. 0 violations.
- 19/19 mutations detected.
- The matrix is identical under `PYTHONHASHSEED` 0 and 1.

Limits: this is a specification aid only. It has no persistence, transactions, concurrency,
streaming parser or performance measurement. The WP-011 limits (no real IDNA tables) also apply.
