# WP-004 I2 corrections: F-050 and F-051 (DEV-046)

| Field | Value |
|---|---|
| Assignment | [COORD-20261221-PO-005](../../../../../project/AGENT_COORDINATION.md#coord-20261221-po-005--wp-004-i2-corrections): Changes Requested on [DEV-045](../README.md), F-050 (High) and F-051 (Medium), and the DEC-029 decisions on DEV-045 (a)–(c) |
| Reviewed revision | DEV-045 tested `39cc8e334444c35e3dffdbba5131a366b7167b2745e1eed819166d9dc39aa465`, submitted `6730393166d8ad80b5327f658c16c0e0a1b9f30d129804924413f7721e025bb5`; PO commit `545a234` merged as `04ad0a7` |
| Tested revision | `392da3b207f7c9d623d903842ae7b3e6bc843d0254b2797d7c50110971f1a019` (diff: `git diff 04ad0a7 392da3b`) |
| Scope | Internal package `backend/identity` and its tests, the revision 6 draft and its check, ADR-034 and design notes. No migration, dependency, product setting, lockfile, route, image, installer or contract-lock change. K1 stays in the separate hash-locked test environment. |
| Status | Ready for PO review. Not accepted. |

## 1. F-050: first allocation of a new admission key (High)

**Defect, reproduced on PostgreSQL.** In the DEV-045 sequence two reservations of the same new key (a repeated new address, or a repeated unknown name) could both find no counter row. When the first then spent the last budget unit and committed the dedicated key, the second found the budget spent and charged the overflow key, so one key had two counters. With budget to spare, both spent a unit for the same key.

**Correction** (`identity/admission.py::reserve`, one short transaction, no verification inside it):

1. Conditional increment of an existing row. A row already at its limit is refused at once; `attempts` never decreases within a window, so that answer cannot become wrong.
2. An existing account's own key needs no budget: a conditional upsert, serialised by PostgreSQL on the unique (kind, key, window) index.
3. Any other key: the kind's budget row for the window is created if missing and locked `FOR UPDATE`. That serialises the first allocation of every key of that kind and window. Under the lock (READ COMMITTED, so each statement sees every commit made before the lock was granted) the key is checked again:
   - if another request allocated it meanwhile, that row is used, and it is not charged again;
   - otherwise one budget unit is spent and the key is created;
   - when the budget is spent, the request takes a slot of the overflow key.

Unchanged: window limits (address 30, account 10, context 5), aligned 15-minute windows, retention in bounded batches, existing-account guarantees, the error answer. The DEV-045 retry-once loop is replaced by step 3. The test hook `admission.before_allocation` is `None` in production; the contention tests set it to hold one reservation at the point where it has found no row.

**Proof** (`identity_tests/test_admission_contention.py`, deterministic: reservation A is held after it found no row; reservation B allocates the key and commits on its own connection, without waiting for A; then A continues):

| Test | Case | Before (DEV-045 sequence + hook only) | After |
|---|---|---|---|
| `test_last_budget_slot_is_not_split_into_the_overflow_key` | address, last budget slot | **FAIL**: 31 starts for one address (limit 30) | PASS: 30, one counter, overflow untouched, budget = limit |
| same | unknown name, last budget slot | **FAIL**: 11 starts (limit 10) | PASS: 10 |
| `test_budget_to_spare_charges_one_unit_per_new_key` | address / unknown name | **FAIL**: 2 budget units for one key | PASS: 1 unit, one counter, 30 / 10 starts |
| `test_spent_budget_still_uses_the_overflow_key_once` | address / unknown name, budget spent | PASS | PASS: both on the overflow key, budget unchanged |
| `test_http_answers_429_with_retry_after_once_the_contended_address_is_spent` | address over HTTP (`createSession`) | **FAIL**: overflow key also charged | PASS: 429 `too-many-attempts`, `Retry-After: 600`, counter = 30, overflow 0 |
| `test_http_answers_429_once_the_contended_unknown_name_is_spent` | unknown name over HTTP | **FAIL** | PASS: 429, `Retry-After: 600`, counter = 10 |
| `test_existing_accounts_keep_their_own_key_when_budget_and_overflow_are_spent` | existing account, account budget spent and overflow at its limit, contended | PASS | PASS: own key, 2 then 10 starts, budget not charged, then 429; unknown names refused on the overflow key |

The before run is [f050-before.txt](logs/f050-before.txt), at the merge revision `04ad0a7` (the DEV-045 `admission.py`) plus only the hook ([f050-before-hook.patch](logs/f050-before-hook.patch)) and the new test file. It reproduces the PO's statement-order model on PostgreSQL: 31 address and 11 unknown-name starts. The after run is [f050-after.txt](logs/f050-after.txt). Multi-worker retest: the contention tests, `test_admission.py` (CC-1, CC-2, CC-3, CC-5, CC-7, CC-8 with 4 processes × 8 threads) and `test_workers.py` (gunicorn, 2 workers) passed in 8 consecutive runs ([f050-repeat.txt](logs/f050-repeat.txt)), and once more in the full suite locally and in CI.

## 2. F-051: malformed key ring marker (Medium)

**Defect, reproduced.** `keyring.load` decoded the `active` marker as ASCII outside the `OSError` handler, so a non-ASCII marker raised `UnicodeDecodeError`. Over HTTP the second-factor step answered 500, and Django's error log carried the decoder message with the first byte value.

**Correction** (`identity/keyring.py::load`): the marker is read as bytes and decoded. A `UnicodeDecodeError` becomes `KeyRingUnavailableError("active key marker is not ASCII")` with the original exception suppressed, so the message and the traceback carry none of the marker's bytes. A marker that is present is always read, even when the ring has one key.

**Proof** (real private files: directory 0700, key and marker files 0600):

| Test | Before | After |
|---|---|---|
| `test_totp_keyring.py::test_active_marker_states[valid]` / `[missing]` (two keys, no marker) / `[unknown]` (ASCII ID not in the ring) | PASS | PASS (ring, or unavailable) |
| `test_active_marker_states[latin-1]`, `[utf-8]`, `[binary]` | **FAIL**: `UnicodeDecodeError` | PASS: `KeyRingUnavailableError`, fixed message, no marker bytes (hex, `repr` or characters), context suppressed |
| `test_non_ascii_marker_on_a_single_key_ring_is_refused` | **FAIL** | PASS |
| `test_sessions.py::test_non_ascii_active_marker_fails_closed_without_consuming_a_code[totp]` / `[recovery]` | **FAIL**: HTTP 500 | PASS: 503 `identity-unavailable` (draft parity), no session record, `GET /api/v1/session` 401, TOTP `last_step` unchanged, no recovery code used, no marker bytes in logs or database; after repairing the marker the same code signs in |

Logs: [f051-before.txt](logs/f051-before.txt) (the DEV-045 `keyring.py` with the new tests), [f051-after.txt](logs/f051-after.txt). No authentication bypass existed before: the exception aborted the request before any session was created.

## 3. DEC-029 alignment (DEV-045 (a)–(c))

- **(a) 429.** Removed the generic 429 `rate-limited` from `getAuthCsrf`, `getSetupState`, `startTotpEnrolment` and `deleteSession`. The admission operations (`verifySetupToken`, `completeSetup`, `createSession`, `verifySessionSecondFactor`, `confirmTotpEnrolment`) keep 429 `too-many-attempts` with `Retry-After`; their descriptions name the admission keys. `check-rev6.py` now requires `TooManyAttempts` on exactly the admission operations and forbids a 429 on the four others. It has three new mutations, all caught: a 429 added to `getAuthCsrf`, the 429 removed from `confirmTotpEnrolment`, and a generic 429 on `createSession`. The revision 5 rule "every operation documents 429" is waived for those four only.
  - **Conflict for the PO: `getCurrentSession`.** DEC-029 also lists `getCurrentSession`, but it is a revision 5 operation whose 429 is part of the locked revision 5 contract, and the same decision says "no revision 6 lock or revision 5 change". The draft must keep every revision 5 element unchanged (the additivity check). DEV therefore kept that 429 and did not change revision 5. I2 serves no 429 there. PO decision needed: keep the revision 5 declaration, or change it in a later contract revision.
  - The test `test_the_429_of_get_setup_state_is_not_served` is replaced by `test_draft_declares_429_only_where_admission_applies`. `test_http_refusal_is_identical_for_unknown_and_existing_accounts` now also checks draft parity of the 429.
- **(b) 400.** The design §6 table now says 400 `validation-error` for the password policy and for `totp-code-invalid` at `completeSetup` and `confirmTotpEnrolment`; 422 is not used by identity operations. The draft descriptions of both operations name the field codes. Tests: `test_password_outside_the_policy_is_400_validation_error` (new: a common password gets 400 with `password-*` field codes at `#/password`, draft parity, nothing created); the wrong setup code and the old-device confirmation code now assert the code `validation-error`, the field code `totp-code-invalid` and draft parity. The generic sign-in failures are unchanged.
- **(c) Migrations.** `identity.0001` and `identity.0002` stay separate; the design (§4 AC-60, §7) and ADR-034 now say 17 planned names. No migration changed in DEV-046, and `migrations-pg.sh` gives the same 35 checks.

## 4. Verification

| Check | Where | Result |
|---|---|---|
| Identity tests (155 = 136 of DEV-045 + 9 contention + 7 marker unit + 2 marker HTTP + 1 password policy; the gap test was replaced by the draft 429 test) | local, PostgreSQL 18.7 Compose pin, Python 3.14.6, K1 environment: [identity-tests-local.txt](logs/identity-tests-local.txt) | 155 passed |
| Same | CI: [ci-backend-postgres.txt](logs/ci-backend-postgres.txt) | 155 passed |
| `migrations-pg.sh` (17 planned, fresh, baseline → I1 → I2, `0002` reversed and re-applied with data, 22 check constraints, admission as `aegis_app`, restore) | local [migrations-pg-local.txt](logs/migrations-pg-local.txt); CI (same extract) | 35 PASS both |
| ruff, format, mypy (product and K1 environments, 100 files), backend pytest without database, schema parity (revision 5), `uv lock --check`, fresh `k1-env.sh`, revision 6 draft check | local [baseline-local.txt](logs/baseline-local.txt) | clean; 611 passed + 1 skipped (no database); 5 passed; draft check PASS (15 checks and mutations) |
| Product isolation (`tests/test_identity_isolation.py`, K1 not in the product lock) | in the backend pytest run | passed |
| F-050 / F-051 before and after | section 1 and 2 logs | before: 6 and 6 failures; after: all passed |

CI at the tested revision `392da3b`:

- `ci` push run [50775364903](https://github.com/Patgart/AEGIS/actions/runs/50775364903): success, all eight jobs. The `backend PostgreSQL contention (F-027)` job (156688031884) built the K1 environment, ran the identity tests (155 passed, `AEGIS_TEST_PG_REQUIRED=1`), mypy with K1, the revision 6 draft check (PASS) and `migrations-pg.sh` (35 PASS). `backend checks` (156688031615), secret scan, frontend checks, and the K1 probe and K1 runtime image probe on amd64 and arm64 also passed.
- `deploy` push run [50775364962](https://github.com/Patgart/AEGIS/actions/runs/50775364962): 807 ok per platform (amd64 job 156688264491, arm64 job 156688263786). The only mismatches are the F-018 official-image gates in `90-sbom-and-scan` (`image-db.grype`, `image-proxy.grype`), so both jobs conclude failure, as on every head since F-018. The PR deploy runs 50775378358 and 50775378360 show the same pattern.
- `postgres-major-comparison` push run [50775364947](https://github.com/Patgart/AEGIS/actions/runs/50775364947): success on both platforms.

**Not run / not applicable.** HTTP behind Caddy, both proxy modes, IPv6 overlay, deployment-suite sections 39/67/71, host recovery, key ring lifecycle (I3); C-15i, `aegisctl`, browser and accessibility checks (O1); independent specialist review (not available to DEV).

## 5. Residual risks and notes

- The budget-row lock serialises first allocations of one kind and window (all new addresses, or all unknown names). It is held for a few statements only, and requests whose key already exists never take it. A flood of new keys therefore queues on that lock; the budget (default 10,000) and the overflow key bound the storage as before. This was not measured under load in I2.
- A key that an unknown-name request creates and a concurrent request of a just-created account of the same name both use the conditional upsert, so they share one row. In that rare case the unit spent for the unknown name is not returned.
- RSK-023 stays High until the PO rechecks F-050 and F-051.
