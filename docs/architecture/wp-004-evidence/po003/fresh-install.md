<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-106: fresh identity-enabled installation (COORD-20261226-PO-003, DEC-084)

DEV, 2026-12-26 (DEV-102). PO-003 found that installations I, R and U install the product release
before upgrading to the DEC-083 candidate, so a fresh identity-enabled installation was
unverified. Suite section 88 now creates two more disposable integrated installations, F and G,
from an empty directory with the candidate as their first and only release. I, R and U keep the
upgrade, relay, dual-stack, throttle, recovery and session challenge evidence unchanged.

## 1. Defect found and fixed

Running the fresh order exposed a dead end. `aegisctl install` of a release that serves identity,
on an installation without a key ring, ran the locked migration and selected the release, and only
`start` then refused for the missing ring. `aegisctl identity init` refuses on an installation
whose selected release serves identity (F-104: first use only), so the operator could no longer
initialise the ring without a reset.

`aegisctl install` now checks the ring (`require_ring`, the same check every start runs, DEC-082)
right after the edge preflight and before it creates a network, starts the database, runs a
migration or selects a release. Custody semantics are unchanged: the same refusal, earlier. Two
crash-test points were added for the interruption proofs (`install-migrated` after the migration,
`install-selected` after the selection); like every `fault()` point they only end or pause the
process when the suite sets `AEGIS_TEST_FAULT`.

## 2. What F and G prove

| Step | Installation F (client containers over HTTPS) | Expected and observed |
|---|---|---|
| F1 custody bootstrap | `init`, `release-add candidate` only; `install candidate` before `identity init` | exit 5 before anything: no `current.json`, no container of the project |
| F1 interrupted init | `identity init` killed after staging the ring; `install` again; `identity init`; `keyring-check`; `identity init` again | 137; install still refused (exit 5, no container); init resumes its own record; ring verified; a second init refused (exit 5) |
| F2 interrupted install | `install candidate` killed after the migration; `start`; `install candidate` | 137; nothing selected; start refused (not installed); install completes; 20 migrations, DML-only grants |
| F3 open setup, unauthorised access | enrolment state, accounts, readiness; `GET /api/v1/session`, `GET /api/v1/jobs` | open, 0 accounts; 401 and 404 |
| F4 setup token | `identity setup-token` without a terminal; issued twice on a terminal | refused (exit 5); the replaced token gets 409 `setup-unavailable`; pre-auth and setup refusals as on I |
| F5 setup race | 16 setup contexts, 16 concurrent completions | exactly one 201, the others 409; one account; setup-token refused afterwards (exit 3); old token refused |
| F6 sessions | rotation, TOTP MFA and re-enrolment, revocation, replay, sign-out; signed-out cookie | as on I; 401 on every request; canary scan clean |

| Step | Installation G (real browser) | Expected and observed |
|---|---|---|
| G1 interrupted install | `identity init`; `install candidate` killed after the release is selected; `install` again; `start` | 137; selected; install refused (already installed, exit 5); start serves; 20 migrations |
| G2 browser enrolment | the routed `/setup` with the installer's token (the replaced one refused first) | 32 browser checks (as U3: CSP, route guard, errors, MFA, recovery codes once, nothing stored, CSRF rotation, sign-out revokes) |
| G3 browser sign-in | the routed `/sign-in` | 18 browser checks (as U4) |

Both installations' observed responses go to the parity check (P) with the others. F and G are
separate because the setup race and the browser enrolment each need open setup.

## 3. Evidence

- Local run (this container: binary psycopg variant, IPv4, Docker 29.9.3; the candidate release
  of the local fixtures; `aegisctl` of this change): [logs/local-section88-FG.log](logs/local-section88-FG.log),
  70 steps, 0 mismatches, setup 32/32 and sign-in 18/18 browser checks.
- CI on both architectures (system variant): see [dev-102.md](../../deploy-accounting/dev-102.md).
- Operator steps and failure recovery: [runbook section 4c](../../../administration/updates-and-recovery.md).

## 4. Not covered

Real port 443 and a public certificate, public activation, a product release that routes identity
(DEC-083/084 exclusions). A fresh installation with relay mode or IPv6 is not repeated: relay and
dual stack are proven on the upgraded installations R and U with the same candidate.
