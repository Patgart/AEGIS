# ADR-034 D5 proposal: server-side session storage without bearer identifiers at rest (F-095)

| Field | Value |
|---|---|
| Status | **Proposal for PO design review.** Not adopted. Disposable proof only (COORD-20261225-PO-006 item 1, DEC-074 D-3). |
| Author / date | DEV, 2026-12-25 (COORD-20261225-DEV-096) |
| Finding | F-095 High: Django's database session engine stores each live bearer session key in clear in `django_session.session_key`, so tables and dumps carry usable session identifiers. |
| Requirements | ADM-001, ADM-002, ADM-020, SEC-002, SEC-003, SEC-007; risk RSK-023; ADR-014, ADR-034 D5/D9 |
| Proof | `backend/identity_sessionproof` (app label `identity_sessionproof`, one migration), profile `apidev.identity_digest_settings`, tests `backend/identity_tests/test_session_storage.py`; section 88 fixture `fidentity` runs it. Outside `src/aegis`, never in a product image (`backend/tests/test_identity_isolation.py`). |
| Unchanged | Product code, product settings, product migration chain and release manifest; the `identity` package and its four migrations; revision 5; job operations. No new dependency, service or key. |

## 1. Problem

ADR-034 D5 uses Django database sessions. The session key (32 lowercase letters and digits, about 165 bits) is the bearer credential carried in `__Host-aegis_session`. Django's `db` engine uses it as the primary key of `django_session`. Anyone who reads that table, a `pg_dump`, a backup or a diagnostic that prints rows can replay the cookie until the session expires. The identity registry (`identity_sessionrecord`) already stores only `SHA-256(key)`; the engine's own table did not. DEC-074 D-3 rejects raw bearer identifiers at rest and says backup encryption cannot replace safe storage.

The DEV-095 suite reported the hit and tolerated it (`("db.sql", "session-key")` in `canary_scan`). This proposal removes the tolerance (section 88 now fails on any hit) and shows the corrected storage.

## 2. Threat model

| Actor / path | Before (db engine) | Proposed (digest store) |
|---|---|---|
| Reader of the live database (SQL access, `aegis_app` compromise, support query) | Reads `session_key`, replays the cookie | Reads `SHA-256(key)` only; a digest is not accepted as a cookie, and inverting it means searching 2^165 keys |
| Reader of a dump or backup (WP-009 artefacts, copies kept by operators) | Same as above, for as long as the session lives | Same as above; in addition every restore invalidates all sessions (§7) |
| Logs, events, diagnostics | Not observed in either profile (tests and section 88 canary scan) | Same; asserted in every session state |
| Attacker who already holds the cookie | Unchanged: the cookie remains a bearer credential in transit (TLS, `__Host-`, HttpOnly, SameSite=Lax) | Unchanged |
| Writer of the database | Can forge sessions in both designs | Same: write access to the database is out of scope (ADR-005 principals) |

Why unkeyed SHA-256 is enough here: the input is a uniformly random 165-bit server-generated key, not a password. There is nothing to brute-force or look up in a dictionary, so a key, salt or slow hash adds no protection. A keyed HMAC would couple session validity to a key's lifecycle (§3 D). This matches OWASP's session guidance (store session identifiers as hashes, generate them with a CSPRNG, invalidate server-side) and the registry's existing `session_key_sha256`.

## 3. Alternatives

| | Option | Assessment |
|---|---|---|
| A | Keep Django's `db` engine (status quo) | Rejected by DEC-074 D-3. |
| B | Signed-cookie sessions (`signed_cookies`) | No server-side state, so no revocation, no logout that holds against a copied cookie, and session contents travel to the client. Contradicts D5/D9. Rejected. |
| C | Cache or `cached_db` engine (Redis, memcached) | New mandatory service (DEC-074 forbids); `cached_db` still writes the raw key to `django_session`. Rejected. |
| D | Digest table keyed by HMAC under a key-ring key (K1) | Couples sessions to K1: a key-ring reset or loss would make the store unreadable, and it adds key management for no gain over §2. Not needed; kept as an option only if the PO wants a keyed digest. |
| E | **Digest-keyed database table, unkeyed SHA-256 (recommended)** | Subclass of Django's own `db` `SessionStore`; same encoding, signing (`SECRET_KEY`), expiry, `cycle_key`, `flush`, `clear_expired` and `must_create` semantics. Only the row key changes. No custom cryptography, no new service, no dependency. |

## 4. Storage shape and size (option E)

Table `identity_sessionproof_digestsession` (proof name; the adopted name would follow O1 naming):

| Column | Type | Note |
|---|---|---|
| `key_sha256` | `varchar(64)` primary key, check `^[0-9a-f]{64}$` | `hashlib.sha256(key.encode("ascii")).hexdigest()`; the same function as `identity.signin.key_digest` |
| `session_data` | `text` | Django's signed session encoding, unchanged |
| `expire_date` | `timestamptz`, indexed | unchanged |

Size: the key column grows from up to 40 to 64 bytes per row, and the primary-key index entry by the same 24 bytes. Session data is unchanged. At the bounded session counts of a single-administrator installation (D6 keeps pending contexts short-lived; sessions expire after 30 minutes idle, 12 hours absolute) the difference is a few kilobytes. The legacy `django_session` table stays (empty) while `django.contrib.sessions` is installed.

## 5. Behaviour (each item tested in `test_session_storage.py`)

