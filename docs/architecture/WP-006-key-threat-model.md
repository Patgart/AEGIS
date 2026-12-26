<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-006 — Data key threat model (draft, companion to the key lifecycle ADR)

| Field | Value |
|---|---|
| Status | Draft for PO review with [WP-006-key-lifecycle-adr.md](WP-006-key-lifecycle-adr.md). DEV-601. |
| Scope | Integration credential and sensitive report data keys (the "data ring"). Not the identity key ring except where the boundary is stated. |

## 1. Assets

| Asset | Sensitivity |
|---|---|
| Data ring key bytes (active and retired) | Critical: decrypts all integration credentials and report data |
| Operator custody record (ADR D2, D10) | High: proves origin and key set for recovery |
| Off-host copy of the key | Critical |
| Ciphertext in the database and in backups | Medium alone; High with key |
| Audit events about key operations | Integrity-critical, confidentiality-low (key ID and purpose only) |

## 2. Actors and trust

| Actor | Trust |
|---|---|
| Runtime application principal (`aegis_app`) | Reads ring and ciphertext; must not write audit history or the custody record |
| Installer (`aegisctl`, host) | Bootstraps, rotates, retires; the only writer of the custody record |
| Local host operator | Trusted with the host; attributed by login uid (WP-006 audit P1) |
| Database administrator | Can read ciphertext; should not read keys (keys are not in the database) |
| Backup holder | Holds encrypted backups; needs key copy for recovery |
| Network attacker | Untrusted |
| Compromised application process | Can read the mounted ring while running; this is the main residual risk |

## 3. Threats and mitigations

| ID | Threat | Mitigation in ADR | Negative test (offline model unless noted) |
|---|---|---|---|
| T1 | Key bytes leak into logs, audit rows, exception text or metrics | D5: no key or plaintext in any output; audit subject is key ID | Injected error with key bytes in input: output contains no bytes; audit row has only key ID |
| T2 | Key stored in the database next to ciphertext | Keys never enter the database (D2) | Schema check: no column named like key or material in data tables |
| T3 | Second bootstrap silently replaces the key (data loss or substitution) | D2 refusal when ring or custody exists | Second bootstrap refused; ring unchanged |
| T4 | Ciphertext swapped between purposes or owners (cut-and-paste) | Associated data includes purpose, owner, key ID; identity and data purposes differ | Identity ciphertext decrypted under data purpose fails |
| T5 | Ciphertext replaced with one under an attacker key | Decryption only with ring keys; unknown key ID refused, no trial decryption | Unknown key ID refused; tampered tag refused |
| T6 | Downgrade to a weaker primitive or plaintext fallback | Single primitive; no fallback; `data-key-unavailable` instead of plaintext (D7) | Ring missing: operation fails closed, no plaintext written |
| T7 | Nonce reuse under one key | Random 96-bit nonce plus per-key encryption bound (D4) | Counter check in model: rotation required at bound |
| T8 | Stale or foreign ring restored with a newer database | D8 paired restore matrix | Dump references key absent from ring: restore refused; ring with unlisted key: refused |
| T9 | Rotation interrupted, leaving rows under retired key | Per-row key ID; retirement refused while referenced (D6) | Interrupted rotation model: readable mixed state; retirement refused |
| T10 | Attacker removes an audit row about a key operation | Audit store grants and maintenance role (WP-006 audit, G3) | SQL proof in audit store (not in this stream's offline model) |
| T11 | Operator cannot recover after host loss | D10 off-host copy and custody record | Documented runbook; restore exercise on disposable database |
| T12 | Identity reset destroys integration keys, or the reverse | D9 separate rings and purposes | Reset of identity leaves data ring files byte-identical |
| T13 | Wrong key ring file accepted (file name mismatch, wrong length, bad mode) | D1, D3: key ID is SHA-256 prefix; mode and length checked | Bad length, name mismatch and mode 0644 each refused |
| T14 | Key material in backups unintentionally | Backup procedure excludes the ring; custody separate (WP-009 D12) | Backup manifest check: no ring path (WP-009 evidence, not this stream) |

## 4. Residual risks (for PO acceptance)

- R1: A compromised runtime process reads the mounted ring. Mitigation is limited to read-only mount and no shell tooling in the runtime image. Accepted only with PO risk acceptance (human reserved).
- R2: Data loss on lost ring and lost off-host copy. Accepted only if the PO confirms D7.
- R3: Offline model cannot prove file mode or mount behaviour in the container; those need the deployment matrix (not this stream).
- R4: No hardware key protection. Out of scope (ADR-020).

## 5. Out of scope for this stream

Encryption code, key files, rotation command, restore exercise with keys, installer changes, and any change under `backend/identity/`. These wait for PO approval of the ADR.
