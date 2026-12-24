<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-014 evidence: policy precedence and active scope guard (DEV-086)

Offline reference models for [WP-014-policy-and-scope-design.md](../WP-014-policy-and-scope-design.md)
(COORD-20261223-PO-014). Standard library only; synthetic names (`*.example`), actors and
addresses (documentation ranges 203.0.113.0/24 and 2001:db8::/32 stand in for public
addresses). No socket is opened: resolver answers, connections and reported peers are fixtures.

| File | Content |
|---|---|
| [policy_model.py](policy_model.py) | P1 to P9: layers, primary group, restrictions, write check, clamp, authority, display, audit; 10 mutation switches |
| [scope_model.py](scope_model.py) | S1 to S6: central guard, authorisation, CIDR grants, discovery, destinations (WP-007 `forbidden()` reused), discrete-time scheduler with bounded stop; 15 mutation switches |
| [wp014_cases.py](wp014_cases.py) | 58 hand-written cases (PC, SC, SD) with requirement trace |
| [check_wp014.py](check_wp014.py) | cases, properties PP1/PP2, SG1, SG2, SG3, all mutations, trace, determinism, committed matrix |
| [case-matrix.md](case-matrix.md) | generated (`--markdown`) |
| [logs/check-wp014.txt](logs/check-wp014.txt) | recorded run |

Commands (from the repository root; Python 3.13 or later):

```sh
python3 -I -B docs/architecture/wp-014-evidence/check_wp014.py           # about 1 minute
python3 -I -B docs/architecture/wp-014-evidence/check_wp014.py --markdown > docs/architecture/wp-014-evidence/case-matrix.md
PYTHONIOENCODING=cp1252 python3 -s -B docs/architecture/wp-014-evidence/check_wp014.py --markdown | cmp - docs/architecture/wp-014-evidence/case-matrix.md
```

The determinism check runs the generator in children with `-s -B`, an environment holding only
`PYTHONHASHSEED` and `PYTHONIOENCODING` (F-085 pattern), and compares seeds 0 and 1. CI runs
the same in the "WP-014 policy precedence and active scope guard" step.
