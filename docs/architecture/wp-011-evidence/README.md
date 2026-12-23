# WP-011 asset identity evidence (COORD-20261222-PO-026, DEV-075)

Offline, synthetic, standard library only. Supports
[WP-011-asset-identity-design.md](../WP-011-asset-identity-design.md). No schema, product code,
network traffic or DNS query; names are under reserved example domains.

- `asset_model.py`: reference model of the proposed rules (identity key, normalisation,
  duplicates, groups and tags, responsible persons, classifications, lifecycle, assessment
  authorisation, DNS perspectives). Weakening flags exist only for the mutation check.
- `cases.py`: 70 hand-written cases with requirement references and expected outcomes.
- `check_cases.py`: checks the cases against the model, traceability, an exhaustive
  authorisation property (every sequence of up to four operations from two starts) and 18
  weakened rules; `--markdown` writes [case-matrix.md](case-matrix.md).
- `logs/check-cases.txt`: recorded output.

Command (repository root; Python 3.10+):

```
python3 -I -B docs/architecture/wp-011-evidence/check_cases.py
python3 -I -B docs/architecture/wp-011-evidence/check_cases.py --markdown > docs/architecture/wp-011-evidence/case-matrix.md
```

Limits: a specification aid only. It does not implement the IDNA 2008 validity, contextual or
bidi rules, persistence, concurrency or the WP-005 second-factor rule; see the design note
sections 4.1 and 6.
