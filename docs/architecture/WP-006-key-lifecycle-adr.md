<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-006 — Integration secret and report data key lifecycle (draft ADR)

| Field | Value |
|---|---|
| Status | **Accepted** (PO-034, COORD-20261226-PO-034 on claude/project-thread-2lzips, c6134ec): F-136, F-137 and F-112 closed, ADR-036. History: revision 4 applied the four DEC-092 amendments (approved in direction at `48c7143`); revision 5 (DEV-607, `5d04402`) holds the PO-025 corrections. Nothing is integrated or activated. Number to be allocated by the PO. No code, key material, dependency or cryptographic primitive is added by this document. |
| Decision reference | DEC-031 (Encryption key bootstrap, rotation and recovery; WP-006; PO) |
| Assignment | COORD-20261226-PO-013, outcome 2 (decision request first, then outcome 1) |
| Base | `fbcc174998f7483de585bdc6bc2d4d4eab32d67ccf74e78541fc088fce99e4f7` (WP-004 candidate, not accepted) |
| Related | [Threat model](WP-006-key-threat-model.md); ADR-034 K1 (identity key ring, `identity.keyring`); ADR-034 D10 (reset marker); ADR-018 (service accounts); WP-009 D12 (operator custody); DEC-034 (backup key recovery); ADM-008 |

## 1. Context

AEGIS will store two classes of secret or sensitive material that are not the identity key ring:

1. **Integration credentials** (for example API tokens or passwords of external systems that AEGIS calls).
2. **Sensitive report data** (findings and evidence that may contain hostnames, addresses and credentials seen during assessment).

The identity key ring (ADR-034 K1) protects TOTP secrets with its own key directory and its own reset semantics (`keyring_reset`). Reusing it would couple the lifetime of integration credentials to identity recovery, and a reset of identity would silently orphan or expose the other class. Therefore a **separate key ring** is required (DEC-031, separation from the identity key ring).

Nothing in this ADR authorises encryption code. Under COORD-20261226-PO-013 encryption code stays excluded until the PO approves this ADR.

## 2. Decision requested

The DEV proposes the following. Each point is a separate choice the PO may accept, amend or reject.

### D1 Separate ring, separate directory
- A second key ring, `AEGIS_DATA_KEYRING_DIR`, with the same file layout as K1 (one 32-byte file per key, mode 0600, directory 0700, file name = key ID). It is never read by `identity` code and never shares a file with K1.
- The data ring is mounted read-only into the runtime container like the identity ring. It is not part of the base image.

### D2 Bootstrap
- Bootstrap happens once, during installation, under installer control (`aegisctl`), not on the first request.
- The installer generates the key with the operating system CSPRNG, writes it atomically (temporary file, `fsync`, rename), and writes an **operator custody record** under the same rules as WP-009 D12: archive-independent, root 0700, file 0600, including installation ID, key ID, creation time and release binding.
- Bootstrap refuses to run if the ring already contains a key or the custody record exists (no silent second bootstrap).
- **Interrupted bootstrap (amended, DEV-603):** bootstrap is two phases. Phase 1 writes a pending marker `data-ring.pending` holding the planned key ID, then writes the key file atomically. Phase 2 writes the custody record atomically and removes the marker. A key file with no custody record, or a marker with no key file, is a pending state: the installer refuses ordinary bootstrap and runs only `aegisctl data-ring verify-pending`, which either completes phase 2 for the file whose ID matches the marker or stops and asks for an explicit `--discard-pending` by the operator. No key bytes are ever overwritten.
- **Older installation (amended, DEV-603):** a host installed before this ADR has no data ring. Bootstrap there is refused while any row in the data-protected tables exists. On an installation with no such rows, bootstrap is allowed once and recorded with the installation ID in the custody record.
- The key is never printed, logged or stored in the database.

### D3 Key identity and active key
- Key ID = first 16 hex digits of SHA-256 of the key bytes (same as K1, so a deviating file is detectable).
- Exactly one active key is named in an `active` file; every other key is a retired key that may only decrypt.
- Ciphertext carries the key ID in its header. Decryption never chooses a key by trial.

