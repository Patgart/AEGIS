<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-005 design evidence (DEV-052)

Design-time evidence for [WP-005-permission-design.md](../WP-005-permission-design.md) and
[ADR-018](../../adr/ADR-018-scoped-rbac-and-service-accounts.md). Nothing here is product code,
nothing is imported by the backend or shipped in an image, and **no scenario has been executed
against product code**: there is no WP-005 implementation yet.

| File | Purpose |
|---|---|
| `permission_model.py` | Reference model of rules R1–R11 (registry, built-in roles, bindings, scope, all-of visibility, change validation). Standard library only. |
| `scenarios.py` | Synthetic world (groups G-A/G-B disjoint, ungrouped D-U, objects, results) and 81 hand-written scenarios plus 11 validation changes, each with principal, action, scope/target, path kind, expected status/ids and requirement references. |
| `check_matrix.py` | Compares every expectation with the model, checks traceability (each requirement has positive and negative scenarios), runs four mutation controls, and with `--write` regenerates `permission-matrix.md`. |
| `permission-matrix.md` | Generated matrix: built-in role table, scenarios, traceability, validation changes. |
| `logs/check-matrix.txt` | Recorded run. |

Run (from this directory): `python3 -I -B check_matrix.py` (exit 0 on PASS); `--write` regenerates the matrix.

Recorded result (Python 3.13.18): 81 scenarios, 11 changes, 92/92 agree, traceability PASS,
mutations caught: any-of visibility (8 scenarios), global permission through group scope (1),
no capability check (19), cached authorisation (9); overall PASS.

Limits: the model and the expectations were written by the same author, so a shared
misconception is possible; the mutation controls show that the scenarios discriminate the
named weakened rules, not that the rules are the right ones. Performance, SQL plans,
real sessions/tokens and UI behaviour are planned, not measured.
