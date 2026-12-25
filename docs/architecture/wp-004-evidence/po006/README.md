<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# PO-006 corrections to DEV-095 (COORD-20261225-PO-006, DEC-074)

Submitted for PO review in COORD-20261225-DEV-096; not accepted. **Disposable test profiles only.** No product route, product schema or migration change, dependency, public contract change, production key, new service, K1 reset or release. Revision 5 and the job operations are unchanged. The F-095 session store is a proof awaiting the PO design review ([proposal](session-store-proposal.md)); nothing is adopted.

## 1. What changed

| Item | Change | Where |
|---|---|---|
| F-095 (D-3) proof | Digest-keyed session store: subclass of Django's `db` `SessionStore`, row key `SHA-256(session key)`, same encoding, expiry, rotation and `must_create` semantics; revocation through the registry's transaction; `invalidate_all()` for transition and restore | `backend/identity_sessionproof/`, profile `backend/apidev/identity_digest_settings.py` |
| F-095 tests | Expected-failure baseline (legacy engine: raw key in `django_session`, synthetic data) and seven proof tests: every state (setup, pending MFA, restricted, authenticated) leaves no raw key in tables, logs or events; rotation; sign-out and revocation; concurrent save after logout; expiry and cleanup; transition; real `pg_dump`/`pg_restore` restore control and invalidation | `backend/identity_tests/test_session_storage.py`; `test_sessions.py` engine-agnostic |
| F-095 in section 88 | `fidentity` runs the proof profile (20-migration manifest). `canary_scan` tolerates nothing (the DEV-095 `("db.sql", "session-key")` tolerance is removed) and must detect a synthetic control value written into the scanned set | `deploy/tests/fixtures/identity/`, `deploy/tests/identity-integration.sh` |
| F-096 (D-1, D-2) | Draft: `UnsupportedMediaType` response (415, `unsupported-media-type`, `X-Request-ID`, `Cache-Control: no-store`, example, precedence) on all seven unsafe identity operations including `deleteSession`; `enrol_totp` everywhere. Draft checker rule 4c with two mutations | `contract-rev6/aegis-api-v1.rev6-draft.yaml`, `contract-rev6/check-rev6.py` |
| F-096 (D-4) | AC-33 and T-23 rewritten to the fail-closed, method-specific behaviour | `docs/architecture/WP-004-identity-design.md` |
| F-096 parity | `KNOWN` exemptions removed: any parity error fails, and every unsafe operation must have an observed 415 | `deploy/tests/identity-parity.py` |
| F-096 media matrix | Each unsafe operation with a non-empty non-JSON body (415), an empty body and a JSON body (both pass the media check), at the stage it needs: CSRF before media for pre-auth operations, session then CSRF then media for the TOTP operations | `identity-client.py` scenario `media`, section 88 (I4b) |
| F-096 unavailable matrix | R1 (no account), R8a (live session; restored afterwards and honoured again) and R9 (expired session cookie): `getAuthCsrf` 200, setup state 200/404, credential and factor operations 503 (also `startTotpEnrolment` with a session), `getCurrentSession` 401 with the cookie, sign-out without CSRF 403, CSRF-checked sign-out 204 with the cookie cleared; a fingerprint of admission counters and budgets, accounts, devices, recovery codes, pending contexts and enrolment state is identical before and after; public readiness has no peer data | `identity-client.py` `unavailable`, `identity-integration.sh` `identity_fp` |
| D-5 | Attestation derived by one function from the installer rendering; inconsistent or untrusted combinations and an override that differs from the derived value refuse start-up; not rendered (build, migrate job) means no attestation, so identity fails closed. 25-case offline matrix in CI; section 88 compares the app's rendered trust with the installer's (`app_edge_env`) and shows a wrong attestation refusing start-up (I5) | `aegis_identity_fixture/attestation.py`, `deploy/tests/identity-attestation-test.py` |
| D-6 | The section 88 operator proxy forwards the browser's own `Host` (`$http_host`); Origin is never rewritten. A real Chromium (section 38 isolation) runs through nginx and the relay on the default port (`https://aegis.test`: Origin and Host without a port) and the non-default port `https://aegis.test:9461`; the scripted relay client sends `Origin: https://aegis.test:9461` | `identity-integration.sh` (R3b), `browser-identity.mjs` (`<ip:port>`) |
| Setup tokens | An expired token (registry clock moved past expiry) and a token superseded by a reissue get 409 `setup-unavailable` over HTTPS, and `completeSetup` then has no context | `identity-client.py` `token-check`, section 88 (I3) |

Default-port method (D-6): Chromium's resolver rule `MAP aegis.test 127.0.0.1:9461` sends the default-port origin's connections to the test listener. Nothing on the wire is rewritten: the browser sends `Origin: https://aegis.test` and `Host: aegis.test`, exactly as it would to port 443, and nginx forwards that Host. Binding a real port 443 in CI would need host-level privileges, which this test does not take. The non-default port is shown working end to end (parity, not a limitation).

## 2. Traceability (PO-006 item → evidence)