### D4 Primitive
- **No new cryptographic dependency or algorithm is proposed here.** The DEV proposes to reuse the primitive already approved for K1: AES-256-GCM with a 96-bit random nonce, associated data binding purpose, owner and key ID (`aegis/data/<purpose>/v1|<owner>|<key id>`).
- **Nonce bound (amended, DEV-603):** with random 96-bit nonces, NIST SP 800-38D limits one key to 2^32 invocations. The DEV proposes the rotation trigger at 2^30 encryptions per key (soft: the installer reports rotation due) and a hard refusal of new encryptions under that key at 2^32. The count is durable: one row per key ID in `data_key_usage`, incremented in the same transaction as each ciphertext write. A refusal at the hard limit fails closed (`data-key-unavailable`).
- **Restore (amended, revision 3):** the counts live in the database, so a restore of an older dump rolls them back and cannot be trusted. After any restore the installer treats every usage count of the restored installation as unknown, retires the key that was active at dump time and creates a new active key before the first write. The restored counts are never used as the bound.
- If the PO prefers a different primitive, that is a stop under COORD-20261226-PO-013 and this ADR must be re-issued.

### D5 Redaction and logging
- Plaintext secrets and key bytes never enter logs, audit events, error messages, metrics or exception text. Audit events record key ID and purpose only (see WP-006 audit store, `subject` = key ID).
- Decryption failures return one generic error class with no ciphertext or key fragment.

### D6 Rotation
- **Journal (amended, DEV-603):** a transaction cannot cover a key file, so rotation is a durable journal with steps `prepared` (new key ID recorded, file not yet written), `key-written` (file written atomically), `rewrapping` (batches of rows re-encrypted, each batch one database transaction that also records the key ID), `verified` (no row names the old key), `retired` (old file moved to the retired archive). Every step is idempotent; an interrupted run resumes from the journal. Readers always select the key named in each row's header, so a mixed state stays readable.
- **Which key new writes use (amended, revision 3):** the active key ID is one row in the database (`data_key_state`, one row per installation). Each write transaction reads it and uses that key; a running worker never caches it beyond its transaction. The row changes to the new key at the start of `rewrapping`, so new writes and rewrapped rows agree from then on. The old key stays readable until `retired`, so a worker still holding the old ID can finish its transaction.
- **Retired keys and backups (amended, revision 3):** a retired key is kept, in the retired archive, for as long as any retained backup of this installation references its key ID (the WP-009 backup manifest lists the key IDs). Removing it is a separate audited step after the last such backup expires. Until then the retired key is never deleted, only archived.
- Rotation writes one `key-rotated` audit event at `retired` with counts (no per-row events, WP-006 audit contract).
- **Confirmed, audited reset (D7, amended revision 3):** a reset that makes data-protected rows unreadable is never automatic. It is an explicit host command that requires the operator to type the installation ID and the number of affected rows, refuses while the ring is in use by a running worker, and writes `data-key-reset` before and after with counts and key IDs only. Without a confirmed reset and no off-host copy, the data is lost (D7 unchanged).
- Retirement refuses while any row or usage count still names the old key. The check and the journal transition to `retired` happen under a lock on the journal row, so a concurrent write cannot add a new reference unseen.

### D7 Loss
- Loss of the data ring makes all dependent data unreadable. This is by design, not a bug. The system must **fail closed**: integration features report `data-key-unavailable` and do not fall back to plaintext or to another key.
- Recovery is possible only from the operator custody record plus the off-host copy (D10). Without both, the data is lost. The operator documentation must say so.

### D8 Paired restore
- A database dump and the key material it needs are paired by installation ID and key IDs. A restore refuses when the database references a key ID that is not in the ring, or when the ring contains a key ID that the custody record does not list (stale or foreign ring).
- Restoring an older database dump onto a newer ring is allowed only if every key ID in the dump is present. Restoring a newer dump onto an older ring is refused.
- **Comparison by ID (amended, DEV-603):** the decision compares key ID sets, never timestamps or ages. Let D be the key IDs referenced by the restored database, R the IDs in the ring, and C the IDs listed in the custody record for the restored installation. Restore proceeds only if D ⊆ R and R = C. A retired archive may contain IDs outside R; they are not used for the restore decision.
- A restore never writes a key into the database.

