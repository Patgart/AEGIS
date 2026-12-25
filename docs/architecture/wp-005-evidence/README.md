<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-005 design evidence (DEV-052, revised in DEV-055)

Design-time evidence for [WP-005-permission-design.md](../WP-005-permission-design.md) and
[ADR-018](../../adr/ADR-018-scoped-rbac-and-service-accounts.md). Nothing here is product code,
nothing is imported by the backend or shipped in an image, and **no scenario has been executed
against product code**: there is no WP-005 implementation yet.

| File | Purpose |
|---|---|
| `permission_model.py` | Reference model of rules R1–R15 (registry, built-in roles, bindings, scope, all-of visibility, change validation with group authority, atomic role edits, fresh second factor, token issuance bounds, local-account migration). Standard library only. |
| `scenarios.py` | Synthetic world (groups G-A/G-B disjoint, empty G-C, overlapping G-O, ungrouped D-U, objects, results) and 96 hand-written scenarios plus 39 validation changes, each with principal, action, scope/target, path kind, expected status/ids and requirement references. |
| `check_matrix.py` | Compares every expectation with the model, checks that refused changes leave the state unchanged, checks traceability, runs ten mutation controls, and with `--write` regenerates `permission-matrix.md`. Explicit UTF-8 I/O. |
| `permission-matrix.md` | Generated matrix: built-in role table, scenarios, traceability, validation changes. |
| `logs/check-matrix.txt` | Recorded run. |

Run (from this directory): `python3 -I -B check_matrix.py` (exit 0 on PASS); `--write` regenerates the matrix. CI adds `-X warn_default_encoding -W error::EncodingWarning`, so any read or write that depends on the platform locale fails (the DEV-052 version raised it; the PO saw a false "stale" result on Windows without `-X utf8`).

Recorded result DEV-055 (Python 3.13.18, [log](logs/check-matrix.txt)): 96 scenarios, 39 changes, 135/135 agree, refused changes leave the state unchanged, traceability PASS, mutations caught: any-of visibility (9), global permission through group scope (1), no capability check (28), role edit without holder revalidation (6), non-atomic role edit (9), issuer authority from current members (3), no fresh second factor (4), token replacement without the issuer check (1), blanket promotion (3), cached authorisation (11); overall PASS. Regenerating with `--write` gives no diff.

DEV-078 (DEC-061 W-6, COORD-20261223-PO-003): `scope.authorise` added to the registry as a
global permission (platform and security administrator roles, not in the service-account
subset); scenarios GLB-05 (security administrator 200), GLB-06 (domain manager 403) and change
VAL-40 (service account bound to a role with it: refused). 98 scenarios, 40 changes, 138/138
agree, all ten mutation controls caught, matrix regenerated ([log](logs/check-matrix.txt)).

DEV-052 result for comparison: 81 scenarios, 11 changes, 92/92, four mutations.

Limits: the model and the expectations were written by the same author, so a shared
misconception is possible; the mutation controls show that the scenarios discriminate the
named weakened rules, not that the rules are the right ones. Performance, SQL plans,
real sessions/tokens and UI behaviour are planned, not measured.
