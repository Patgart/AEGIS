# ADR-034 — Local identity: enrolment, sessions, MFA, recovery and source-address policy

| Field | Value |
|---|---|
| Status | **Revision 3 accepted for the bounded internal increment I1 only** (PO, [COORD-20261221-PO-001](../../project/AGENT_COORDINATION.md#coord-20261221-po-001--wp-004-internal-bootstrap-slice), DECISION_LOG "DEC-029 — WP-004 revision 3 and isolated I1", DR-16 to DR-20, reviewed at `f4bc397689dd…`). **I1 Accepted** at tested revision `c2ea8625300d…` (F-048/F-049 closed; [COORD-20261221-PO-004](../../project/AGENT_COORDINATION.md#coord-20261221-po-004--wp-004-internal-sessions-and-mfa)). **I2 assigned** by the same entry (isolated sessions, MFA and admission; D4–D6) and implemented in DEV-045; **Changes Requested** (F-050, F-051; [COORD-20261221-PO-005](../../project/AGENT_COORDINATION.md#coord-20261221-po-005--wp-004-i2-corrections)), corrected in DEV-046; **I2 Accepted in isolation** at `392da3b207f7…` (F-050/F-051 closed, [COORD-20261221-PO-006](../../project/AGENT_COORDINATION.md#coord-20261221-po-006--wp-004-internal-host-recovery)). **I3a assigned** by the same entry (internal host recovery, D9/D10) and implemented in DEV-047; **Changes Requested** (F-052–F-054, [COORD-20261221-PO-007](../../project/AGENT_COORDINATION.md#coord-20261221-po-007--wp-004-host-recovery-corrections)), corrected in DEV-048; re-reviewed under [COORD-20261221-PO-008](../../project/AGENT_COORDINATION.md#coord-20261221-po-008--wp-004-recovery-outcomes-and-locking) (F-052/F-054 closed, F-053 open, F-055 raised), corrected in DEV-049; **I3a Accepted in isolation** at `9e2abc18e0e7…` ([COORD-20261221-PO-010](../../project/AGENT_COORDINATION.md#coord-20261221-po-010--wp-004-internal-client-address-and-source-policy), F-053/F-055 closed). **I3b assigned** by the same entry (internal client address and admin source policy, D7/D8) and implemented in DEV-050, awaiting PO review. The `identity.0003` shape is approved (DEC-029, 2026-12-21; reversal only while no host-recovery event exists, otherwise fix forward). Operator-facing approval (O1), the rest of I3 and the revision 6 contract lock are separate, pending decisions. I1 and I2 live in the internal `identity` package; no production authentication, protected route or product URL exists. K1 dependency approved by the human owner subject to C-15i ([COORD-20261221-PO-002](../../project/AGENT_COORDINATION.md#coord-20261221-po-002--k1-dependency-approval-and-image-verification)); not yet adopted in the product lock or image. |
| Author / date | DEV, 2026-12-20 |
| Decision gate | DEC-029 (UI sessions, API tokens, enrolment and MFA recovery) |
| Requirements | ADM-001, ADM-002, ADM-020, SEC-007, NFR-001; risk RSK-023 |
| Builds on | ADR-014 (same-origin boundary, `__Host-aegis_session`, CSRF, `AEGIS-Session` 401 challenge), ADR-033 (Caddy as the only path to the app, integrated and relay modes, controlled migrations, release gate), ADR-005 (database principals), ADR-017 (application-level credential encryption, WP-006) |
| Companion design | [WP-004 identity design](../architecture/WP-004-identity-design.md), revision 3: threat model, acceptance and concurrency matrices, slices, contract draft, migration plan, evidence plan |
| Probe evidence | [wp-004-evidence](../architecture/wp-004-evidence/README.md) (disposable; synthetic data) |

## Revision history

- **r1** (DEV-040, `ab4c2d8`): first draft. PO review (PO-009) raised F-044 to F-047 and disposed DR-1 to DR-11 in DECISION_LOG.md ("DEC-029 — WP-004 identity discovery reviewed").
- **r2** (DEV-041, this revision):
  - D1 becomes one versioned state row shared by issue, reissue and completion (F-044).
  - The host generates tokens, so containers see only digests (F-046).
  - D6 becomes admission before verification (F-045).
  - D7 makes relay mode refuse identity without validated trusted CIDRs.
  - D9 gets the same versioned grant for recovery, a secret-free URL and keyed recovery-code digests.
  - The first operator-facing slice now includes host recovery, session expiry and both proxy modes (F-046).
  - The migration section is replaced by the verified Django graph (F-047).
- **r3** (DEV-042, this revision). PO-010 closed F-044 and F-047 at design level and disposed DR-12 to DR-15.
  - D6: admission rows are never reset inside their window, a completed sign-in included. This gives a hard limit per window. Every factor consumes an account slot, codes check their context first, the key budget is exact, and the failure streak is a separate state (F-045).
  - D9: emergency recovery completes on the host terminal in one transaction, and the revocation point is that commit. The browser recovery grant and `/recover` are removed. Policy repair, key ring loss and aborted recovery are defined (F-046).
  - D7 and D8 state what host recovery does not need.
  - D4 records the K1 runtime-image evidence: the bundled OpenSSL is not visible to Syft, so an explicit inventory is proposed (DR-13).
  - "r2" below still marks text unchanged since r2.
- **r3, I1 implementation note** (DEV-043, after PO-001/PO-002 of 2026-12-21): the design decisions are unchanged.
  - Status line: r3 accepted for I1 only (DR-16); host-only recovery direction and admin source policy in O1 accepted (DR-17/18); K1 approved by the human owner with C-15i (DR-19, D4 below); revision 6 draft reviewed as design input only (DR-20).
  - D1/D2 record where I1 lives: the internal package `backend/identity` (app label `identity`), outside `src/aegis`, so the app image does not contain it; it moves to `aegis.identity` at O1 with the same label and migration names. The one-shot command is `python -m identity.enrol` until then.
  - D4 records the K1 approval and the C-15i verification it requires.
- **r3, I1 correction note** (DEV-044, COORD-20261221-PO-003): D1 completion uses only the server-held context (F-049) and D1 outcomes define audit-failure handling (F-048). D2: usernames are ASCII only (no NFKC folding) and at most 64 characters, matching the draft.
- **r3, I1 acceptance and I2 implementation note** (DEV-045, COORD-20261221-PO-004): the PO accepted I1 at `c2ea8625300d…` and closed F-048/F-049. I2 implements D4 (TOTP, recovery codes, K1 sealing), D5 (sessions) and D6 (admission) in the internal package; the decisions are unchanged. The "I2 implementation" notes under D4, D5 and D6 and in "Migrations" record what was built, where the implementation is narrower than O1, and what I2 found ([I2 evidence](../architecture/wp-004-evidence/i2/README.md)).
- **r3, I2 correction note** (DEV-046, COORD-20261221-PO-005): the PO requested changes on I2 for F-050 (D6: the first allocation of a new key at the budget boundary could split one key across its own counter and the overflow key) and F-051 (D4: a non-ASCII `active` marker escaped the key ring's unavailable result). Both are corrected in the I2 notes below; the decisions are unchanged. DEC-029 also settled DEV-045 (a)–(c): no 429 on new operations without a limiter, 400 `validation-error` for the password policy and invalid confirmation codes, and two identity migrations ([I2 corrections evidence](../architecture/wp-004-evidence/i2/corrections/README.md)).

## Context

AEGIS has no identity yet. The WP-003 baseline serves `getApiMeta`, the shell, `livez` and `readyz`. ADR-014 fixes the cookie, CSRF and 401 contract, and `aegis.api.boundary` ships the boundary steps unregistered. WP-004 must add the first account with no default password and no unauthenticated setup race (NFR-001). It must provide local accounts with TOTP and an emergency local administrator that does not depend on SSO (ADM-002). It must also provide source-address restriction and login throttling that hold in both proxy modes (ADM-020).

Constraints from the existing system:

1. The app's only peer is the AEGIS Caddy proxy (TB-2). In integrated mode Caddy sees the real client. In relay mode every request arrives from the operator proxy (probe controls C2/C3).
2. Gunicorn runs several workers (default 2), so worker-local state is not shared (F-042/F-043). Identity state, including attempt counters, lives in PostgreSQL.
3. DDL runs only in the migration job as `aegis_migrator`. `aegis_app` has DML on schema `aegis` through default privileges (ADR-005). The release gate compares the image's migration files with its release manifest (ADR-033).
4. The host operator is trusted (TB-8). There is no Docker socket in any AEGIS container.
5. API contract revision 5 is locked (`9040bd78f1bb…`). Identity operations need revision 6.

## Decisions proposed

### D1. Enrolment: host-generated token, one versioned state row (F-044)

- **State.** A singleton row `identity_enrolmentstate` holds:
  - `state`: `open` or `completed`;
  - `token_version`: increases on every issue;
  - `token_sha256` and `expires_at`: describe the only valid token.

  A check constraint forbids a digest or expiry once the state is `completed`. The migration creates the row as `open` with no token.
- **One transaction boundary.** Issue, reissue and completion each start with `SELECT … FOR UPDATE` on that row and decide only on what they read under the lock. They are therefore serialised in commit order:
  - *Issue / reissue*: refused if `completed`. Otherwise `token_version + 1`, the new digest and a new expiry (default 24 h, allowed 1–72 h). The earlier token stops working when this commits.
  - *Begin setup*: an unlocked read that validates the token and binds the 15-minute server-side setup context to `token_version`. It consumes nothing.
  - *Completion*: uses only the server-held setup context, never a second token submission (F-049, I1 correction). Refused unless `open`, the context's version equals the current `token_version` (every issue increments it, so a reissue invalidates older contexts), the context has not expired and the token has not expired. The context holds the version and its expiry only, no token and no digest. In the same transaction it creates the administrator, TOTP device and recovery-code digests, sets `completed` and clears digest and expiry. It then issues the authenticated session.
- **Outcomes.** A superseded context, an expired token, a wrong token, a completed state and a lost race all get the same generic refusal (`setup-unavailable`). Any error after the lock rolls back the whole transaction. Nothing is consumed, and the same token stays valid until it expires or is replaced. After completion every setup operation answers 404. Audit (F-048, I1 correction): the success events of issue and completion are written in the same transaction as the change, so a failing audit write rolls the change back. Refusal and failure events are written afterwards in their own savepoint as best effort; if that write fails, the original refusal or failure is still returned and only a bounded diagnostic (event action and exception class, never a message, input or secret) is logged.
- **Host generation.** `aegisctl enrol` generates the token on the host (256 bits from the OS CSPRNG) and sends only its SHA-256 digest to a one-shot command in the app image (`docker compose run --rm --no-deps -T app python -m aegis.identity.enrol issue`, digest on stdin, principal `aegis_app`). It prints the token once to the controlling terminal. It refuses when stdout is not a TTY unless `--output-file` names a new file, which it creates with mode 0600. The token is never a command-line argument, environment variable, container input or log line. The printed setup URL (`https://<site>/setup`) carries no secret. The browser sends the token once, in a TLS request body.
- **Evidence.** Probe P-4 ([enrolment-lifecycle.py](../architecture/wp-004-evidence/probes/enrolment-lifecycle.py), PostgreSQL 18.7):
  - 50 randomised concurrent rounds of reissuers and retrying completers passed all invariants.
  - The deterministic interleavings passed: superseded context refused, reissue during completion refused, and a failed completion rolled back.
  - The DEV-040 shape reproduces both anomalies: it accepted a superseded token and left an orphaned valid setup token.
- **I1 implementation (DEV-043, corrected in DEV-044 for F-048/F-049).** `identity.enrolment` implements issue, reissue, begin and completion exactly as above; failures after the lock raise `SetupFailedError`, a subclass of the generic refusal that callers answer identically. Input limits (token 16–128, ASCII username up to 64 folded to lower case, display name 1–150, password 12–256) equal the revision 6 draft's request schemas, and a test compares them. The PO approved the temporary module path `identity.enrol` for the isolated increment (COORD-20261221-PO-003); it is revisited with O1. Implementation details: with an injectable clock and `lock_timeout` 5 s on the row lock. Completion takes a `SecondFactorProvisioner`; the TOTP device and recovery codes are I2, so in I1 only labelled test doubles implement it. Session issuance after completion is I2. The command `python -m identity.enrol issue [--ttl-hours N]` reads the digest from stdin and prints only the version and expiry; `aegisctl enrol` (host token generation) is O1. Tests: [identity_tests](../../backend/identity_tests/) and [I1 evidence](../architecture/wp-004-evidence/i1/README.md).
- **Alternatives.**
  - **E2** first visitor wins: rejected (NFR-001).
  - **E3** CLI-only account creation: kept for emergency recovery, D9.
  - **E4** token in the container log: rejected.
  - **E5** token record in installer-owned `aegis_ops`: needs installer-managed DDL and a second lock domain; not proposed.
  - **E6** separate token table plus singleton completion (r1): rejected by P-4's controls.

### D2. Accounts: custom user model from the first identity migration (F-047)

`AUTH_USER_MODEL = "identity.Account"` with:

- a UUID primary key;
- `username` unique and stored case-folded (check constraint `username = lower(username)`, because Django requires `USERNAME_FIELD` to be unique);
- display name and `is_active`;
- no `PermissionsMixin`: authorisation is WP-005's, so `identity.0001` does not depend on auth's group and permission tables.

`django.contrib.contenttypes`, `django.contrib.auth` (needed for `authenticate`, `login` and the password machinery) and `django.contrib.sessions` join `INSTALLED_APPS`. The verified graph and the manifest consequences are in "Migrations" below. Until WP-005, every local account holds the single built-in administrator capability, checked through one predicate that WP-005 replaces.

I1 (DEV-043) adds `created_at` and the columns later increments need on the same table, so the first release ships one account table: `credential_version` (≥ 1, I3 revocation point), `failed_streak` (≥ 0, I2, never read by admission) and `needs_reenrolment` (I3). Usernames are accepted as `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` (ASCII only, no Unicode normalisation) and stored in lower case; two database constraints keep the folded form (the column allows 150 characters for later widening), so case variants cannot coexist and no Unicode confusables are accepted. A later account-management slice may widen the character set with a new constraint.

### D3. Passwords

PBKDF2-SHA256 at the iteration count of the pinned Django release is accepted for the MFA-only design (DR-3). Policy:

- minimum 12 and maximum 256 characters;
- Django's common-password and similarity validators;
- no composition rules or periodic expiry.

Configurable policy bounds (minimum length 12–64; session limits as in D5) arrive with the account-management slice.

### D4. TOTP, recovery codes and secret protection

- **TOTP.** RFC 6238 with SHA-1, 6 digits and a 30 s step; ±1 step; constant-time comparison. The last accepted step is stored per device, and any step at or below it is refused, under `SELECT … FOR UPDATE`. TOTP is mandatory for every interactive local account (DR-8). Enrolment shows the base32 secret and the `otpauth://` URI, with no QR dependency (DR-9). The implementation uses the standard library (P-3 reference: RFC 4226/6238 vectors plus window and replay rule, 35 checks).
- **Recovery codes.** 10 codes of 16 base32 characters (80 bits), shown once and grouped for typing. Each is stored as HMAC-SHA-256 under an HKDF subkey of the identity key (`info = aegis/identity/recovery-code/v1`), so a database dump alone does not allow offline guessing. Each code is consumed at most once under a row lock. A redemption passes the same admission as any other second-factor attempt (D6).
- **Secret protection (K1, preferred direction per DR-2, not adopted).** TOTP secrets use AES-256-GCM with a 96-bit random nonce. The associated data binds purpose, account and key ID. Keys live in a key-ring directory mounted read-only like the other secrets: one 32-byte file per key, mode 0600, file name = key ID (first 16 hex digits of the SHA-256 of the key). There is one active key. Rotation adds a key, rewraps every secret and then retires the old key. Probe P-7 shows this lifecycle and fail-closed restore without the key ring in the product base image (amd64 locally; CI on amd64 and arm64). Dependency facts for the PO and the human owner:
  - `cryptography` 51.0.1, licence Apache-2.0 OR BSD-3-Clause, with `cffi` 2.1.1 (MIT-0) and `pycparser` 3.12 (BSD-3-Clause);
  - abi3 manylinux wheels for x86_64 and aarch64;
  - pip-audit: no known vulnerabilities on 2026-12-20;
  - the wheel **bundles its own OpenSSL** (4.1.1 in 51.0.1), so OpenSSL fixes for this path arrive through `cryptography` releases, not Debian updates, and SEC-009 scanning must cover the wheel.

  - **Runtime-image evidence (P-10, r3).** A throwaway image from the product base contains the exact hash-locked wheels (downloaded on the host with `--require-hashes`, installed with `--no-index`). It runs as UID/GID 10001 with a read-only root filesystem, no capabilities and no network. Results:
    - key ring created 0700/0600 by the runtime principal;
    - seal, rotate, backup, rewrap, retire and restore work;
    - fail closed for data restored without its ring, for a pre-rotation backup with the live (retired) ring, and for another non-root principal (UID 10002).
  - **Visibility.** The pinned Syft catalogues `cryptography`, `cffi` and `pycparser`, but **not the OpenSSL statically linked into `_rust.abi3.so`**. It lists only the base image's Debian OpenSSL 3.5.10. Without correction, SEC-009 scanning would not assess the bundled OpenSSL. **Proposed explicit inventory:** at image build, a CycloneDX component `openssl` with the version read at runtime (`backend.openssl_version_text()`), `purl pkg:generic/openssl@<v>`, CPE `cpe:2.3:a:openssl:openssl:<v>`, licence Apache-2.0 and the `.so` location. It is merged into the image SBOM like the frontend fragment (`deploy/release/frontend-sbom.py` pattern) and scanned by the pinned Grype. In CI on amd64 and arm64 (run 50669136232), the same component at OpenSSL 3.0.0 gets 83 Grype matches, so Grype assesses it; 4.1.1 gets none (Grype DB built 2026-12-20T06:18:31Z). The probe image adds no matched component. The SEC-009 gate fails there only on the base image's CVE-2026-150246 (shadow), which the product image already fixes (`deploy/image/debian-updates.txt`).
  - **Notices and source obligations.** The wheel ships `LICENSE`, `LICENSE.APACHE` and `LICENSE.BSD`; `cffi` and `pycparser` ship `LICENSE`. All three must go into `THIRD-PARTY-NOTICES.txt` (ADR-004 notice path). OpenSSL 3+ is Apache-2.0, so its licence must also be listed for the bundled copy. None of these licences is copyleft, so there is no source-offer obligation. Apache-2.0 requires the licence and any NOTICE text to be kept. The wheel includes no separate NOTICE file.
  - **Patch owner and triggers.** DEV owns updates, and the PO reviews the security disposition. Triggers:
    - a `cryptography` release (OpenSSL fixes arrive only that way);
    - an OpenSSL security advisory affecting the bundled version;
    - a Grype match on the inventory component or on `cryptography`/`cffi`/`pycparser`;
    - pip-audit findings;
    - the weekly survey.

  No pin or adoption is proposed in this revision. A mandatory production dependency decision is reserved to the human owner after PO recommendation (DR-13).

  - **Approval record (2026-12-21).** The human project owner approved `cryptography` 51.0.1 as a mandatory runtime dependency for K1, with explicit SBOM and scan coverage for the OpenSSL bundled in the wheels (DR-19, [COORD-20261221-PO-002](../../project/AGENT_COORDINATION.md#coord-20261221-po-002--k1-dependency-approval-and-image-verification)), under DEC-056 and SEC-009. The approval does not by itself change the product lock, pins or image: adoption happens in its assigned scoped integration (with O1 at the latest).
  - **C-15i (required before O1, on amd64 and arm64).** For the exact candidate image:
    1. bind the explicit OpenSSL component to the installed, hash-locked `cryptography` wheel (name, version, wheel file hash, platform tag) and to the version the installed backend reports at runtime;
    2. merge the component into the candidate's SBOM and scan it with the pinned Grype; record image digest, wheel identity, scanner database and gate result;
    3. positive control: the same component at a known-vulnerable version must be matched by the scanner;
    4. negative controls: a missing component, a version different from the runtime report, or a component not bound to the installed wheel must fail the gate (fail closed);
    5. keep the notices (`LICENSE`, `LICENSE.APACHE`, `LICENSE.BSD`, cffi, pycparser, OpenSSL Apache-2.0) in `THIRD-PARTY-NOTICES.txt` and the patch ownership and triggers above.

    The P-10 probe already demonstrates steps 2 and 3 in a throwaway image; steps 1 and 4 and the exact product image are not yet implemented.

- **I2 implementation (DEV-045).**
  - TOTP: `identity.totp` (standard library; RFC 4226/6238 vectors, ±1 step, constant-time comparison of every candidate, replay rule under the device row lock). Secrets are 20 random bytes, shown as unpadded base32 and an `otpauth://` URI (issuer `AEGIS`).
  - Recovery codes: 10 × 16 base32 characters (80 bits), shown once as `XXXX-XXXX-XXXX-XXXX`; input is case- and separator-insensitive. Stored as `HMAC-SHA-256(HKDF(key, info = aegis/identity/recovery-code/v1), "<account id>|<code>")` with the key ID; consumed once under a row lock.
  - K1: `identity.keyring` (AES-256-GCM, 96-bit random nonce; associated data `aegis/identity/<purpose>/v1|<owner>|<key id>`). The ring is a directory (`AEGIS_IDENTITY_KEYRING_DIR`): mode 0700, files `<key id>.key` with mode 0600 and 32 bytes whose SHA-256 prefix is the file name; the active key is the only key or the one named in `active` (an `active` file, when present, is always read; content that is not ASCII is refused like any other deviation, without its bytes in the message: F-051, DEV-046). Any deviation refuses the whole ring (503 `identity-unavailable`, no password-only fallback). Rotation, rewrap, backup and reset are I3/O1.
  - `cryptography` 51.0.1 is installed **only** in a separate, hash-locked test environment (`backend/identity_tests/k1-env.sh` with `k1-requirements.txt`, the same wheels and hashes as the K1 probe, binary wheels only). The product lock, the product settings and the image do not contain it; a product test checks this.
  - The setup TOTP secret is generated at `verifySetupToken`, kept in the session only sealed (purpose `setup-totp`, owner bound to the token version and a random context nonce), and confirmed by the `totp_code` of `completeSetup`; the device is then sealed for the new account with the confirmed step as its last step, so the setup code cannot be replayed at sign-in.

### D5. Sessions

- Server-side Django database sessions in `__Host-aegis_session` (Secure, HttpOnly, SameSite=Lax, Path=/, no Domain; ADR-014).
- States:
  - `password-verified`: 5 min, can only submit a TOTP or recovery code;
  - `restricted-recovery`: can only enrol a new TOTP device;
  - `authenticated`.
- The key rotates at the password step, at second-factor completion, on privilege change and on password change. Django's `login()` also rotates the CSRF token.
- **Expiry in the first operator-facing slice:** idle 30 min and absolute 12 h. Both are enforced on every request from the registry row (`last_seen_at`, written at most once a minute, and `absolute_expiry`). An expired session is deleted and answers 401 with the challenge.
- Registry `identity_sessionrecord` (account, SHA-256 of the session key, timestamps, authentication level, client address, coarse user-agent class) supports listing and revocation.
- CSRF follows ADR-014. The anonymous `getAuthCsrf` covers sign-in (login CSRF).
- **I2 implementation (DEV-045).** `identity.signin` and the internal views (`apidev.identity_urls` with `apidev.identity_settings` only).
  - Database sessions with `SessionMiddleware` in the development settings only; cookie attributes as above. The session key rotates at `verifySetupToken`, at the password step, at second-factor completion (`login()`), at completion of setup and at TOTP re-enrolment; the CSRF token rotates at each of these.
  - The password-verified state is a `PendingSecondFactor` row (5 minutes, 5 attempts, the account's `credential_version`) whose ID is the only identity datum in the pre-authentication session. The restricted state is a registry row with level `restricted-recovery`; it can call only `startTotpEnrolment`, `confirmTotpEnrolment` and `deleteSession` (`getCurrentSession` answers 401).
  - Registry `SessionRecord`: SHA-256 of the session key, level, `credential_version`, `created_at`, `last_seen_at` (written at most once a minute), `absolute_expiry`, client address and a coarse user-agent class (`browser`, `other` or empty). Every request checks idle (30 min), absolute (12 h), the credential version and `is_active`; a failing check deletes the registry row and the Django session row in one transaction and answers 401.
  - D9's in-flight rule: the second-factor step re-reads `credential_version` `FOR SHARE` in the transaction that consumes the code and inserts the session, and refuses if it differs from the context's.
  - Revocation deletes registry rows and their `django_session` rows (matched by `encode(sha256(session_key))`) in one transaction. TOTP re-enrolment revokes the account's other sessions and pending contexts in its transaction.
  - Sign-out (`deleteSession`) checks CSRF first, answers 204 also without a session and is idempotent.

- **I3b correction F-056 (DEV-051, COORD-20261221-PO-011).** Resolving a session only validates it (`signin.resolve`: idle, absolute, credential version, active account; an expired row is still revoked). Activity is recorded separately (`signin.record_activity`, still at most once a minute) and only after authentication, CSRF, the body and the D7/D8 address boundary have admitted the request: on `getCurrentSession` (200), `startTotpEnrolment` and `confirmTotpEnrolment` (also when admission or the code then refuses: the request came from an allowed source with a valid session). No refused request (wrong level, CSRF, missing or invalid address, outside the policy) extends the idle timeout; sign-out revokes as before. Proven with PostgreSQL and a controlled clock: a denial at minute 29 leaves `last_seen_at` unchanged and the session is gone at minute 30.5.

### D6. Attempt admission before verification (F-045, r3)

- **Hard limit.** Before any password, TOTP or recovery-code verification, the request reserves one slot on every key that applies, for the current 15-minute window aligned with `date_bin`. Nothing deletes, decrements or resets a row of the current or previous window, a completed sign-in included. The only statements that change `attempts` are the conditional increments below. So **at most `limit` verifications start per key and window**, whatever the number of workers, processes or in-flight requests, and whatever sign-ins complete. Windows are aligned, so the bound over any sliding 15-minute interval is `2 × limit`, and over 24 hours `96 × limit`. Both are finite and documented (P-8 part 5).
- **Keys, limits and order:**
  1. Second-factor context, for code attempts only, limit 5. `UPDATE pending_mfa SET attempts = attempts + 1 WHERE id = … AND attempts < 5 AND expires_at > now() RETURNING`. A code refused here takes no other slot.
  2. Client address (IPv6 keyed by /64), limit 30.
  3. Account, limit 10. The key is the HMAC of the folded username, whether or not the account exists.

  **Every factor** (password, TOTP code, recovery code) consumes one address slot and one account slot. Therefore the total verification work per account and window is at most 10, and a known password cannot be traded for more code guesses. A refusal at any key ends the request. Slots already reserved on earlier keys stay spent, which is conservative: reservations are always at least the verifications started (P-8 part 2 in CI: 30 address reservations, 28 starts).
- **Statement per key.** `UPDATE … SET attempts = attempts + 1 WHERE key = … AND window = … AND attempts < limit RETURNING`. If the row exists and nothing is returned, the request is refused. Otherwise the key is new and goes through the key budget below, then `INSERT … ON CONFLICT DO UPDATE … WHERE attempts < limit RETURNING`. Each admission is one short transaction, and no lock is held while hashing.
- **Key lifecycle and exact bound.**
  - Keys of existing accounts are always their own, bounded by the number of accounts.
  - Every other new key (unknown-username digest, client address) first takes one unit from a per-kind, per-window budget row with a conditional update (`used < budget`, proposed budget 10,000 per kind). When the budget is spent, the request uses that kind's single overflow key, which has the same limit. Races may spend a unit on a key that another request inserts, which only lowers the count. So distinct keys per kind and window are **at most budget + 1 (+ number of accounts for the account kind), exactly, under any concurrency** (P-8 part 4).
  - Rows and budget rows of windows older than the previous window are deleted at admission (bounded batches) until WP-008 schedules the clean-up. Stored rows therefore stay at most `2 × (accounts + 2 × (budget + 1))`, plus live second-factor contexts, which expire after 5 minutes and are created only by admitted, successful password verifications.
- **Failure state (separate).** `account.failed_streak` counts consecutive failed verifications of an existing account and is reset by a completed sign-in. It drives a security event (D10) at 5 and every 5 thereafter, and it is **never read by admission**. Unknown names run the same `UPDATE` (matching no row), so the write is no existence signal. No other per-account failure state exists.
- **Responses.** Refused admission is 429 `too-many-attempts` with `Retry-After` set to the window's remaining seconds. Unknown and existing accounts get identical status, problem code and body, and the hasher also runs for unknown accounts. A failed verification is 401 `invalid-credentials` with the same body for every cause.
- **Availability.** There is no permanent lockout: a refused key recovers at the next window. An attacker who knows a username can hold that account at its limit while the attack lasts. This is the accepted cost of a hard limit. Mitigations are the admin source policy (D8), which applies before admission, and host recovery (D9), which is not subject to admission. Host recovery does not clear admission rows, so it does not reopen the window for the attacker either. The operator then signs in after the window, or from an allowed source.
- **Evidence.** Probe P-8 ([admission-window.py](../architecture/wp-004-evidence/probes/admission-window.py)): a legitimate sign-in completes while 8 processes × 8 threads attack, and account starts stay at exactly 10. The r2 rule (delete on completion) over-admits. Also covered: address limit with a completion in flight; 32 codes on one context, of which 5 are checked and take 6 account slots in total; exact key bound under spraying by 8 processes; window lifecycle and retention; failure streak independent of admission. P-5 (r2) stays as evidence for the admission statements; its reset case is superseded.
- The public metadata limiter (ADR-014 option C) plays no part in identity.
- **I2 implementation (DEV-045).** `identity.admission`, tables `identity_admissioncounter` (kind, key digest, window start, attempts > 0; unique per kind, key and window) and `identity_admissionbudget`. Windows are aligned to the Unix epoch in 15-minute steps (the same boundaries as `date_bin` with the epoch origin), computed from the injected clock.
  - Key digests are `HMAC-SHA-256` under a `SECRET_KEY` subkey (`salted_hmac`, salt `aegis/identity/admission/v1`), so the table holds no username or address in clear and admission does not depend on the key ring. Consequence: every worker must share `SECRET_KEY` (production reads one secret file; the 2-worker test passes it explicitly).
  - IPv4-mapped IPv6 addresses are keyed as IPv4; other IPv6 addresses by their /64.
  - Setup steps (`verifySetupToken`, `completeSetup`) reserve an address slot only: no account exists yet.
  - Finding during I2 (fixed before submission): under READ COMMITTED, a key row inserted by a concurrent request after the conditional `UPDATE`'s snapshot is visible to the following existence check, which r3's statement sequence (and P-8) read as "at the limit". That refuses a request below the limit (under-admission; the bound itself is never exceeded). The DEV-045 fix (repeat the conditional `UPDATE` once) is superseded by the F-050 sequence below, which rechecks the key under the budget lock. Found by the 4-process address test (29 of 30 admitted in 2 of 9 local runs before the fix).
  - F-050 (PO-005, corrected in DEV-046): two requests of one new key could both find no row; the first spent the last budget unit and committed the dedicated key, the second then found the budget spent and charged the overflow key, so the key had two counters (31 address or 11 unknown-name starts in a window); with budget to spare both spent a unit for the same key. Corrected sequence of `reserve()`, one short transaction: (1) conditional increment of an existing row; a row at the limit is refused at once (attempts never decrease within a window); (2) an existing account's own key: conditional upsert, no budget; (3) any other key: the kind's budget row for the window is created if needed and locked `FOR UPDATE`, which serialises the first allocation of every key of that kind and window; under the lock the key is checked again and used if another request allocated it; only a key still missing spends one unit (then upsert) or, with the budget spent, takes a slot of the overflow key. The lock is held only for these few statements; no hash or code is verified inside it. Deterministic PostgreSQL tests (`test_admission_contention.py`) hold one reservation after it found no row while another allocates the key, at the last budget slot and with budget to spare, for a repeated address and a repeated unknown name: before the correction 31/30 and 11/10 starts and 2 budget units; after it exactly 30/10, one counter, one unit, 429 with `Retry-After`, and existing accounts unaffected.
  - Admission refusals are not recorded as security events: their number is not bounded by admission, so per-request events would let a client grow the table without limit. Failed verifications (bounded by admission) record `sign-in-failed`; the failure streak records `sign-in-failure-streak` at 5 and every 5 thereafter.
  - Client address in I2 is `REMOTE_ADDR`, explicit trusted synthetic input in the tests; the production policy (D7 header, relay attestation) and D8 are I3.

### D7. Client address and relay refusal

- **Header.** Caddy sets `X-Aegis-Client-Ip: {client_ip}` on every proxied request, replacing any client value (P-2 I1/I2, R2). The app reads the client address only through this header. A request without the header, or with an unparsable value, gets 400 on identity operations (fail closed).
- **Integrated mode:** no `trusted_proxies`.
- **Relay mode:** `servers { trusted_proxies static <AEGIS_RELAY_TRUSTED_CIDRS>; trusted_proxies_strict }`. The strict option is mandatory (control C1).
- **Relay refusal.** `aegisctl` validates `AEGIS_RELAY_TRUSTED_CIDRS`:
  - it must not be empty;
  - each entry must be a valid CIDR;
  - nothing wider than IPv4 /16 or IPv6 /48 is allowed, and no `0.0.0.0/0` or `::/0`.

  Only after validation does it render the Caddy servers block and pass `AEGIS_CLIENT_ADDRESS=relay-trusted` to the app. In relay mode without that attestation, the app does not register any identity operation, every protected operation answers 401, and readiness reports `identity: unavailable (relay client address not configured)`. Integrated mode passes `AEGIS_CLIENT_ADDRESS=peer`. An unknown or missing value with identity enabled refuses start-up.
- **Upgrade.** `aegisctl update` on a relay installation without CIDRs completes the update and prints how to add them (`aegisctl configure --relay-trusted-cidrs …`). Identity stays unavailable until they are added.
- **Recovery independence.** Host recovery (D9) does not use Caddy, the operator proxy or the client address. While relay identity is unavailable, an operator recovers credentials on the host and repairs the relay configuration with `aegisctl configure --relay-trusted-cidrs`, which validates as above. The web path stays refused until the attestation is valid (P-9 R1).
- DRF's `NUM_PROXIES = 1` stays for the option C meta limiter only (integrated mode).

- **I3b as implemented (DEV-050, COORD-20261221-PO-010, DEC-029; internal profile only).** `identity.boundary` is the single boundary. The client address is only the `X-Aegis-Client-Ip` value: exactly one canonical IPv4 or IPv6 address (IPv4-mapped IPv6 reduced to IPv4); missing, empty, comma-joined, padded, zone-scoped or unparsable values are refused, `REMOTE_ADDR` and client forwarding headers are never used. Operations that need the address for admission answer 400 `validation-error` without it. Start-up (`apidev.identity_wsgi`, system check `identity.E001`) requires `AEGIS_PROXY_MODE` and the matching attestation (`integrated` + `peer`, or `relay` + `relay-trusted` with valid `AEGIS_RELAY_TRUSTED_CIDRS` in the app's environment too); relay mode without an attestation starts with identity unavailable: the handlers of credential and session operations are not invoked (fixed 503 `identity-unavailable`), `getCurrentSession` answers 401, `deleteSession` still signs out, `getAuthCsrf` and `getSetupState` still answer, and readiness carries `identity: unavailable (relay client address not configured)` without making the service not-ready. Relay CIDR validation and the Caddy `servers` block (`trusted_proxies static …` + `trusted_proxies_strict`) are rendered by the same module and exercised with real Caddy. Host recovery does not import the boundary. Evidence: [i3b](../architecture/wp-004-evidence/i3b/README.md).

- **I3b corrections (DEV-051, COORD-20261221-PO-011, DEC-029 (b)–(e)).** F-057: the address is required independently of the optional policy. Every credential and session operation refuses a request without one valid address also when `AEGIS_ADMIN_SOURCE_CIDRS` is unset: 400 where the draft declares it (setup, sign-in, second factor, `confirmTotpEnrolment`), 403 `source-not-allowed` for `startTotpEnrolment` (the draft declares no 400) and 401 for `getCurrentSession` (revision 5), without session data, activity, event or device change. `boundary.source_allowed` is CIDR membership of an already validated address only. DEC-029 (c)–(e) approved the relay CIDR cross-check in the app (generated from the same validated input as Caddy), degraded identity readiness without failing a healthy service, and the deployment check plus mandatory WSGI start-up validation.
- **Peer verification and N2 guard: proposal for O1 (DEC-029 (a); not implemented, no product setting added).**
  - *Peer identity.* Caddy gets a fixed address on the internal `edge` network (proxy ↔ app) in the Compose bundle (`ipv4_address`, and `ipv6_address` where the IPv6 overlay is enabled). Today the bundle declares an `edge` subnet only in the IPv6 overlay (`AEGIS_IPV6_EDGE`); the proposal adds an explicit IPv4 `ipam` subnet for `edge`, chosen and validated by the installer, so that the address is stable across restarts. The app receives that one address (not a range, not the network) as `AEGIS_PROXY_PEER` from `aegisctl`, generated from the same validated configuration as the Caddyfile. The boundary compares `REMOTE_ADDR` with it before reading `X-Aegis-Client-Ip`; a mismatch is refused fail closed (503 `identity-unavailable` on credential and session operations, readiness `degraded: unexpected proxy peer`) and never substitutes the peer for the client. Start-up refuses a peer outside the declared `edge` subnet. Alternatives considered: a Unix socket between Caddy and gunicorn (stronger, but a shared volume and a changed health path) and an mTLS hop Caddy → app (heavier; certificates to rotate); both stay open for PO choice.
  - *N2 guard.* Peer verification cannot see a genuine Caddy that omits the overwrite. So `aegisctl` (install, `configure`, update and `doctor`) runs `caddy adapt` on the effective Caddyfile in the pinned Caddy image and refuses unless every route to the app carries `header_up X-Aegis-Client-Ip {client_ip}` and no other `X-Aegis-Client-Ip` directive; relay mode additionally requires the rendered `trusted_proxies static <CIDRs>` + `trusted_proxies_strict` to match the validated input. A live probe after start sends a forged `X-Aegis-Client-Ip` through Caddy and requires the app to record the probe's real address (the N2 case of the I3b fixture, inverted into a gate). Regressions: a Caddyfile without the overwrite, with an extra `header_up X-Aegis-Client-Ip` and with a missing `trusted_proxies_strict` must each be refused.

### D8. Administrator source-address policy

`AEGIS_ADMIN_SOURCE_CIDRS` is optional (DR-6). Configured values are validated fail closed. If set, a request from outside it gets 403 `source-not-allowed` before admission and verification. This applies to setup, sign-in, second-factor steps, recovery redemption and every operation that needs the administrator capability, on every request. When it is unset, readiness reports it explicitly. Host recovery (D9) is not subject to it, because it does not use the web path. The policy is repaired only by `aegisctl configure --admin-source-cidrs`, which validates the change and refuses `0.0.0.0/0`, `::/0` and an empty value when the policy is enabled. No bypass exists on the web path (P-9 R2).

- **I3b as implemented (DEV-050).** `AEGIS_ADMIN_SOURCE_CIDRS` unset: no policy, readiness reports `unset`; set: non-empty, valid networks (host bits zero), never `0.0.0.0/0` or `::/0`, at most 64 entries, otherwise start-up is refused. With the policy, an address outside it (or an unknown address) gets 403 `source-not-allowed` after CSRF and body validation and before admission and any credential read, on `verifySetupToken`, `completeSetup`, `createSession`, `verifySessionSecondFactor`, `startTotpEnrolment` and `confirmTotpEnrolment`; a live session used from outside gets 401 on `getCurrentSession` (revision 5 declares no 403) and is not revoked; sign-out is never refused. Refused requests take no admission slot, write no event and touch no context or code.

### D9. Revocation and emergency recovery

- **Revocation** deletes the registry row and the Django session row in one transaction. The next request gets 401. Triggers:
  - sign-out and sign out everywhere;
  - administrator revocation;
  - password change (other sessions);
  - MFA reset, account deactivation and host recovery (all sessions).
- **Host emergency recovery (r3), in the first operator-facing slice.** Recovery completes **on the trusted host**. No browser route, proxy, client address, admin source policy or admission is involved. Host access is the authority (TB-8).
  - `aegisctl identity recover <username>` (or `--new-admin`) runs the app image's management command as a one-off container (`docker compose run --rm`) on the private database network, attached to the operator's terminal.
  - It reads the new password twice with echo off. The password is never in argv, environment, shell history, logs, telemetry or events.
  - It shows a new TOTP secret and URI once and requires one current code from it.
  - It generates 10 new recovery codes and shows them once.
  - Then it commits **one transaction**: `SELECT … FOR UPDATE` on the account; replace the password hash, the sealed TOTP secret (current key) and the recovery-code digests; clear `needs_reenrolment`; increment `credential_version`; delete every session and pending second-factor context of the account; record `host-recovery-completed` with the number of sessions revoked.
  - **Revocation point:** the commit. Sessions are revoked at the moment the new credentials become valid, never earlier and never separately.
  - **If recovery cannot complete** (password mismatch or too short, code not verified, database error, interrupted terminal), the transaction is not committed. Password, TOTP, recovery codes and sessions all stay unchanged. The command prints `outcome: not changed (<reason>)` and records `host-recovery-aborted` with the reason class only (P-9 R5). Re-running it is safe.
  - **In-flight sign-ins.** Session creation re-reads `credential_version` under `FOR SHARE` in the transaction that inserts the session, and refuses if it changed since verification. A sign-in that verified the old credentials before the commit cannot create a session after it (P-9 R6).
  - **Key ring unavailable.** TOTP verification fails closed (503 `identity-unavailable`, with no password-only fallback). The operator either restores the backed-up key ring (`aegisctl restore` keeps ring and database together) or runs `aegisctl identity keyring reset`. That creates a new ring, marks every account `needs_reenrolment` (sealed secrets cleared), revokes every session in one transaction and records an event. Each account is then re-enrolled with `aegisctl identity recover` (P-9 R4).
  - The browser recovery grant of r2 (`identity_recoverygrant`, `/recover`, `redeemRecoveryGrant`) is **removed**. It needed the web path, which is exactly what can be unavailable in relay mode (D7) or refused by the source policy (D8). Self-service for a lost authenticator remains through recovery codes in the browser (D4).
  - The flow depends on no identity provider. WP-055 must keep it available whatever SSO configuration exists.
  - **I3a implementation (DEV-047, COORD-20261221-PO-006).** Internal and development-only: `identity.recovery` (service) and `python -m identity.recover <username> [--new-admin]` (terminal command; refuses without a terminal), in the internal package with the real K1 ring and PostgreSQL. The transaction is as described above, plus: the account lock rechecks `credential_version` read before the prompts (`account-changed`); `--new-admin` requires completed enrolment and no *usable* account (active, not `needs_reenrolment`, with an active TOTP device), rechecked under the enrolment-row lock; all TOTP devices, including a pending re-enrolment device, are replaced by one active device whose `last_step` is the confirmation step (no replay); Django session rows are deleted with the registry rows. Abort reasons are a fixed set of 15 classes. Not built: the `aegisctl` wrapper and container (O1), key ring reset, policy repair. The internal command prints `outcome: changed (sessions revoked: N)`; operator wording follows with O1. Evidence: [i3a](../architecture/wp-004-evidence/i3a/README.md).
  - **I3a corrections (DEV-048, COORD-20261221-PO-007).** (F-052) Passwords are read with `termios`: echo off, read back, and refusal before the prompt and before any read (`echo-unavailable`) if echo cannot be disabled; no `getpass` fallback. (F-053) A failure before `COMMIT` is a known rollback; a failure or interruption after the last write is an unknown result (`RecoveryUncertainError`), which `recovery.reconcile` resolves on a new connection from `credential_version` and the completion event. Output follows design §8: `outcome: recovered; sessions revoked at commit: N` only on known success, `outcome: not changed (<reason>)` on known rollback, and `outcome: unknown (…)` with `--check <version>` and no aborted event otherwise. Ctrl-C during the commit is held until the outcome is known; the commit runs with `lock_timeout` 10 s. (F-054) TOTP re-enrolment start and confirmation take `FOR SHARE` on the account and require the session to be current, so they serialise with recovery. Evidence: [i3a/corrections](../architecture/wp-004-evidence/i3a/corrections/README.md).
  - **I3a corrections 2 (DEV-049, COORD-20261221-PO-008, DEC-029).** (F-053) Each recovery attempt has an opaque, non-secret reference (`hr1-` + 32 hex) stored in the `request_id` of its own completion or aborted event; the event target keeps its format, so earlier events stay readable. The commit records its transaction id (`pg_current_xact_id()`) before writing. `recovery.reconcile` asks `pg_xact_status` on a new connection (commit log, not a snapshot) and waits at most 30 s for the transaction to settle: recovered only with the committed transaction and this attempt's completion event (`superseded` if the credentials changed again since), not changed only for a settled rollback, otherwise unknown. `--check <attempt>.<xid>.<version>` is read-only. Exit codes: 0 recovered, 1 not changed, 2 usage, 3 unknown, 4 recovered then changed again. No new schema. (F-055) Lock order is account first everywhere: the second-factor step locks the account `FOR NO KEY UPDATE` (covering its `failed_streak` write) before the TOTP device or recovery-code rows; recovery takes `FOR UPDATE` and re-enrolment `FOR SHARE` first as well; admission stays outside the credential transaction. Evidence: [i3a/corrections-2](../architecture/wp-004-evidence/i3a/corrections-2/README.md).
  - Probe P-9 ([host-recovery.py](../architecture/wp-004-evidence/probes/host-recovery.py)) verifies this design with PostgreSQL and a pseudo-terminal (R1 to R7). Sealing in P-9 is a stand-in; K1 is P-7/P-10.

### D10. Interim security events

`identity_securityevent` records the following, and never passwords, codes, tokens, secrets or user-agent strings:

- actor (account UUID or `host`);
- action code (bounded enumeration);
- target;
- outcome;
- client address;
- request ID;
- time.

Retention is 90 days, deleted opportunistically like the counters. I3a (DEV-047) adds the action codes `host-recovery-completed` (actor `host`, target `<account id>:sessions=<n>`) and `host-recovery-aborted` (target = the bounded reason class only) to the enumeration through `identity.0003`. WP-006 (ADM-019) owns the durable audit store and migrates or replaces this table (DR-7).

### D11. API contract revision 6 (draft scope)

The operations, bodies, problems and compatibility and parity plan are in the design's section 6. Nothing is registered or locked before PO review. r3: the additive YAML draft ([aegis-api-v1.rev6-draft.yaml](../architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml), DR-15) adds 9 operations and leaves every revision 5 element unchanged, including the CSRF policy keys (one key added: `token_source_pre_auth`). It contains no recovery operation (D9). Revision 5 stays authoritative until the PO locks revision 6 with O1.

## Migrations (F-047; verified by probe P-6)

- **Django's plan for the proposed `INSTALLED_APPS`.** The steps are `contenttypes.0001`, `contenttypes.0002`, `auth.0001`–`auth.0012`, `identity.0001_initial` and `sessions.0001_initial`, 16 migrations in total.
  - `identity.0001` declares no dependencies, because it uses `AbstractBaseUser` without `PermissionsMixin`.
  - `auth.0001_initial` is swappable. With `AUTH_USER_MODEL = identity.Account` it creates no `auth_user` table. The tables are `auth_group`, `auth_group_permissions`, `auth_permission`, `django_content_type`, `django_migrations`, `django_session` and the `identity_*` tables.
  - r1's written "auth before identity" order was not a graph dependency and is withdrawn.
- **The custom model must ship in the first release that installs `django.contrib.auth`.** Django does not support switching `AUTH_USER_MODEL` after its tables exist, and `check_consistent_history` would not flag it, because only declared dependencies are checked.
- **Release manifest.**
  - `aegis.ops.state.artifact_migrations()` lists every migration file on disk, including Django's contrib migrations. The first identity release's `release_manifest.json` therefore names all 16, and marks all 16 `expand_safe`: they only create tables, indexes and constraints. Their file hashes belong to the pinned Django release.
  - A Django update that adds a contrib migration needs a manifest update and an expand-safe classification in the same change. The release gate already refuses a mismatch.
  - Ownership: the contrib migrations come from Django, and their classification and manifest entries are DEV's. `identity.*` migrations are DEV's.
- **Principals.** Migrating as `aegis_migrator` with the db-init default privileges leaves every new table owned by `aegis_migrator` in schema `aegis`. `aegis_app` has SELECT, INSERT, UPDATE and DELETE, and nothing else (no TRUNCATE, REFERENCES or TRIGGER). No tables are created outside `aegis`.
- **Install, upgrade and restore** (P-6):
  - a fresh install applies the plan;
  - the current baseline (only `aegis.ops`, no `django_migrations` table) upgrades to the full plan;
  - `pg_dump`/`pg_restore` of the upgraded schema restores the same applied set and privileges.

  Deployment-suite coverage is in the design's section 9.
- **I2 (DEV-045): 17 migrations.** `identity.0002_sessions_mfa_admission` adds `identity_totpdevice`, `identity_recoverycode`, `identity_pendingsecondfactor`, `identity_sessionrecord`, `identity_admissioncounter` and `identity_admissionbudget` (11 check constraints, 5 unique constraints of which two are partial, and a unique session-key digest column), and replaces the event-action check constraint with the larger I2 set. It only creates tables and constraints and widens an enumeration, so it is expand-safe. It is a second migration rather than a change of the accepted `identity.0001`, whose file hash is unchanged; the PO kept both migrations (DEC-029 on DEV-045 (c)), so the planned first identity release lists 17 names; the actual plan is revalidated at integration. DEV-046 changes no migration. Verified by `identity_tests/migrations-pg.sh` (35 checks): plan and manifest (17), fresh, baseline → I1 → I2 upgrade, reversal of `0002` to the I1 state and re-application with data kept, ownership and privileges, the admission statements as `aegis_app`, dump and restore.

- **I3a (DEV-047): 18 migrations; shape approved in DEC-029 (2026-12-21).** `identity.0003_host_recovery_events` re-creates the check constraint `identity_event_action_bounded` with the two D10 host-recovery actions. No table or column; expand-safe. It reverses while no host-recovery event exists; afterwards PostgreSQL refuses the narrower constraint (as for `0002`), and the PO decided to keep the expanded schema and fix forward, never discarding audit rows. DEV-048 shows the refused downgrade with both event types leaving the schema and every event row unchanged, and identical events, account and allowed actions after dump and restore (`migrations-pg.sh`, 50 checks). Verified by `migrations-pg.sh` (40 checks; now needs `K1_ENV`): plan 18, upgrade I2 → I3a, reversal refusing the new action, re-application with events kept, recovery committed as `aegis_app` with a real ring, dump and restore.

## Rollback considerations

- **Before release.** The user-model choice can be changed freely while no release ships `django.contrib.auth`. After that it is fixed.
- **Image rollback after the identity migrations.** The previous release's manifest does not name them, so the ADR-033 gate refuses the previous image on the migrated database. The documented path is the pre-update backup plus the previous images, which loses identities created since the backup.
- **Feature rollback without schema rollback.** A release without the identity operations leaves the tables unused, and every protected operation answers 401.
- **Loss of the identity key ring (K1).** TOTP secrets and recovery-code digests become unusable, and verification fails closed. The operator runs `aegisctl identity keyring reset` and then D9 host recovery for each account. The key ring is part of the host backup set (DEC-031/034). It is never inside the database dump, and it is restored together with the dump taken at the same time: a pre-rotation dump with a later ring fails closed (P-10).
- **Relay without stable proxy addresses.** The fallback is attaching the operator proxy container to `edge` (WP-002 design section 7).

## Consequences

- New runtime dependency under K1 (`cryptography`, with bundled OpenSSL): approved by the human owner on 2026-12-21 subject to C-15i, DEC-056 and SEC-009 per image; not yet in the product lock.
- New deployment-suite sections in both proxy modes, with new numbers that do not collide with existing sections (design section 9).
- `aegisctl` gains `enrol`, `identity recover`, `configure --relay-trusted-cidrs` and validation of both CIDR settings.
- RSK-023 stays High until the first operator-facing slice's evidence is reviewed.
