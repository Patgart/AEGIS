# WP-011 asset identity evidence (COORD-20261222-PO-026, DEV-075; revision 2 COORD-20261223-PO-003, DEV-078; revision 3 COORD-20261223-PO-013, DEV-085)

Offline, synthetic, standard library only. Supports
[WP-011-asset-identity-design.md](../WP-011-asset-identity-design.md). No schema, product code,
network traffic or DNS query; names are under reserved example domains.

- `asset_model.py`: reference model of the proposed rules (identity key, normalisation,
  duplicates, groups and tags, responsible persons, classifications, lifecycle, assessment
  authorisation, DNS perspectives, the single lookup for missing and hidden assets of F-078,
  the DEC-061 decisions, lists, and the DEC-064 refusal of scoped registration before any
  input check or lookup). Weakening flags exist only for the mutation check.
- `cases.py`: 93 hand-written cases with requirement references and expected outcomes.
- `check_cases.py`: checks the cases against the model, traceability, an exhaustive
  authorisation property (every sequence of up to four operations from two starts, states
  keyed in a canonical order), the F-078 missing-versus-hidden property (490 pairs: every actor,
  every actor-facing operation, a hidden asset in every state against a missing id), the
  DEC-064 scoped-registration property (480 requests) and 24 weakened rules; `--markdown` writes [case-matrix.md](case-matrix.md).
- `f078_probe.py` (F-078): the PO's reproduction against any model revision: for mgr_b and a
  GA asset, each actor-facing operation on the hidden asset and on a missing id, side by side.
- `logs/check-cases.txt`, `logs/f078-legacy-1929cb6.txt`: recorded output.

Command (repository root; Python 3.10+):

```
python3 -I -B docs/architecture/wp-011-evidence/check_cases.py
python3 -I -B docs/architecture/wp-011-evidence/f078_probe.py
git show 1929cb6:docs/architecture/wp-011-evidence/asset_model.py > /tmp/old_asset_model.py
python3 -I -B docs/architecture/wp-011-evidence/f078_probe.py /tmp/old_asset_model.py
python3 -I -B docs/architecture/wp-011-evidence/check_cases.py --markdown > docs/architecture/wp-011-evidence/case-matrix.md
```

Results DEV-085 ([log](logs/check-cases.txt)): 93/93 cases; authorisation property 1,153
states, 36,896 operations, 0 violations; missing-versus-hidden 490 pairs, 0 violations;
scoped registration 480 requests, 0 violations; 24/24 mutations detected (`scoped_registration`
replaces DEV-078's `leak_duplicate`, whose rule DEC-064 makes unreachable). Output is written
as UTF-8 whatever the console encoding (F-085). Before and after for single registration by a
group manager: [WP-012 `po013_probe.py`](../wp-012-evidence/po013_probe.py).

Results DEV-078: 88/88 cases; authorisation property 1,153
states, 36,896 operations, 0 violations; missing-versus-hidden 490 pairs, 0 violations;
24/24 mutations detected. The same counts for every `PYTHONHASHSEED` (DEV-075's 1,205 states
varied with the seed; corrected). The DEV-075 model at 1929cb6 raised `KeyError` for a missing
id in transition, authorise and every attribute change ([legacy log](logs/f078-legacy-1929cb6.txt)).

Limits: a specification aid only. It does not implement the IDNA 2008 validity, contextual or
bidi rules, persistence or concurrency, and checks the WP-005 second-factor rule only for
authorisation; see the design note sections 4.1 and 6.
