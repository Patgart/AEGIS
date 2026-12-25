<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# PO-008: isolated session store adoption, transition and restore, F-097 (COORD-20261225-PO-008, DEC-075)

Submitted for PO review in COORD-20261225-DEV-097; not accepted, not activated. **Isolated identity and disposable fixtures only.** No product route, product migration, product wiring, installer change, public contract lock, new dependency, K1 policy change, WP-005 work or release. Revision 5 and the job operations are unchanged. Scope as recorded in ADR-034 D5 "Session storage adopted for isolated identity".

## 1. What changed

| Item | Change | Where |
|---|---|---|
| Store (P-1 E) | `identity.sessionstore.SessionStore`: Django's `db` engine with the row keyed by `SHA-256(session key)` (`signin.key_digest`, the registry's representation). Django keeps key generation, signing, expiry, rotation, `must_create` and concurrent-deletion semantics. Only Django's own key shape (32 × `[a-z0-9]`) is looked up; any other cookie is no session (no query, no row, no error) | `backend/identity/sessionstore.py`, model `DigestSession` in `backend/identity/models.py` |
| Migration (P-4) | `identity.0005_digest_session_store`: `CREATE TABLE identity_digestsession` with check constraint `identity_digestsession_key_digest` (64 hex) and two indexes. Additive, expand-safe; reversal drops the table (signs everyone out, never converts). Fixture manifest 20 names (`identity_sessionproof.0001_initial` replaced) | `backend/identity/migrations/0005_digest_session_store.py`, `deploy/tests/fixtures/identity/aegis_identity_fixture/manifest.json` |
| Explicit revocation | `signin.revoke` deletes registry rows, then store rows by digest (`identity.sessions.delete_by_digests`) in the same transaction. The PO-006 `post_delete` signal and the legacy SQL in `signin` are removed | `backend/identity/signin.py`, `backend/identity/sessions.py` |
| Engine-aware reset | `keyring_reset` deletes every row of both stores (`identity.sessions.delete_all`) inside its commit transaction: pre-authentication rows go too; an interruption rolls it back | `backend/identity/keyring_reset.py` |
| Transition and restore invalidation | `python -m identity.sessions invalidate`: one transaction, `lock_timeout` 5 s, `LOCK TABLE identity_sessionrecord, identity_pendingsecondfactor, identity_digestsession, django_session IN ACCESS EXCLUSIVE MODE`, counts only on stdout; exit 1 with the error class and "nothing was changed, retry"; idempotent | `backend/identity/sessions.py` |
| Legacy control kept separately (P-2) | `apidev.identity_legacy_settings` (raw-key engine, `IDENTITY_LEGACY_SESSION_CONTROL = True`) runs the F-095 expected-failure baseline in its own CI step. The raw-key engine without the declaration fails `identity.E002` and every delete path refuses, so nothing silently selects the raw store | `backend/apidev/identity_legacy_settings.py`, `backend/identity/checks.py`, `.github/workflows/ci.yml` |
| PO-006 proof removed | `backend/identity_sessionproof/` and `apidev.identity_digest_settings` deleted; fixture Dockerfile, build script and mypy configuration follow | `deploy/tests/fixtures/identity/`, `deploy/tests/build-fixture-releases.sh`, `backend/pyproject.toml` |
| Tests | `test_session_storage.py` ported to the adopted store and extended (malformed cookies, orphans, reset, reset failure, invalidation lock failure and retry, rollback, fresh sign-in after restore); key ring reset and recovery snapshots count both stores | `backend/identity_tests/` |
| Migration evidence | `migrations-pg.sh`: plan 20, 0005 owner, privileges and constraint as `aegis_app`, 0005 reversed with live rows and re-applied, refused downgrades reverse 0005 first | `backend/identity_tests/migrations-pg.sh` |
| Section 88 V | Third disposable integrated installation `home-identv` (port 8462, edge 10.174.122.0/24, fresh account budget): V2 transition, V3 live sign-out while unavailable, V4 restore with the isolated recovery harness | `deploy/tests/identity-integration.sh`, `identity-client.py` scenario `sign-in`, fixture `legacy_settings.py` |
| F-097 | P-8 parts 1 and 2: explicit bounded synchronisation point instead of the 10 ms sleep; 5 ordered runs each; competitors-first negative control each | `docs/architecture/wp-004-evidence/probes/admission-window.py` |

