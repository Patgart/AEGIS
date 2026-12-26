<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-006 — Integration secret and report data key lifecycle (draft ADR)

| Field | Value |
|---|---|
| Status | **Draft for PO decision** (DEV, 2026-12-26, stream WP-006, DEV-601). Number to be allocated by the PO. No code, key material, dependency or cryptographic primitive is added by this document. |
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
- The key is never printed, logged or stored in the database.

### D3 Key identity and active key
- Key ID = first 16 hex digits of SHA-256 of the key bytes (same as K1, so a deviating file is detectable).
- Exactly one active key is named in an `active` file; every other key is a retired key that may only decrypt.
- Ciphertext carries the key ID in its header. Decryption never chooses a key by trial.

### D4 Primitive
- **No new cryptographic dependency or algorithm is proposed here.** The DEV proposes to reuse the primitive already approved for K1: AES-256-GCM with a 96-bit random nonce, associated data binding purpose, owner and key ID (`aegis/data/<purpose>/v1|<owner>|<key id>`).
- Nonce collisions: with random 96-bit nonces the number of encryptions per key is bounded by a rotation rule (D6). The bound must be fixed by the PO; the DEV suggests at most 2^32 encryptions per key, far below the NIST recommendation for random nonces.
- If the PO prefers a different primitive, that is a stop under COORD-20261226-PO-013 and this ADR must be re-issued.

### D5 Redaction and logging
- Plaintext secrets and key bytes never enter logs, audit events, error messages, metrics or exception text. Audit events record key ID and purpose only (see WP-006 audit store, `subject` = key ID).
- Decryption failures return one generic error class with no ciphertext or key fragment.

### D6 Rotation
- Rotation adds a new key as active, then rewraps every row (or re-encrypts at next write, with a background rewrap command) and only then retires the old key by moving it out of the ring into a retired archive.
- Rotation is a host command that writes one `key-rotated` audit event per run with counts (no per-row events). Rotation is atomic per row and resumable: each row records the key ID it is encrypted under, so an interrupted rotation leaves a mixed but readable state.
- Retirement refuses while any row still names the old key (checked in the same transaction as the removal of the file record).

### D7 Loss
- Loss of the data ring makes all dependent data unreadable. This is by design, not a bug. The system must **fail closed**: integration features report `data-key-unavailable` and do not fall back to plaintext or to another key.
- Recovery is possible only from the operator custody record plus the off-host copy (D10). Without both, the data is lost. The operator documentation must say so.

### D8 Paired restore
- A database dump and the key material it needs are paired by installation ID and key IDs. A restore refuses when the database references a key ID that is not in the ring, or when the ring contains a key ID that the custody record does not list (stale or foreign ring).
- Restoring an older database dump onto a newer ring is allowed only if every key ID in the dump is present. Restoring a newer dump onto an older ring is refused.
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

- Offline model (`backend/audit` and `docs/architecture/wp-006-evidence/keys/`): bootstrap refusal on second run, active-key selection, unknown key ID refusal, associated-data swap refusal, rotation state machine, retirement refusal while referenced, paired-restore matrix, redaction of error text. Negative cases must fail on mutation.
- Restore exercise on a disposable PostgreSQL, synthetic data only, no real key material in the repository.

## 5. Open questions for the PO

1. Approve D1–D10 as the direction, or amend. In particular D4 (reuse of AES-256-GCM, no new primitive) and the nonce bound in D4.
2. Approve that the data ring is a separate directory and a separate installer-bootstrapped secret (D1, D2).
3. Confirm the off-host copy requirement (D10) is the same mechanism as WP-009 D12, not a new service.
4. Confirm that data loss on lost ring is the accepted outcome (D7).

Until the PO answers, the DEV implements only the non-cryptographic parts: the audit store (outcome 1) and the offline key-lifecycle state model with no key bytes.
