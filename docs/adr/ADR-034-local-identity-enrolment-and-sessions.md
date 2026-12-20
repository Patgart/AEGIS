# ADR-034 — Local identity: enrolment, sessions, MFA, recovery and source-address policy

| Field | Value |
|---|---|
| Status | **Proposed, revision 2** (design corrections under [COORD-20261220-PO-009](../../project/AGENT_COORDINATION.md#coord-20261220-po-009--wp-004-identity-design-corrections)). Registered as Proposed by the PO (DECISION_LOG.md section 4). Not approved. No production authentication or protected route is implemented. |
| Author / date | DEV, 2026-12-20 |
| Decision gate | DEC-029 (UI sessions, API tokens, enrolment and MFA recovery) |
| Requirements | ADM-001, ADM-002, ADM-020, SEC-007, NFR-001; risk RSK-023 |
| Builds on | ADR-014 (same-origin boundary, `__Host-aegis_session`, CSRF, `AEGIS-Session` 401 challenge), ADR-033 (Caddy as the only path to the app, integrated and relay modes, controlled migrations, release gate), ADR-005 (database principals), ADR-017 (application-level credential encryption, WP-006) |
| Companion design | [WP-004 identity design](../architecture/WP-004-identity-design.md), revision 2: threat model, acceptance and concurrency matrices, slices, contract draft, migration plan, evidence plan |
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
  - *Completion*: refused unless `open`, the version equals the context's version, the digest matches and the token has not expired. In the same transaction it creates the administrator, TOTP device and recovery-code digests, sets `completed` and clears digest and expiry. It then issues the authenticated session.
- **Outcomes.** A superseded context, an expired token, a wrong token, a completed state and a lost race all get the same generic refusal (`setup-unavailable`). Any error after the lock rolls back the whole transaction. Nothing is consumed, and the same token stays valid until it expires or is replaced. After completion every setup operation answers 404.
- **Host generation.** `aegisctl enrol` generates the token on the host (256 bits from the OS CSPRNG) and sends only its SHA-256 digest to a one-shot command in the app image (`docker compose run --rm --no-deps -T app python -m aegis.identity.enrol issue`, digest on stdin, principal `aegis_app`). It prints the token once to the controlling terminal. It refuses when stdout is not a TTY unless `--output-file` names a new file, which it creates with mode 0600. The token is never a command-line argument, environment variable, container input or log line. The printed setup URL (`https://<site>/setup`) carries no secret. The browser sends the token once, in a TLS request body.
- **Evidence.** Probe P-4 ([enrolment-lifecycle.py](../architecture/wp-004-evidence/probes/enrolment-lifecycle.py), PostgreSQL 18.7):
  - 50 randomised concurrent rounds of reissuers and retrying completers passed all invariants.
  - The deterministic interleavings passed: superseded context refused, reissue during completion refused, and a failed completion rolled back.
  - The DEV-040 shape reproduces both anomalies: it accepted a superseded token and left an orphaned valid setup token.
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

  No pin or adoption is proposed in this revision. An adoption proposal goes to the human owner after PO review of this evidence.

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

### D6. Attempt admission before verification (F-045)

- **Admission.** Before any password, TOTP or recovery-code verification, the request must reserve one attempt slot for every key that applies, in one statement per key: `INSERT … ON CONFLICT (kind, key_digest, window_start) DO UPDATE SET attempts = attempts + 1 WHERE attempts < limit RETURNING attempts`. No row returned means refused. The statement's row lock is the only lock, and it is released before any hashing. Therefore at most `limit` verifications can *start* per key and window, whatever the number of workers, processes or in-flight requests.
- **Keys and limits** (15-minute windows aligned with `date_bin`):
  - client address: 30 attempts;
  - account: 10 attempts. The key is the HMAC of the folded username, whether or not the account exists;
  - password-verified context: 5 second-factor attempts. This is a conditional `UPDATE` on the context row (`… WHERE mfa_attempts < 5 AND expires_at > now() RETURNING`).

  The address is checked before the account, and a refusal at any key ends the request.
- **Responses.** Refused admission is 429 `too-many-attempts` with `Retry-After` set to the window's remaining seconds. Unknown and existing accounts get identical status, problem code and body, and the hasher also runs for unknown accounts. A failed verification is 401 `invalid-credentials` with the same body for every cause.
- **Reset.** Only a completed sign-in (both factors) deletes that account's counter row. A password-only success resets nothing. Address counters are never reset early.
- **Availability.** There is no permanent lockout: a refused key recovers when the window ends. The host recovery path (D9) is not subject to admission. Recovery-code redemption is subject to it, so codes cannot be brute-forced.
- **Bounded state.** Rows older than two windows are deleted opportunistically at admission until WP-008 schedules the clean-up. Per window, new address keys beyond a cap (proposed 10,000) share one overflow key with the address limit. New account keys beyond a cap share one overflow key with the account limit. The cap check is a count before insert, so it is approximate under concurrency, bounded by cap plus in-flight requests. IPv6 addresses are keyed by their /64.
- **Evidence.** Probe P-5 ([throttle-admission.py](../architecture/wp-004-evidence/probes/throttle-admission.py)):
  - 64 concurrent attempts from 8 processes started exactly 10 verifications;
  - 100 attempts from one address across 20 accounts started 30, while another address was still admitted;
  - 32 concurrent codes on one context: 5 were checked;
  - reset and retention behaved as specified, and 1,400 distinct addresses produced 1,000 rows plus 1 overflow row with cap 1,000;
  - the naive control (count, verify, record) started 61.
- The public metadata limiter (ADR-014 option C) plays no part in identity.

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
- DRF's `NUM_PROXIES = 1` stays for the option C meta limiter only (integrated mode).

### D8. Administrator source-address policy

`AEGIS_ADMIN_SOURCE_CIDRS` is optional (DR-6). Configured values are validated fail closed. If set, a request from outside it gets 403 `source-not-allowed` before admission and verification. This applies to setup, sign-in, second-factor steps, recovery redemption and every operation that needs the administrator capability, on every request. When it is unset, readiness reports it explicitly. Host recovery is not subject to it.

### D9. Revocation and emergency recovery

- **Revocation** deletes the registry row and the Django session row in one transaction. The next request gets 401. Triggers:
  - sign-out and sign out everywhere;
  - administrator revocation;
  - password change (other sessions);
  - MFA reset, account deactivation and host recovery (all sessions).
- **Host emergency recovery**, in the first operator-facing slice:
  - `aegisctl identity recover <username>`, or `--new-admin`, generates the recovery token on the host like D1 and sends only its digest.
  - Each account has one `identity_recoverygrant` row (version, digest, expiry 1 h). It follows D1's lock-and-version rules: a new grant supersedes the old one, and consumption clears it.
  - Issuing a grant revokes all of the account's sessions in the same transaction.
  - The printed URL `https://<site>/recover` carries no secret. The token is submitted once in a TLS request body. It allows setting a new password and enrolling a new TOTP device, and it replaces the recovery codes.
  - The flow depends on no identity provider. WP-055 must keep it available whatever SSO configuration exists.

### D10. Interim security events

`identity_securityevent` records the following, and never passwords, codes, tokens, secrets or user-agent strings:

- actor (account UUID or `host`);
- action code (bounded enumeration);
- target;
- outcome;
- client address;
- request ID;
- time.

Retention is 90 days, deleted opportunistically like the counters. WP-006 (ADM-019) owns the durable audit store and migrates or replaces this table (DR-7).

### D11. API contract revision 6 (draft scope)

The operations, bodies, problems and compatibility and parity plan are in the design's section 6. Nothing is registered or locked before PO review.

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

## Rollback considerations

- **Before release.** The user-model choice can be changed freely while no release ships `django.contrib.auth`. After that it is fixed.
- **Image rollback after the identity migrations.** The previous release's manifest does not name them, so the ADR-033 gate refuses the previous image on the migrated database. The documented path is the pre-update backup plus the previous images, which loses identities created since the backup.
- **Feature rollback without schema rollback.** A release without the identity operations leaves the tables unused, and every protected operation answers 401.
- **Loss of the identity key ring (K1).** TOTP secrets and recovery-code digests become unusable, and verification fails closed. Each account then needs D9. The key ring is therefore part of the host backup procedure (DEC-031/034) and is backed up separately from database dumps.
- **Relay without stable proxy addresses.** The fallback is attaching the operator proxy container to `edge` (WP-002 design section 7).

## Consequences

- Possible new runtime dependency only under K1 (`cryptography`, with bundled OpenSSL), subject to DEC-056, SEC-009 per image and human authority.
- New deployment-suite sections in both proxy modes, with new numbers that do not collide with existing sections (design section 9).
- `aegisctl` gains `enrol`, `identity recover`, `configure --relay-trusted-cidrs` and validation of both CIDR settings.
- RSK-023 stays High until the first operator-facing slice's evidence is reviewed.