## 2. Operator sequence and rollback (isolated harness; aegisctl wiring is a separate review)

1. Stop serving: `docker compose stop app`; confirm the app is not running (the harness refuses to continue otherwise).
2. Transition: select the digest store (release or settings). Restore: `pg_restore --clean --if-exists --single-transaction` of the restore point.
3. Invalidate with the release that will serve: `docker compose run --rm --no-deps app python -m identity.sessions invalidate`.
4. Exit 0: start (`aegisctl start`). Any other exit: leave the app stopped, end the competing work, repeat step 3 (safe to repeat).
5. Everyone signs in again (no conversion, no carried-over session).

Rollback: to the raw store only as the declared legacy control and after the same invalidation (the raw engine never reads digest rows; `test_rollback_never_selects_the_raw_store_silently`). Migration rollback: reverse `identity.0005` with the app stopped (drops the table, signs everyone out); the registry rows left behind do not resolve and the next invalidation removes them. Image rollback is unchanged (ADR-034 "Rollback considerations": pre-update backup and previous images).

## 3. F-097: what the push failure was

The DEV-096 push run reported completion `False` with 30 of 30 address reservations. The old probe started the competitors 10 ms after the legitimate request, so nothing guaranteed that the legitimate code step reserved its address slot first. When the competitors won the race, they filled the 30 slots and the legitimate step was refused correctly: the bound held (30), only the test's assumed order did not. Evidence: the negative control now forces exactly that order (competitors first, released only after the legitimate step) and reproduces the CI result (completed `False`, 30 reservations, 30 starts). With the explicit synchronisation point (an event set right after the legitimate reservation commits; competitors wait on it with a 20 s bound and record their first attempt), every ordered run completes. No limit, assertion or retry changed; no sleep was added.

## 4. Traceability (PO-008 item → evidence)

