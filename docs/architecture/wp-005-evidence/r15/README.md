<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-005 R15 evidence rule (COORD-20261222-PO-007)

This is design evidence only: no migration, schema, runtime or binding exists. The rule is in
[WP-005 design §8.1](../../WP-005-permission-design.md) (E1–E7), and the decision context is
DEC-030 as recorded in [ADR-018](../../../adr/ADR-018-scoped-rbac-and-service-accounts.md).

| File | Purpose |
|---|---|
| `r15.py` | The rule as a pure function over rows shaped like `identity_securityevent`, `identity_enrolmentstate` and `identity_account`, plus five mutation switches |
| `check_r15.py` | 16 synthetic cases with expected results and the five mutation controls (no database) |
| `test_r15_real_events.py` | The rule on rows written by the real identity code (enrolment, recovery `--new-admin`, ordinary recovery, key ring reset) on a disposable PostgreSQL database with a synthetic K1 ring |
| `run.sh` | Both, plus two mutation controls on the real rows; CI step "WP-005 R15 evidence rule" |

## What it shows

- **Mapping on real rows.** The rule relies on four facts, all of which hold on real rows:
  - the actor of `enrolment-completed` is the account id;
  - its target is `token-version:<row version>`;
  - its time equals `created_at` and `completed_at`;
  - `host-recovery-completed` has the same shape for both recovery paths (actor `host`, target
    `<id>:sessions=<n>`, outcome `success`), so it cannot be evidence.
- **Ordinary recovery cannot promote.** After `--new-admin` recovery, and ordinary recovery of
  both accounts, only the enrolled account is proven (R15-02 to R15-04, and the real rows).
- **Every outcome that binds nobody.** Missing evidence (R15-05, R15-06, R15-14, and real rows
  with the enrolment event deleted) binds nobody, as does:
  - ambiguous evidence: two events, or two accounts created at the same instant (R15-07,
    R15-13);
  - superseded evidence: a different token version, an enrolment row that is not completed, an
    actor that is missing or not an id, or different times (R15-08 to R15-12).
  All of them are reported as `no-administrator` when nobody is proven.
- **Restrictions kept.** An inactive account (R15-15), or one that must re-enrol after a key
  ring reset (R15-16, and real rows), is bound but cannot act.

## Results

[r15-evidence.txt](logs/r15-evidence.txt):

- 16 cases, 0 problems.
- All five mutations are caught by the synthetic cases:
  - recovery counted as evidence;
  - first of several events accepted;
  - token version ignored;
  - times ignored;
  - restrictions dropped.
- 4 of 4 real-row tests pass, and two mutations are caught on real rows.

The WP-005 matrix (`../check_matrix.py`) was re-run with regeneration: no change
([check-matrix.txt](../logs/check-matrix.txt)).

## Limits

- The rule is only as trustworthy as the event table while `aegis_app` can alter it (WP-006 G3).
- The real-row probe uses a direct database update to make the enrolled administrator unusable
  before `--new-admin`. That is a synthetic stand-in for a lost authenticator.