- **Every state.** Setup (`verifySetupToken`), pending MFA (password verified), restricted recovery and authenticated sessions are stored under the digest only. `database_text()` (every table), log records at DEBUG and security events contain no raw key; the legacy table stays empty (`test_no_raw_key_at_rest_in_any_session_state`).
- **Rotation.** `cycle_key` (password step, second factor, setup, TOTP re-enrolment) creates the new row and deletes the old digest; the old cookie gets 401 (`test_rotation_deletes_the_previous_row_and_the_old_key_fails`).
- **Sign-out and revocation.** `deleteSession` flushes the row. `identity.signin.revoke` deletes registry rows in its transaction; in the proof a `post_delete` receiver deletes the digest row with the same digest in that transaction (`test_sign_out_and_revocation_delete_the_row_in_one_transaction`). On adoption the receiver and the raw `DELETE FROM django_session …` statement in `revoke` would become one engine call; no behaviour change.
- **Concurrent save after logout.** `save(must_create=False)` on a row deleted by a concurrent logout raises `UpdateError` (Django turns it into `SessionInterrupted`), so a late request cannot resurrect the session (`test_save_after_a_concurrent_logout_does_not_resurrect_the_session`).
- **Expiry and cleanup.** Expired rows are never loaded; `clear_expired` (Django's `clearsessions`) removes them (`test_expired_rows_are_not_loaded_and_cleanup_removes_them`). The registry's own idle and absolute expiry (D5) is unchanged.
- **Transaction and failure.** Each store operation is one statement in the caller's transaction, as in Django's engine. A failed `create` retries with a new key (`must_create`), as before. Asynchronous variants are disabled in the proof (the identity views are synchronous), so no inherited raw-key query is reachable.

## 6. Upgrade (transition)

Legacy rows are never converted: converting would mean reading raw keys to hash them, and the safe result is the same as signing everyone out. Transition procedure:

1. Deploy the engine and its migration (expand-only: one new table).
2. In the same maintenance step, invalidate every session: `python -m identity_sessionproof.invalidate` deletes registry rows, pending second-factor contexts, digest rows and legacy `django_session` rows in one transaction and prints counts only.
3. Every pre-existing cookie then gets 401 and the administrator signs in again.

Tested: a session created under the legacy engine gets 401 under the digest engine even before invalidation (its row is not found by digest), and invalidation empties the legacy table (`test_transition_legacy_sessions_fail_and_are_invalidated`). In section 88 the transition is product → `fidentity`, a fresh identity schema, so no session predates it.

## 7. Restore and recovery

A restored backup contains the digest rows that were live when it was taken. The digest is not a usable cookie, but a client that still holds the cookie from before the restore would be accepted again. DEC-074 D-3 requires that a restore does not recover live sessions. The proof shows both halves with a real `pg_dump`/`pg_restore` in the PostgreSQL container (`test_restore_does_not_bring_sessions_back`):

- the plain dump contains the digest and no raw key;
- control: after sign-out and restore, the old cookie gets 200 again (the risk is real without the step);
- after `invalidate_all()` the same cookie gets 401.

Proposal for adoption: `aegisctl recover`/restore runs the invalidation in the restored database before the app is started (alongside the existing restore steps), and the restore report states the number of sessions invalidated. This is an operator-visible change (every restore signs everyone out), which is the intended behaviour.

## 8. Rollback

Rolling back to the `db` engine: switch the setting back and run the invalidation (digest rows are not usable by the `db` engine; no conversion either way). The migration is expand-only; its table can stay empty or be dropped by a later contract migration. Rolling back across a release with the migration applied follows the existing release gate (DEC-070: resolve forward or restore the pre-update backup).

## 9. Known gaps for the design review (not hidden)

- `identity.keyring_reset` deletes `django.contrib.sessions.models.Session` rows directly. With the digest engine that statement deletes nothing; the registry rows (and through the proof's receiver, their digest rows) are deleted by the same transaction, but **pre-authentication digest rows (setup context, pending MFA) would remain until they expire**. Adoption must make the reset engine-aware (delete the engine's rows). Not changed here: no product or identity-package change is authorised before the design review.
- `identity.signin.revoke` still issues its raw `DELETE FROM django_session WHERE encode(sha256(session_key)) …` statement (harmless and empty under the proof). Adoption replaces it (§5).
- `test_keyring_reset*` pass under the proof profile; their session assertions read the registry and the engine's model, so they do not prove the pre-auth gap above. The gap is stated, not tested.
- The proof name, table name and module location are disposable; adoption would move the engine into the identity package at O1 with a migration name chosen then.

## 10. Decisions requested

- **P-1.** Adopt option E (unkeyed SHA-256 digest-keyed table, Django's own engine semantics), or option D (keyed digest) instead.
- **P-2.** Transition by invalidating all sessions (no conversion), §6.
- **P-3.** Restore invalidates all sessions, wired into `aegisctl` recover/restore, §7.
- **P-4.** Adoption scope: engine in the identity package, engine-aware `keyring_reset` and `revoke`, migration naming at O1, §9.

## 11. Evidence

- Tests: `identity_tests/test_session_storage.py` (8 tests: 1 baseline-only expected failure, 7 proof-only), `identity_tests/test_sessions.py` made engine-agnostic. CI step "WP-004 F-095 - identity tests with the digest-keyed session store proof" runs the whole identity suite under the proof; the existing step keeps the legacy profile and the baseline.
- Local results and section 88: [README.md](README.md).