| PO-008 / DEC-075 | Evidence | Result (local) |
|---|---|---|
| 1. ADR-034 updated for DEC-075 (scope, migration, operator sequence, rollback) | ADR-034 D5 "Session storage adopted", D6 F-097, "Migrations" PO-008 | done |
| 1. Store in identity, additive migration, manifest parity, no product reachability | `0005`, `migrations-pg.sh` (70 PASS), section 88 I2 `applied_20` and `migration_status`, `tests/test_identity_isolation.py` (product image and settings never import identity) | pass |
| 1. Legacy control retained separately | `test_baseline_legacy_engine_stores_the_bearer_key_in_clear` (legacy profile only), CI step "legacy raw-key engine control" | pass (defect shown) |
| 1. Explicit transactional revocation, no signal, no legacy SQL | `test_sign_out_and_revocation_delete_the_row_in_one_transaction`, `test_no_orphaned_rows_across_…` | pass |
| 1. Engine-aware reset, pre-auth rows | `test_keyring_reset_removes_every_session_row_including_pre_authentication`; key ring reset suite with `stored_session_rows()` | pass |
| 1. No orphaned rows across setup, pending MFA, restricted, authenticated | `test_no_orphaned_rows_across_setup_pending_restricted_and_authenticated` | pass |
| 1. Malformed cookies | `test_malformed_cookies_are_no_session_and_create_nothing` (empty, short, long, 1000 chars, uppercase, path, percent, non-ASCII, `None`) | pass |
| 1. Expiry, rotation, concurrent save/logout | `test_expired_rows_…`, `test_rotation_…`, `test_save_after_a_concurrent_logout_…` | pass |
| 1. Reset and rollback failures | `test_keyring_reset_failure_rolls_the_session_deletion_back`, `test_invalidation_fails_closed_under_a_held_lock_and_the_retry_completes`, `test_rollback_never_selects_the_raw_store_silently` | pass |
| 1. No raw identifiers in persistence or diagnostics | `test_no_raw_key_at_rest_in_any_session_state` (tables, dump text, logs, events), invalidation output test, section 88 `canary_scan` on all three installations (no hit, control detected) | pass |
| 2. Transition with real PostgreSQL: valid old cookie before, refused after, fresh sign-in | section 88 V2 (legacy control: raw row present, cookie 200 ×4; harness; cookie 401 ×4; all rows 0; fresh sign-in) and `test_transition_legacy_sessions_fail_and_are_invalidated` | pass |
| 2. Restore with real PostgreSQL: control, denied reuse, fresh sign-in | section 88 V4 (restored signed-out cookie 200 without invalidation; after the harness 401 ×4, fresh sign-in) and `test_restore_does_not_bring_sessions_back` | pass |
| 2. Recovery harness prevents serving during invalidation, failure and retry | V4: competing lock observed, harness exit 1 ("OperationalError; nothing was changed, retry"), app not running, Caddy 502, rows unchanged; retry exit 0, started | pass |
| 2. Live valid and refused sign-out while unavailable over HTTPS, unrelated state unchanged | V3: live session 200; no proxy peer (unavailable); sign-out without CSRF 403, CSRF-checked 204 with cookie cleared; `identity_fp` and other-session fingerprint unchanged; that row gone; after restart the signed-out cookie 401, the other session 200 | pass |
| 3. F-097 bounded synchronisation, order, completion, counters, both cases, negative control | [logs/admission-window-local.txt](logs/admission-window-local.txt): 5 ordered runs per case all released, ordered and completed; account starts 10 each; address reservations 30 each; both negative controls refused | pass |
| 4. Draft checker, attestation, parity | [logs/check-rev6.txt](logs/check-rev6.txt), [logs/attestation-matrix.txt](logs/attestation-matrix.txt) (25/25), [logs/88-identity-matrix-local.md](logs/88-identity-matrix-local.md) (449 responses, 0 parity errors) | pass |

## 5. Local results (working tree before commit; CI and deploy results are in the DEV-097 handoff)

- Identity suite on PostgreSQL 18 (pinned image, disposable container), K1 environment: adopted profile `apidev.identity_settings` 603 passed, 1 skipped (the legacy baseline); legacy control `apidev.identity_legacy_settings` 591 passed, 13 skipped (the adopted-store tests). [logs/identity-tests-identity_settings.txt](logs/identity-tests-identity_settings.txt), [logs/identity-tests-identity_legacy_settings.txt](logs/identity-tests-identity_legacy_settings.txt).
- `migrations-pg.sh` on a disposable PostgreSQL 18: 70 PASS, 0 FAIL. [logs/migrations-pg.txt](logs/migrations-pg.txt).
- Section 88 with the PO-004 harness, fixtures rebuilt, real Chromium: 225 steps ok, 0 mismatches, 318 PASS and 0 FAIL client checks. [logs/section88-local-steps.log](logs/section88-local-steps.log) is the suite log without the client's JSON lines (no raw observations, session identifiers or dumps are committed; the V4 restore point is a private scratch file removed after the run).
- Backend product tests 627 passed, 2 skipped (PostgreSQL contention tests need the CI service); ruff and mypy (143 files) clean.

## 6. Operator, inventory and recovery impact

- Operators: none now. Nothing reaches the product or the installer. If identity is activated later with this store, every operator signs in again once at the transition and after every restore, and the restore procedure gains the invalidation step (an aegisctl requirement per DEC-075 P-3, to be designed and reviewed separately).
- Third-party inventory: unchanged (no dependency, image or tool added).
- Recovery limits: as DEV-095 I10. `identity.0005` is expand-only; reversing it signs everyone out.
