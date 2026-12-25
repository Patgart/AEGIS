<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# PO-010/011: session invalidation in the installer, operator outcome after a restore (COORD-20261225-PO-010/011, DEC-076/077)

Submitted for PO review in COORD-20261225-DEV-098; not accepted, not activated. Identity still runs only in the test-only fixture releases (`fidentity` and the PO-010 variants below); no product identity registration, product migration, public contract lock, new dependency, K1 policy change, WP-009 or WP-005 work, real infrastructure or release. Revision 5 stays authoritative.

## 1. What changed

| Item | Change | Where |
|---|---|---|
| Installer invalidation (PO-010 item 1, DEC-076) | `_sessions_before_finalize`: called after a successful migration job (`update`, and `resolve` when the target's migrations are complete) and after `RESTORED_VERIFIED` (`recover`), always **before** `finalizing` is recorded; never inside `_finalize` | `deploy/bundle/aegisctl` |
| Decision from trusted evidence | `_session_plan`: the verified record's applied migrations at capture (`state.applied`) and the selected release's signed manifest. Restore of a database with `identity.*`/`sessions.*` → invalidate; store transition (identity at capture without `identity.0005`, target with it) → invalidate; everything else → keep | `deploy/bundle/aegisctl` |
| Target and capability checks | the database carries this update's open marker (update) or recovery attestation (recover) with the record digest; the session tables the evidence requires exist; the selected image has `identity.sessions` (probe in a one-off container); afterwards every session table is empty | `deploy/bundle/aegisctl` |
| Failure handling | update path: `Stop(4)`, journal unchanged (`migrating`), `resolve` repeats; recovery path: existing `recovery-refused` + `refused_databases`, exit 4, a new `recover` uses a fresh database. No new journal step, record field or outcome | `deploy/bundle/aegisctl` |
| Crash-test points | `sessions-before-invalidate`, `sessions-invalidated` (the existing `AEGIS_TEST_FAULT` hook; can only kill or pause) | `deploy/bundle/aegisctl` |
| **F-098** (found here, fixed) | The recovery gate refused **every** restore of a database with identity: PostgreSQL prints Django's varchar `IN` check constraints differently after `pg_dump`/`pg_restore` ([diff](logs/f098-shape-diff.txt)). `canonical_shape_item` rewrites exactly that form to the restored one; nothing else is normalised | `backend/src/aegis/ops/state.py`, `backend/tests/test_state_shape.py`, `backend/identity_tests/migrations-pg.sh` |
| Fixture releases (test only) | `fidnext` (one expand-safe migration: ordinary update), `fidbroken` (plus a non-atomic migration that commits and fails: RESTORE_REQUIRED), `fidlegacy` (fixture, identity and apidev exactly as at DEV-095 `79dcdce`: raw-key sessions, 19 migrations, renamed only) | `deploy/tests/fixtures/identity/`, `deploy/tests/build-fixture-releases.sh`, `deploy/ruff.toml` |
| Host recovery adapter (PO-011 item 1, test only) | drives the approved `python -m identity.recover` on a pseudo-terminal; no secret in arguments or output (transcript redacted), new credentials only in the client's private state | `deploy/tests/identity-host-recovery.py` |
| Suite section 88 W and X | two more disposable integrated installations (ports 8463/8464, edges 10.174.123/124.0/24) | `deploy/tests/identity-integration.sh`, `run-deployment-tests.sh` (cleanup) |
| Docs | operator runbook §4a (control flow, failure matrix, operator steps, unsupported rollback), ADR-033 implementation notes, ADR-034 D5 | `docs/administration/updates-and-recovery.md`, `docs/adr/` |

## 2. Control flow (where the invalidation sits)

```
update:   stopping-writers → capturing → captured → migrating → [migrate ok] → SESSIONS → finalizing → close marker → select → start → closed
resolve:  migrating + target complete → SESSIONS (again, safe: never served) → finalizing …
          finalizing → finish (no SESSIONS)
recover:  restore-required → restoring → recovery-gate → RESTORED_VERIFIED → SESSIONS → finalizing → close marker (restored) → select → start
          SESSIONS failure → recovery-refused (attempt database kept) → recover again (fresh database)
resolve:  restoring / recovery-gate → abandon attempt → restore-required (exit 3)
SESSIONS: quiesce (no writer, app and proxy stopped) → db up → bound to this update? → plan from record + signed manifest
          → not needed (identity-free / ordinary) | required tables present? → image has identity.sessions? → invalidate (1 tx, ACCESS EXCLUSIVE, lock_timeout 5 s) → all session tables empty?
```

Failure matrix and operator actions: [updates-and-recovery §4a](../../../administration/updates-and-recovery.md#4a-sign-in-sessions-after-an-update-or-a-recovery-dec-075-p-2p-3-dec-076).

## 3. Evidence (suite section 88, real PostgreSQL 18, packaged app, Caddy, HTTPS with verification)

Local run of the whole section at the working tree of the handoff (fixture images from one base): see [88-wx-local.txt](logs/88-wx-local.txt) (W and X: suite steps, aegisctl lines, counts only). CI: dual-platform deploy, accounted in [dev-098.md](../../deploy-accounting/dev-098.md).

| PO-010 item 2 requirement | Case | Shown by |
|---|---|---|
| Fresh install | X: `install fidlegacy` (identity release as first release); I, R, V, W: product release installs | X, I1, R1, V1, W1 |
| Baseline upgrade (identity-free → identity) | W1 `update fidlegacy`: "not needed (identity-free at capture; no session rows now)"; I2, R1, V1 `update fidentity` | W1 |
| Legacy transition | W2 `fidlegacy → fidentity`: raw-key rows (legacy=2) removed with the target image; old (`w-a`), revoked (`w-b`) and setup (`admin-s1`) cookies 401; identity state fingerprint equal before/after; fresh sign-in 200, digest row only | W2 |
| Ordinary update keeps sessions | W3 `fidentity → fidnext`: "not needed (ordinary update …)"; live cookie still 200 | W3 |
| Identity-bearing restore | W5 to W8: `fidbroken` fails non-atomically (RESTORE_REQUIRED), `recover`; session from before the update 401, identity state equal to the backup's, fresh sign-in | W5–W8 |
| Unsafe control (isolated only) | W4: the DEV-097 `aegisctl` (8e47c2d, no invalidation) recovers the same situation and the restored session answers 200 | W4 |
| Interrupted invalidation, failure, retry | W2 and W5: a competing transaction holds the digest store; `invalidate` exits 1 ("nothing was changed, retry"); aegisctl exit 4, nothing serves; rows unchanged; retry succeeds | W2, W5 |
| Crash after invalidation, before selection | W2 (update: `resolve` repeats it on the never-served database), W6 (recover: `resolve` abandons the attempt, exit 3; new `recover` restores and invalidates a fresh database) | W2, W6 |
| Crash after selection | W7: `finalizing`, not serving; `resolve` finishes with **no** invalidation in its output | W7 |
| Crash after start | W8: the restored release serves; a session created after the start survives `resolve` (no invalidation, 200 afterwards) | W8 |
| No early serving | `w_not_serving` (no app container running and no 2xx/401/403 through the proxy) after every stop, refusal and crash before start | W2, W5–W7, X |
| Unsupported rollback refusal | X: restore to `fidlegacy` (no `identity.sessions`): `REFUSED`, exit 4, `recovery-refused`, nothing serves; refused again on retry | X |
| No secret output | canary scan of W (43 canaries incl. the recovered credentials; negative control detected; no hits); invalidation prints counts only | W9 |

PO-011 item 1 (operator outcome). Existing cases are linked with their scope rather than repeated; new coverage is W9 and the restore cases.

| PO-011 flow | Evidence | Scope |
|---|---|---|
| Host enrolment (setup token issue), replacement and expired tokens | section 88 I3 (`id_issue`, expired and superseded tokens 409), AC-03 race, AC-05 closed after setup | integrated, fixture `fidentity` (DEV-096/097, unchanged) |
| MFA (TOTP sign-in, re-enrolment, recovery code, code race) | I4 lifecycle, R5 (AC-13), R6 (AC-40/23) | integrated and relay |
| Denied source | I5 (srcb 403 before admission), R7 (relay, operator-appended address) | integrated and relay |
| Revocation and sign-out | I4 (revocation on re-enrolment, AC-25 two workers), V3 (sign-out while unavailable) | integrated |
| Lost access (host recovery) | **W9**: `python -m identity.recover admin-synthetic` on a terminal (adapter), "sessions revoked at commit: 1", old session 401, sign-in with the new credentials 200 | integrated, after five restores |
| Fresh sign-in after restore | **W5–W8** | integrated |
| Trusted relay attribution / refusal without it | R3/R4 (relay-trusted, appended address), R1/R8a/R9 (no validated ranges: identity unavailable, 503, session not honoured), I7 (direct peer refused) | relay and integrated |
| No secrets in logs or arguments | I9, R and V canary scans; W canary scan with the adapter's credentials; the adapter passes nothing secret as an argument | all |

## 4. Untested or partly tested paths

- Real infrastructure, a power loss of the host (modelled by SIGKILL at named points) and Docker daemon restarts during the invalidation.
- Contradictory evidence (session rows in a database whose record shows no identity), a database not bound to the update, and missing session tables: implemented, reviewed in code, **not exercised** by a test (they need a tampered database or record).
- Interrupted invalidation *inside* PostgreSQL (backend killed mid-transaction): covered only through the lock-timeout failure (the transaction is atomic; DEV-097 unit tests cover rollback).
- `aegisctl identity recover` wrapper and key ring custody through `aegisctl`: not implemented (host recovery runs with `docker exec -it` in the adapter).
- Browser flows after a restore (the HTTPS client covers the API; the browser cases I6b/R3b are unchanged and do not run after a restore).
- Update-mode gate across the F-098 correction (old previous image, corrected target) on an identity database: analysed (fails safe to RESTORE_REQUIRED, ADR-033 implementation notes), seen once locally, not a suite case.

## 5. Decision list for product wiring (activation; PO and, where reserved, the human owner)

Recommendations are DEV's; nothing here is decided.

1. **Revision 6 vs revision 5.** Rev 6 draft adds 7 paths (`/auth/csrf`, `/setup`, `/setup/token`, `/setup/complete`, `/session/second_factor`, `/session/totp`, `/session/totp/confirm`), `POST`/`DELETE /session` and 12 schemas; rev 5 has only `/meta`, `/session` (read) and the job operations. Compatibility: additive for clients; `GET /session` gains 401 semantics with the challenge header. *Recommend:* lock rev 6 only together with product activation, after parity (section 88 P) on the activation candidate.
2. **Migration and recovery ordering.** Identity's 20 migrations would be the product's first; the session check now runs before `finalizing` in update, resolve and recover. *Recommend:* ship `identity.0001`–`0005` together (never a release with identity but without `identity.0005` and `identity.sessions`), so that no supported release lacks the invalidation command.
3. **Unsupported rollback (X).** A restore to a release without `identity.sessions` is refused and leaves the installation stopped. Options: (a) keep refusing (recommended with item 2: no such product release will exist); (b) an `aegisctl`-side SQL invalidation for known schemas (new trust surface, needs review); (c) allow with explicit operator acknowledgement (weakens DEC-076).
4. **Key custody.** The fixture mounts a throwaway ring from `<home>/identity-test-keyring`. Product: `aegisctl` creates and owns the ring (ADR-034 D9 reset design), backs it up with the database (WP-009). *Recommend:* decide ring location, backup pairing and `aegisctl identity recover`/`keyring reset` wrappers before activation.
5. **Startup refusal.** Fixture refuses start on inconsistent attestation (DEC-074 D-5) and on the raw-key engine without declaration (`identity.E002`). *Recommend:* keep both as product start-up checks.
6. **Source trust.** Attestation derived from the installer's rendering (integrated → `peer`, relay with validated ranges → `relay-trusted`, else unavailable). *Recommend:* product installer renders `AEGIS_CLIENT_ADDRESS` itself from the same validated values (single source).
7. **Browser setup.** Setup and sign-in are API-only in the fixture; the browser wizard is not active. *Recommend:* a separate assignment for the setup UI on rev 6.
8. **F-098.** Accept the gate normalisation (recommended) or require identity constraints without varchar `IN` checks (would need identity migrations to change).
9. **Rollback of activation.** Before activation: drop the fixture releases only. After: image rollback is not schema rollback; recovery restores the pre-update backup and now invalidates its sessions.
10. **Outstanding risks.** Every restore and the store transition sign everyone out (by design); restored identity databases depend on F-098 normalisation; host recovery needs a terminal on the host; the deployment suite now takes 43–47 minutes of its 60-minute job budget (one job timed out, [dev-098.md](../../deploy-accounting/dev-098.md)).

## 6. Reproduce

```
bash deploy/tests/run-deployment-tests.sh <work> <logs> <run-id> <project>   # section 88: I, R, V, W, X, P
bash backend/identity_tests/migrations-pg.sh <pg container>                    # F-098 restore fingerprints (K1_ENV set)
cd backend && uv run pytest tests/test_state_shape.py tests/test_gate.py
```
