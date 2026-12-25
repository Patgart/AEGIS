# WP-004 internal increment I2: sessions, MFA and admission

> DEV-045 record, as reviewed by the PO (Changes Requested, COORD-20261221-PO-005). The corrections for F-050 and F-051 and the DEC-029 decisions on section 3 items 4 and 5 are in [corrections/README.md](corrections/README.md); where the two differ, the corrections apply.

| Field | Value |
|---|---|
| Assignment | [COORD-20261221-PO-004](../../../../project/AGENT_COORDINATION.md#coord-20261221-po-004--wp-004-internal-sessions-and-mfa) (I2 only; I1 Accepted at `c2ea8625300d…`) |
| Design | [ADR-034 r3](../../../adr/ADR-034-local-identity-enrolment-and-sessions.md) D4, D5, D6 (and the D9 in-flight rule), each with an "I2 implementation" note; [design r3](../../WP-004-identity-design.md) sections 4–6 |
| Tested revision | `39cc8e334444c35e3dffdbba5131a366b7167b2745e1eed819166d9dc39aa465` (DEV-045). The first pushed revision `21a39b89…` differs only in `test_workers.py`: in CI (trust authentication, empty password) its unquoted DSN let libpq read the database name as the password, so the workers used the wrong database (1 of 136 failed in CI run 50767203414); the DSN is now built with `make_conninfo`. |
| Data | Synthetic only: generated passwords, keys, TOTP secrets and codes; disposable PostgreSQL databases and roles |

## 1. What I2 contains

| Part | Location | Notes |
|---|---|---|
| Migration | [identity/migrations/0002_sessions_mfa_admission.py](../../../../backend/identity/migrations/0002_sessions_mfa_admission.py) | `TotpDevice` (sealed secret, key ID, last step; one active and one pending per account), `RecoveryCode` (keyed digest, used once), `PendingSecondFactor` (5 min, ≤ 5 attempts, credential version), `SessionRecord` (registry), `AdmissionCounter`, `AdmissionBudget`; I2 event actions. Identity-only, expand-safe. |
| K1 key ring | [identity/keyring.py](../../../../backend/identity/keyring.py) | AES-256-GCM sealing bound to purpose, owner and key ID; HKDF subkey for recovery-code digests; strict ring validation; every failure is `KeyRingUnavailableError` → 503 `identity-unavailable`. |
| TOTP and codes | [identity/totp.py](../../../../backend/identity/totp.py) | Standard library; RFC 4226/6238, ±1 step, replay rule; 10 recovery codes of 80 bits. |
| Admission | [identity/admission.py](../../../../backend/identity/admission.py) | D6 r3 hard window: context (5), address (30), account (10); exact key budget with overflow key; retention; key digests under a `SECRET_KEY` subkey. |
| Sign-in and sessions | [identity/signin.py](../../../../backend/identity/signin.py) | Password step, second-factor step (TOTP or recovery code) with the `FOR SHARE` credential check in the session transaction, registry with idle and absolute expiry, revocation, TOTP re-enrolment, sign-out, failure streak. |
| Internal views | [identity/views.py](../../../../backend/identity/views.py), registered only in [apidev/identity_urls.py](../../../../backend/apidev/identity_urls.py) | `getAuthCsrf`, `getSetupState`, `verifySetupToken`, `completeSetup`, `createSession`, `verifySessionSecondFactor`, `startTotpEnrolment`, `confirmTotpEnrolment`, `getCurrentSession`, `deleteSession`. Identity problem codes in [identity/problems.py](../../../../backend/identity/problems.py) (the product catalogue is unchanged). |
| Development settings | [apidev/identity_settings.py](../../../../backend/apidev/identity_settings.py) | `SessionMiddleware`, `__Host-aegis_session` (Secure, HttpOnly, Lax, Path=/, no Domain, 12 h), `AEGIS_IDENTITY_KEYRING_DIR`, `AEGIS_IDENTITY_KEY_BUDGET`. |
| Separate K1 test environment | [identity_tests/k1-env.sh](../../../../backend/identity_tests/k1-env.sh), [k1-requirements.txt](../../../../backend/identity_tests/k1-requirements.txt) | Locked project dependencies plus `cryptography` 51.0.1, `cffi` 2.1.1, `pycparser` 3.12 from hash-pinned binary wheels (the K1 probe's file, byte-identical apart from the header). |

Unchanged: `aegis.settings`, `aegis.urls`, `apidev.urls` (revision 5 parity set), `backend/uv.lock` (no `cryptography`), contract revision 5 and its digest, `release_manifest.json`, the installer, the image, the deployment suite and the revision 6 draft.

**Boundaries recorded for I3/O1.** Client address: `REMOTE_ADDR`, set explicitly by the tests (trusted synthetic input); `X-Aegis-Client-Ip`, relay attestation (D7) and the admin source policy (D8) are I3. Key ring creation, rotation, rewrap, backup, reset and host recovery are I3. `aegisctl`, product registration, the revision 6 lock, K1 adoption in the product lock and C-15i are O1.

## 2. Acceptance evidence (revision-linked)

Local: DEV container, PostgreSQL 18.7 at the Compose pin, Python 3.14.6, K1 environment from `k1-env.sh`, revision `39cc8e3…`: [identity-tests-local.txt](logs/identity-tests-local.txt) (136 passed), [migrations-pg-local.txt](logs/migrations-pg-local.txt) (35 PASS), [baseline-local.txt](logs/baseline-local.txt). CI: section 4.

| PO-004 verification | AC / CC (design §4, §5) | Evidence (`backend/identity_tests/`) | Local | CI |
|---|---|---|---|---|
| Two-stage session lifecycle and rotation | AC-21, AC-23 | `test_sessions.py::test_two_stage_sign_in_rotates_session_and_csrf` (password step → `second_factor`, 401 on `getCurrentSession` in between, key and CSRF rotated at both steps, the pre-sign-in key gets 401 afterwards); `test_setup_creates_device_codes_and_a_signed_in_session` | PASS | PASS |
| Cookie attributes | AC-20 | same test: `__Host-aegis_session` Secure, HttpOnly, SameSite=Lax, Path=/, no Domain | PASS | PASS |
| CSRF (including login CSRF), JSON-only closed bodies | AC-24 | `test_pre_authentication_steps_need_the_csrf_conditions` (no header, cross-origin, token without cookie, `Sec-Fetch-Site: cross-site`; all 403 `csrf-failed` before admission); `test_bodies_are_closed_and_json_only` (415, unknown field, exactly one factor); `test_totp_enrolment_needs_a_session_before_csrf` (401 before 403); sign-out without CSRF 403 | PASS | PASS |
| Expiry | AC-22 | `test_idle_expiry_deletes_the_session` (30 min, registry and Django rows deleted, event), `test_absolute_expiry_after_twelve_hours_of_activity`, `test_last_seen_is_written_at_most_once_a_minute`, `test_password_verified_context_expires_and_allows_five_codes` | PASS | PASS |
| Logout and revocation | AC-25 (internal) | `test_sign_out_revokes_registry_and_session_row` (a copied cookie gets 401, 204 also without a session); `test_workers.py` (revoked on both gunicorn workers); re-enrolment revokes other sessions | PASS | PASS |
| Missing-key refusal | AC-15, AC-47 (I2 part) | `test_missing_key_ring_fails_closed` (503, no session, no password-only fallback), `test_setup_needs_the_key_ring`; `test_totp_keyring.py::test_invalid_rings_are_refused` (missing, unconfigured, empty, directory or file readable by others, short key, wrong key ID), `test_several_keys_need_an_active_marker` | PASS | PASS |
| Sealing | AC-15 | `test_sealing_binds_purpose_owner_and_key` (other account, other purpose, tampering, other ring, same key ID with another key); `test_i2_secrets_appear_nowhere` (no secret in clear in any table) | PASS | PASS |
| Standard TOTP vectors and replay rule | AC-14, CC-6 | `test_rfc4226_hotp_vectors` (10), `test_rfc6238_totp_vectors` (SHA-1/256/512 × 6), `test_window_is_one_step_either_side`, `test_replay_and_older_steps_are_refused`, `test_malformed_codes_never_match`; `test_totp_replay_and_concurrent_same_code` (replay over HTTP refused; two concurrent contexts with the same code: exactly one accepted) | PASS | PASS |
| One-time recovery codes | AC-40, AC-41 | `test_recovery_code_restricts_then_reenrolment_replaces_everything` (restricted session, reuse refused, re-enrolment replaces device and codes, old device and old codes refused, other sessions revoked); `test_recovery_codes_are_ten_unique_80_bit_codes`; `test_recovery_digest_is_keyed_and_bound_to_the_account` | PASS | PASS |
| Shared hard admission bound across concurrent workers | AC-10, AC-11, AC-13, AC-16, AC-17; CC-1, CC-2, CC-3, CC-5, CC-7, CC-8 | `test_admission.py` with 4 processes × 8 threads (own connections each): CC-1 exactly 10 account starts with a legitimate sign-in in flight; CC-2 exactly 30 address starts over 20 names; CC-3 32 codes → 5 checked, 6 account slots; CC-5 completion resets only the streak; CC-7 exactly budget + 1 keys per kind (budget 20), existing account keeps its key; CC-8 window boundary, `Retry-After`, retention. `test_workers.py`: gunicorn with 2 workers (both serve requests, checked in the access log), 40 concurrent wrong passwords → exactly 10 × 401 and 30 × 429 | PASS | PASS |
| Identical answers | AC-12 | `test_every_verification_failure_has_the_same_answer` (unknown account, wrong password, wrong code, wrong recovery code, no context: same 401 body and challenge); `test_http_refusal_is_identical_for_unknown_and_existing_accounts` (same 429 and `Retry-After`) | PASS | PASS |
| Credential and expiry checks preserved (D9 in-flight rule) | AC-43 (I2 part), CC-11 | `test_changed_credentials_refuse_in_flight_sign_in_and_live_sessions` (a changed `credential_version` refuses the second factor in the session transaction, rolls back the consumed step, and invalidates live sessions) | PASS | PASS |
| Server-side setup context, not exposed | D1, F-049 | `test_setup_token_response_matches_the_draft_and_keeps_internals_server_side` (response has only `context_expires_at` and `totp`; the session holds version, expiry, nonce and the sealed secret, never the token or the secret in clear); `test_setup_refusals_are_one_generic_409`; `test_wrong_setup_code_is_refused_and_changes_nothing` | PASS | PASS |
| Secrets out of events and diagnostics | AC-50 (I2 paths), AC-51 (I2 actions) | `test_i2_secrets_appear_nowhere` (password, TOTP secret and recovery codes absent from logs, every table, decoded sessions and events) | PASS | PASS |
| I1 outcomes retested | AC-02–AC-07 | all I1 tests unchanged in `test_enrolment.py`, `test_outcomes.py`, `test_secrets_and_view.py` (one gap test renamed, see section 3) | PASS | PASS |
| Migrations, principals, I1 → I2 upgrade, restore | AC-60, AC-61 (I2 part) | `migrations-pg.sh`: 17 planned migrations, fresh, baseline → I1 → I2, `0002` reversed and re-applied with data kept, 22 check constraints, ownership and DML-only privileges, admission statements as `aegis_app`, dump and restore | PASS | PASS |
| Product isolation | — | `tests/test_identity_isolation.py`: no identity, auth or session app or middleware, no key ring setting, 8 identity paths 404 under `aegis.urls`, no migrations shipped, Dockerfile copies neither package, K1 absent from `uv.lock` and pinned identically to the probe | PASS | PASS |
| Revision 5 parity and baseline | — | `schema_tests` 5 passed; backend 611 passed + 1 skipped (no database); ruff, format, mypy in both environments; `uv lock --check` | PASS | PASS |
| Revision 6 draft parity for the served subset | design §6 | `parity_errors` on every success and error response used in `test_sessions.py` (status declared for the operation, media type, `no-store`, `X-Request-ID`, body against the declared schema); `check-rev6.py` PASS (draft unchanged) | PASS | PASS |

## 3. Findings, gaps and decisions for the PO

1. **Admission race (fixed).** Under READ COMMITTED, r3's statement sequence (also in probe P-8) can read a key row that a concurrent request inserted after the conditional `UPDATE`'s snapshot as "at the limit" and refuse a request below the limit. It never over-admits. Found by `test_cc2` (29 of 30 admitted in 2 of 9 local runs before the fix); the service repeats the conditional `UPDATE` once (ADR-034 D6 I2 note). Eight consecutive runs of CC-1, CC-2 and CC-7 passed afterwards.
2. **Shared `SECRET_KEY`.** Admission key digests use a `SECRET_KEY` subkey; workers with different keys would split the bound. Production reads one secret file; the 2-worker test passes one key to both workers. Recorded for O1 (`aegisctl` must never generate per-worker keys).
3. **Admission refusals are not events.** Their number is not bounded, so per-request events would let a client grow the event table. `sign-in-failed` (bounded by admission) and `sign-in-failure-streak` are recorded.
4. **Draft parity gaps (served subset).**
   - The draft declares 429 `rate-limited` on `getSetupState`, `getAuthCsrf`, `getCurrentSession`, `startTotpEnrolment` and `deleteSession`. These verify nothing, so D6 does not apply; I2 serves no 429 there. Decision for the revision 6 lock: remove those 429s or name the limiter (the operator proxy in relay mode, an app limiter in integrated mode).
   - A wrong `totp_code` at `completeSetup` and `confirmTotpEnrolment` answers 400 `validation-error` with pointer `#/totp_code` and field code `totp-code-invalid`. The draft allows 400 there but names no field code; design §6 still says 422 for the password policy, while the YAML draft (and I2) use 400. Proposed: keep 400 and align the design table at the lock.
   - `verifySessionSecondFactor` after a recovery code answers `{"next": "enrol_totp"}` without a `session` member (allowed by `SignInStep`).
5. **Migration shape.** I2 adds `identity.0002` instead of changing the accepted `identity.0001` (unchanged file hash). The planned first identity release therefore lists 17 migrations (design §7 said 16). Decision for O1: keep two identity migrations, or fold them into one initial migration before the first release.
6. **Not run in I2.** HTTP views behind Caddy, both proxy modes, IPv6 overlay, deployment-suite sections 39/67/71, host recovery, key ring lifecycle, C-15i, browser and accessibility checks (AC-52): I3/O1 scope.

## 4. CI

All at the tested revision `39cc8e3`:

- `ci` push run [50767918052](https://github.com/Patgart/AEGIS/actions/runs/50767918052): success. Job `backend PostgreSQL contention (F-027)` (156663271918) built the K1 environment, ran the identity tests (136 passed, `AEGIS_TEST_PG_REQUIRED=1`), mypy with K1 and `migrations-pg.sh` (all PASS); extract in [`logs/ci-backend-postgres.txt`](logs/ci-backend-postgres.txt). `backend checks` (156663272230): 611 passed + 1 skipped, mypy 99 files, schema parity 5 passed, runtime smoke. `secret scan`, `frontend checks`, K1 probe and K1 runtime image probe (amd64 and arm64): success.
- `deploy` push run [50767918037](https://github.com/Patgart/AEGIS/actions/runs/50767918037): 807 ok per platform (amd64 job 156663317463, arm64 job 156663316968). The only expectation mismatches are the F-018 official-image gates in `90-sbom-and-scan` (`image-db.grype`, `image-proxy.grype`), so the job conclusion is failure as on every head since F-018 was opened. I2 changes nothing in the image, so no new SEC-009 digest record is needed beyond the usual per-revision renewal.
- `postgres-major-comparison` push run [50767918128](https://github.com/Patgart/AEGIS/actions/runs/50767918128): success on both platforms.
- The first push `21a39b8` failed only in `test_workers.py` (DSN quoting, fixed in `39cc8e3`).

## 5. Reproduce

From `backend/` with uv 0.13.15 and a disposable PostgreSQL (for example the Compose pin published on 127.0.0.1:55433):

```sh
bash identity_tests/k1-env.sh /tmp/identity-k1      # separate hash-locked K1 environment
export UV_PROJECT_ENVIRONMENT=/tmp/identity-k1
AEGIS_TEST_PG_REQUIRED=1 \
AEGIS_TEST_PG_DSN="host=127.0.0.1 port=55433 user=postgres password=<throwaway> dbname=postgres" \
  uv run --no-sync pytest -v -rA -p no:cacheprovider identity_tests --ds=apidev.identity_settings
PG_PORT=55433 bash identity_tests/migrations-pg.sh <postgres container>
UV_PROJECT_ENVIRONMENT= uv run pytest -v    # product settings, includes tests/test_identity_isolation.py
```
