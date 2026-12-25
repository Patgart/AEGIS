<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-014 evidence: policy precedence and active scope guard (DEV-086; revision 2, DEV-087)

Offline reference models for [WP-014-policy-and-scope-design.md](../WP-014-policy-and-scope-design.md)
(COORD-20261223-PO-014; revision 2 for COORD-20261224-PO-002: F-086, F-087, F-088 and the
DEC-065 directions). Standard library only; synthetic names (`*.example`), actors and
addresses (documentation ranges 203.0.113.0/24 and 2001:db8::/32 stand in for public
addresses). No socket is opened: resolver answers, connections and reported peers are fixtures.

| File | Content |
|---|---|
| [policy_model.py](policy_model.py) | P1 to P9 and P3a: layers, primary group, validated restrictions, confirmed loosening with preview, write check, clamp, authority, redacted display, audit; 13 mutation switches |
| [scope_model.py](scope_model.py) | S1 to S6: central guard (group conflict blocks new starts), authorisation, canonical private-range CIDR grants, discovery, step binding and redirect parsing, destinations (WP-007 `forbidden()` reused), discrete-time scheduler holding workers to the actual step end, commit recheck, bounded stop; 21 mutation switches |
| [wp014_cases.py](wp014_cases.py) | 72 hand-written cases (PC, SC, SD) with requirement trace |
| [check_wp014.py](check_wp014.py) | cases, properties PP1/PP2, SG1, SG2, SG3, SG4, all mutations, trace, determinism, committed matrix |
| [po002_probe.py](po002_probe.py) | the PO-002 reproductions (F-086, F-087, F-088) against any extracted tree |
| [case-matrix.md](case-matrix.md) | generated (`--markdown`) |
| [logs/check-wp014.txt](logs/check-wp014.txt) | recorded run (72/72 cases, 0 violations, 34/34 mutations) |
| [logs/po002-probe-before.txt](logs/po002-probe-before.txt), [logs/po002-probe-after.txt](logs/po002-probe-after.txt) | PO-002 probe on the DEV-086 tree `842c68d` and on this tree |

Commands (from the repository root; Python 3.13 or later):

```sh
python3 -I -B docs/architecture/wp-014-evidence/check_wp014.py           # about 1.5 minutes
python3 -I -B docs/architecture/wp-014-evidence/check_wp014.py --markdown > docs/architecture/wp-014-evidence/case-matrix.md
PYTHONIOENCODING=cp1252 python3 -s -B docs/architecture/wp-014-evidence/check_wp014.py --markdown | cmp - docs/architecture/wp-014-evidence/case-matrix.md
python3 -I -B docs/architecture/wp-014-evidence/po002_probe.py
mkdir /tmp/before002 && git archive 842c68d docs/architecture | tar -x -C /tmp/before002
python3 -I -B docs/architecture/wp-014-evidence/po002_probe.py /tmp/before002
```

In the probe, "resolutions" and "dials" count the whole job: for the two redirect lines the 1
is the first (connect) step; the refused redirect adds none (SC-25 asserts this for 13
redirects). The before tree has no dial counter ("not counted").

`scope_model.py` imports the WP-007 address rule from
`docs/architecture/wp-007-evidence/client/outbound.py`; a copy of `wp-014-evidence` without
that file stops at import with an error naming it (the PO's first staging in PO-001 omitted
it). Copy `docs/architecture` whole, as `git archive` above does.

The determinism check runs the generator in children with `-s -B`, an environment holding only
`PYTHONHASHSEED` and `PYTHONIOENCODING` (F-085 pattern), and compares seeds 0 and 1. CI runs
the same in the "WP-014 policy precedence and active scope guard" step.
