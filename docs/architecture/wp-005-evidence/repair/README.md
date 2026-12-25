<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-005 host-only administrator repair: synthetic evidence (COORD-20261222-PO-010)

This folder is design evidence only. There is no command, migration, binding table or event
action. The proposal is [WP-005 design §8.2](../../WP-005-permission-design.md) (H1–H8).

| File | Purpose |
|---|---|
| `repair.py` | The rules as a reference model, with eight mutation switches (`AEGIS_REPAIR_MUTATION`) |
| `check_repair.py` | 26 synthetic scenarios plus the mutation loop. The starting bindings come from the real R15 rule (`../r15/r15.py`) on synthetic rows |

The checker runs on the standard library only, with no database and with encoding warnings
treated as errors:

```
python3 -X warn_default_encoding -W error::EncodingWarning -I -B check_repair.py
```

## What it shows ([check-repair.txt](logs/check-repair.txt))

All 26 scenarios pass, and all 8 mutations are caught.

**F-066 (COORD-20261222-PO-012, DEC-030).** The commit used to check only H1 and the binding
version, so a target disabled after the preparation was still bound. It now revalidates the
target under the lock. Nine changes between prepare and commit are each refused with no
grant, no version step and one refusal event carrying the reason class:

| Change between prepare and commit | Refusal |
|---|---|
| Target removed | `unknown-account` |
| Target substituted (same name, new account) | `target-changed` |
| Target renamed | `target-changed` |
| Target renamed, and its name taken by another account | `target-changed` |
| Target disabled | `target-inactive` |
| Target restricted (must re-enrol) | `target-restricted` |
| A restricted administrator bound concurrently | `restricted-administrator` |
| A usable administrator bound concurrently | `administrator-exists` |
| A binding added and removed again | `concurrent-change` |

Also under DEC-030:

- A target that must re-enrol is refused at preparation; after host recovery the same
  repair grants.
- A missing R15 disposition is refused (`no-r15-disposition`).
- New mutations, each caught: no target revalidation (6 scenarios fail); restricted target
  accepted (2); no R15 disposition needed (1).

Earlier results, still valid:

- **Missing versus restricted provenance.** With missing, ambiguous or superseded evidence, or
  recovery-only evidence, nobody is bound and the repair grants exactly the named account.
  With a restricted or inactive proven administrator, the repair is refused
  (`restricted-administrator`). Host recovery lifts the restriction without any grant.
- **Concurrent grants.** Two repairs prepared at the same time: exactly one grants, and the
  other is refused under the lock. A repair prepared before an unrelated binding change is
  refused (`concurrent-change`).
- **Last-administrator protection.** The only usable administrator cannot be removed. A
  re-run after a repair is refused (`administrator-exists`).
- **Recovery is separate.** Ordinary host recovery and `--new-admin` bind nobody.
- **Invoker.** The login uid is recorded as `uid:<n>`. An unset or non-numeric value is
  recorded as `uid:unknown`.
- **Mutations caught:**
  - recovery grants;
  - no re-check under the lock;
  - a restricted administrator treated as none;
  - the last administrator unprotected;
  - no confirmation;
  - since F-066: no target revalidation, restricted target accepted, no R15 disposition.

## Limits

- Concurrency is modelled by interleaving prepare and commit in one process. The PostgreSQL
  lock (`FOR UPDATE` on the binding-set row) is part of the proposal, not tested here, because
  no binding table exists yet.
- The event actions `administrator-repaired` and `administrator-repair-refused` would be a
  schema change and are not requested.