| PO-006 / DEC-074 | Evidence | Result (local) |
|---|---|---|
| 1. D5 proposal: alternatives, threat model, storage, transaction/failure, upgrade, restore, rollback | [session-store-proposal.md](session-store-proposal.md) §2–§8 | submitted |
| 1. Framework semantics and primitives reused | proposal §3 E, `identity_sessionproof/store.py` | — |
| 1. Pre-auth, pending MFA, restricted, authenticated | `test_no_raw_key_at_rest_in_any_session_state` | pass |
| 1. Rotation | `test_rotation_deletes_the_previous_row_and_the_old_key_fails` | pass |
| 1. Concurrent save/logout | `test_save_after_a_concurrent_logout_does_not_resurrect_the_session` | pass |
| 1. Revocation, sign-out | `test_sign_out_and_revocation_delete_the_row_in_one_transaction` | pass |
| 1. Expiry and cleanup | `test_expired_rows_are_not_loaded_and_cleanup_removes_them` | pass |
| 1. No raw identifier in tables, dumps, logs, events, diagnostics | tests above + `test_restore_does_not_bring_sessions_back` (plain dump) + section 88 `canary_scan` (logs, inspect, `pg_dump`, process environment, home, suite logs): no hit, control detected, 15 session digests present in the integrated dump | pass |
| 1. Separate expected-failure baseline, synthetic data | `test_baseline_legacy_engine_stores_the_bearer_key_in_clear` (legacy profile only; CI step "I1-I3c") | pass (defect shown) |
| 1. Tolerance removed from the corrected profile | `canary_scan` exits 1 on any hit | pass |
| 1. Stale sessions fail after transition and restore | `test_transition_legacy_sessions_fail_and_are_invalidated`, `test_restore_does_not_bring_sessions_back` (control 200, then 401) | pass |
| 1. Product and migration chain untouched | `git diff` of `backend/src`, `backend/identity/migrations`, product manifest: none; `tests/test_identity_isolation.py` | pass |
| 2. Draft 415, `enrol_totp`, AC-33 | draft, `check-rev6.py` rule 4c + mutations, WP-004 design AC-33/T-23 | pass |
| 2. KNOWN exemptions removed | `identity-parity.py`: "Parity errors (none tolerated): None", "Unsafe operations without an observed 415: none" | pass |
| 2. Non-JSON, empty, JSON per unsafe operation at the right stage | section 88 I4b (`media`) | pass |
| 2. Unavailable matrix, existing sessions, valid and failed sign-out, no side effects, no sensitive public diagnostics | section 88 R1, R8a, R9 (`unavailable`, `identity_fp`, `public_identity_keys`); live-session sign-out while unavailable also `identity_tests/test_proxy_peer.py::test_sign_out_from_a_wrong_peer_records_no_client_address` | pass |
| 2. Revision 5 and job operations unchanged | `check-rev6.py` "revision 5 unchanged (additive only)" | pass |
| 3. D-5 attestation inputs; missing, mismatched, untrusted refused | `identity-attestation-test.py` (25/25), section 88 `app_edge_env`, I5 wrong attestation | pass |
| 3. D-6 real same-origin relay browser, default port, non-default port | section 88 R3b: 14/14 checks on `https://aegis.test` and on `https://aegis.test:9461` | pass |
| 3. Expired and superseded setup-token HTTPS cases | section 88 I3 `token-check` | pass |
| 4. Section 88 parity, zero tolerated errors | [logs/88-identity-matrix-local.md](logs/88-identity-matrix-local.md) | pass |

## 3. Local results (working tree before commit; CI and deploy results are in the DEV-096 handoff)

- Identity suite, PostgreSQL 18 (pinned image) in a disposable container, K1 environment: legacy profile 591 passed, 7 skipped (the proof-only tests); proof profile 597 passed, 1 skipped (the baseline). [logs/identity-tests-identity_settings.txt](logs/identity-tests-identity_settings.txt), [logs/identity-tests-identity_digest_settings.txt](logs/identity-tests-identity_digest_settings.txt).
- Section 88 with the PO-004 harness ([../po004/harness/local-section88.sh](../po004/harness/local-section88.sh)), fixtures rebuilt by `deploy/tests/build-fixture-releases.sh`, real Chromium: 164 steps ok, 0 mismatches, 261 PASS and 0 FAIL client checks. [logs/section88-local-steps.log](logs/section88-local-steps.log) is the suite log without the observation lines (no raw observations, session identifiers or dumps are committed).
- Attestation matrix [logs/attestation-matrix.txt](logs/attestation-matrix.txt); draft check [logs/check-rev6.txt](logs/check-rev6.txt).

## 4. Operator and inventory impact, recovery limits

- Operators: none. No product change; the fixture is never installed outside disposable tests. If the proposal is adopted, every operator sees one forced sign-out at the transition and after each restore (proposal §6–§7).
- Third-party inventory: unchanged (no dependency, image or tool added; Chromium, nginx and PostgreSQL images are the ones already pinned).
- Recovery limits: as DEV-095 (I10): going back from `fidentity` to the product needs the pre-update backup. The proof adds one expand-only migration; rollback of the engine is "switch back and invalidate" (proposal §8).
- Known gaps (proposal §9): `keyring_reset` and `revoke` still address `django_session` directly; pre-auth rows would survive a key-ring reset under the proof until they expire.