### D9 Separation from identity
- Identity reset (`keyring_reset`) does not touch the data ring, and the data ring reset (if ever needed) does not touch identity.
- Neither ring's key may decrypt the other's ciphertext: associated data includes the purpose (`identity` or `data`), so a swapped ciphertext fails authentication.

### D10 Off-host copy and custody
- The data ring key must have an off-host copy with independent write control (WP-009 D12 requirement), and the decryption identity needed for recovery stays offline.
- Operators are told in the runbook that a lost key without an off-host copy means data loss.

## 3. Consequences

- Positive: integration credentials and report data survive identity reset; loss scope is explicit; rotation and restore have defined outcomes.
- Negative: one more installer-managed secret and one more custody obligation; rotation and restore need tests on real databases.
- Not solved here: hardware security modules, key escrow services, cloud KMS (none is an approved dependency; ADR-020 forbids mandatory commercial services).

## 4. Acceptance evidence proposed

- Offline model `backend/audit/datakeys.py` with tests in `backend/audit_tests/test_datakeys.py` (no key bytes, no cryptographic primitive): pending bootstrap states, second-bootstrap refusal, older-installation refusal with rows, nonce soft and hard bounds, journal steps and resume, retirement refusal while referenced, restore ID-set matrix, unknown-ID refusal. Negative cases are listed in the threat model T3–T13.
- Restore exercise on a disposable PostgreSQL, synthetic data only, no real key material in the repository.

## 4a. Revision 3 summary (answers COORD-20261226-PO-020)

| Item | Revision 3 position |
|---|---|
| D1, D3, D5, D8, D9 | Sufficient per PO; unchanged. |
| D4 usage count after restore | Counts unknown after restore; retire and create a new key before the first write (above). |
| D6 which key new writes use, worker switch | `data_key_state` row, read per transaction; switches at `rewrapping` (above). |
| D6 retired key retention | Kept while a retained backup references it; removal is separate and audited (above). |
| D7 confirmed, audited reset | Explicit host command with typed confirmation and audit events (above). |
| Offline model | `backend/audit/datakeys.py`; the restore and counts rules are in the model (F-137, DEC-092). |

## 4b. ADR-036 amendments (DEC-092, revision 4)

Approved in direction by the PO as ADR-036 with these four amendments. They supersede the matching text above.

1. **One source for the active key (D3, D6).** The database row `data_key_state` decides which key is active. The `active` file is removed, or kept only as a checked copy that never decides: a mismatch refuses writes and never switches the key.
2. **Lock (D6).** Every encrypting transaction holds a shared lock on that row until it commits. The switch takes the exclusive lock, so no write made with the old key can commit after `verified`.
3. **Restore with retired keys (D8).** A dump whose key is only in the retired archive is restorable: the restore first returns the needed archived keys to the ring for decryption only, each checked against the custody record. It then compares the ID sets and creates a new active key. Retired keys are kept for this case (D6).
4. **Named writers of key events (D6, D7).** `key-rotated` and `data-key-reset` are written by the installer's host role only. The application role may not write them (binding in the draft migration).

Model additions in revision 4 (`backend/audit/datakeys.py`, 35 tests): the switch with a late writer, restore from the retired archive, and an interrupted reset that stays pending until the confirmed command is repeated. Restored usage counts are modelled as well (`restore_ring`: counts cleared, all keys retired, new active key recorded in custody). The ring check refuses a key the custody record does not list (F-137). Revision 5 records these corrections; ADR-036 is Accepted (PO-034).

## 5. Open questions for the PO

1. Approve D1–D10 as the direction, or amend. In particular D4 (reuse of AES-256-GCM, no new primitive) and the nonce bound in D4.
2. Approve that the data ring is a separate directory and a separate installer-bootstrapped secret (D1, D2).
3. Confirm the off-host copy requirement (D10) is the same mechanism as WP-009 D12, not a new service.
4. Confirm that data loss on lost ring is the accepted outcome (D7).

Until the PO answers, the DEV implements only the non-cryptographic parts: the audit store (outcome 1) and the offline key-lifecycle state model with no key bytes. Amendments in this revision (DEV-603): D2 interrupted and older-installation bootstrap, D4 nonce bounds, D6 journal, D8 ID-set comparison. D1, D3, D5, D7, D9 and D10 are unchanged.
