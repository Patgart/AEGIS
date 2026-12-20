# ADR-034 — Local identity: enrolment, sessions, MFA, recovery and source-address policy

| Field | Value |
|---|---|
| Status | **Draft for PO review** (WP-004 design discovery, [COORD-20261220-PO-008](../../project/AGENT_COORDINATION.md#coord-20261220-po-008--wp-004-identity-design-assignment)). Not approved. No production authentication or protected route is implemented. |
| Author / date | DEV, 2026-12-20 |
| Decision gate | DEC-029 (UI sessions, API tokens, enrolment and MFA recovery). The ADR number is proposed; the PO registers it in DECISION_LOG.md section 4. |
| Requirements | ADM-001, ADM-002, ADM-020, SEC-007, NFR-001; risk RSK-023 |
| Builds on | ADR-014 (same-origin boundary, `__Host-aegis_session`, CSRF, `AEGIS-Session` 401 challenge), ADR-033 (Caddy as the only path to the app, integrated and relay modes, controlled migrations), ADR-005 (database principals), ADR-017 (application-level credential encryption, WP-006) |
| Companion design | [WP-004 identity design](../architecture/WP-004-identity-design.md): threat model, trust boundaries, acceptance matrix, slices, evidence plan and exact commands |
| Probe evidence | [wp-004-evidence](../architecture/wp-004-evidence/README.md) (disposable; synthetic data) |

## Context

AEGIS has no identity yet. The WP-003 baseline serves `getApiMeta`, the shell, `livez` and `readyz`; ADR-014 fixes the cookie, CSRF and 401 contract that protected operations will use, and `aegis.api.boundary` ships the boundary steps unregistered. WP-004 must add the first account without a default password or an unauthenticated setup race (NFR-001, VISION section 7), local accounts with TOTP and an emergency local administrator independent of SSO (ADM-002), and source-address restriction plus login throttling that hold in both proxy modes (ADM-020).

Facts from the existing system that constrain the design:

1. The app's only peer is the AEGIS Caddy proxy (TB-2). Caddy discards client forwarding headers. In integrated mode the client address Caddy sees is the real client. In relay mode every request arrives from the operator proxy, so today the app sees one address for all users (WP-002 design section 3.1; reproduced by probe control C2/C3).
2. The app runs several gunicorn workers (default 2). Anything kept in worker memory, such as DRF's locmem throttle history, is per worker (F-042/F-043). Login throttling therefore cannot use the process-local cache.
3. Schema changes run only in the one-shot migration job as `aegis_migrator`; the app principal `aegis_app` has DML on schema `aegis` only (ADR-005, `db-init/10-aegis-roles.sh`). Rolling back images never reverses a migration (ADR-033).
4. The host operator is trusted (TB-8): they run `aegisctl`, hold backups, and can start one-shot containers. No Docker socket reaches any AEGIS container.
5. The API contract revision 5 is locked (digest `9040bd78f1bb…`). It declares only `GET /api/v1/session` for identity. Sign-in, setup and MFA operations need a contract revision.

## Decisions proposed

### D1. Enrolment: host-issued one-time token, atomic completion

- `aegisctl enrol` runs a one-shot command in the app image (`docker compose run --rm --no-deps app python -m aegis.identity.enrol issue`, database principal `aegis_app`). It creates a 256-bit random token, stores only its SHA-256 digest with an expiry (default 24 h, allowed 1–72 h) and prints the token once to the host terminal. It never appears in container logs, command-line arguments or the database. Issuing again replaces the earlier digest. Once enrolment has completed, issuing refuses.
- The browser wizard (`/setup`) asks for the token, then the administrator's username, display name and password, then TOTP enrolment, then shows the recovery codes once. The token is checked at the first step without consuming it, which binds a short-lived (15 min) server-side setup context to the token digest.
- Completion is a single transaction: verify that the token digest is still present and unexpired, insert the singleton `enrolment_completion` row (primary key on a constant `true`), delete the token, create the account, TOTP device and recovery-code digests, then issue the authenticated session. Concurrent completions with the same token: exactly one commits. Later ones see either the unique violation or the deleted token and get the same generic refusal. Probe: 20 rounds × 16 concurrent completions on PostgreSQL 18.7 produced exactly one administrator each time. A check-then-insert control created 16.
- After completion, every setup operation answers 404 `not-found`, as an unregistered route does.

Alternatives: **E2** first visitor becomes administrator (rejected: the unauthenticated race NFR-001 forbids); **E3** CLI-only account creation by the operator (meets security, but not ADM-001's browser wizard; kept as the break-glass path in D9); **E4** token written to the container log at first start (rejected: logs are collected and retained); **E5** token stored by the installer in installer-owned schema `aegis_ops` (written by `aegis_bootstrap`, read-only for the app). E5 keeps issuance outside the app principal but needs installer-managed schema changes outside Django migrations, and the app would still need its own completion record. E5 is a fallback if the PO wants issuance separated from the app principal.

### D2. Accounts: custom user model from the first migration

`AUTH_USER_MODEL = "identity.Account"`, UUID primary key (the contract's `Principal.id` is a UUID), case-insensitively unique username, display name, no email requirement, `is_active`. `django.contrib.contenttypes`, `django.contrib.auth` and `django.contrib.sessions` join `INSTALLED_APPS`. Django fixes the user model at the first `auth` migration, so this choice cannot be changed later without a data migration (decision request DR-10). Until WP-005, every local account holds the single built-in administrator capability. WP-005 replaces that capability check with RBAC.

### D3. Passwords

- Hasher **P1** (proposed): Django's default PBKDF2-SHA256 at the iteration count of the pinned Django release (no new dependency). **P2**: Argon2id through `argon2-cffi` 25.1.0 (memory-hard, adds a native dependency). Django can rehash on next sign-in, so P1 → P2 later is a non-breaking change.
- Policy: minimum 12 characters (all accounts also need TOTP; NIST SP 800-63B allows a shorter minimum with MFA, so 12 keeps a margin), maximum 256 characters to bound hashing cost, Django's common-password and similarity validators, no composition rules and no periodic expiry. ADM-002's configurable policies (minimum length 12–64, idle and absolute session limits within the bounds in D5) arrive in slice S2.

### D4. TOTP MFA, mandatory for every interactive local account

- RFC 6238 with HMAC-SHA-1, 6 digits and a 30 s step, for compatibility with common authenticator apps. Accept the current step and one step either side. Compare in constant time. Store the last accepted step per device and refuse any step at or below it (replay), under `SELECT … FOR UPDATE`. Allow at most 5 code attempts per password-verified sign-in context.
- Implementation **M1** (proposed): about 30 lines over `hmac`/`struct` from the standard library. The probe reproduces all RFC 4226 and RFC 6238 test vectors and the window and replay rule. **M2** `django-otp` 1.8.1 brings its own device models and key storage, which conflict with D4's secret protection. **M3** `pyotp` 2.12.5 is an extra dependency for the same few lines.
- Secret protection (decision request DR-2): **K1** (proposed) AES-256-GCM with a dedicated key file mounted like the existing secrets (`AEGIS_IDENTITY_KEY_FILE`, generated by the installer, backed up separately), with a key identifier stored per secret so that ADR-017/WP-006 can rewrap. Needs `cryptography` (51.0.1) as a new runtime dependency. **K2** derive the key from `SECRET_KEY` with HKDF: no new file, but rotating `SECRET_KEY` would then invalidate every MFA device. **K3** store plaintext secrets in the database: backups would then carry usable MFA secrets (rejected).
- Enrolment display (decision request DR-9): S1 shows the base32 secret and the `otpauth://` URI. A QR code needs either a frontend package or a server-side renderer such as `segno`.

### D5. Sessions

- Server-side Django database sessions (`django.contrib.sessions.backends.db`) in cookie `__Host-aegis_session` (Secure, HttpOnly, SameSite=Lax, Path=/, no Domain; ADR-014). App containers stay stateless (ADR-028).
- States: `password-verified` (5 min, can only submit a TOTP or recovery code) and `authenticated`. The session key rotates at the password step, at MFA completion, on privilege change and on password change. Django's `login()` also rotates the CSRF token.
- Expiry: idle 30 min (S2 makes it configurable from 5 to 240 min), absolute 12 h (configurable from 1 to 24 h). `last_seen` is written at most once a minute.
- Registry table `identity_session` (account, digest of the session key, created, last seen, authentication level, client address, coarse user-agent class) so that sessions can be listed and revoked. **S-alt** signed cookie sessions are rejected because the server could not revoke them.
- CSRF follows ADR-014 unchanged. Sign-in also needs a token before any session exists (login CSRF): contract revision 6 adds an anonymous `GET /api/v1/auth/csrf` (DR-5).
- API tokens and service accounts are WP-005 (ADM-005). Nothing here declares a bearer scheme.

### D6. Login throttling in PostgreSQL

- Counters live in one table keyed by `(kind, key_digest, window_start)` and are incremented with `INSERT … ON CONFLICT … DO UPDATE … RETURNING`. They are shared by all workers and app replicas. Kinds: account (HMAC of the normalised username, whether or not the account exists) and client address (from D7).
- Proposed limits: 10 failed password or MFA attempts per account in 15 min, then the account is refused for the rest of the window; 30 failures per client address in 15 min. A refusal is 429 `too-many-attempts` with `Retry-After`, the same for existing and unknown accounts. Success resets the account counter. There is no permanent lockout, which an attacker could use to lock the administrator out (recovery is D9).
- Alternatives: DRF/Django cache throttles (rejected: worker-local, F-042); `django-axes` 9.1.1 (an extra dependency with its own address resolution, which would bypass D7); Valkey counters (no broker before WP-008).

### D7. One client address, set by Caddy

- Caddy sets `X-Aegis-Client-Ip: {client_ip}` on every proxied request (`header_up` replaces any client-supplied value). The app reads the client address only through one function that reads this header. The app trusts it because its only peer is Caddy (TB-2). This header, not `X-Forwarded-For`, keys login throttling, the admin source policy and the session registry.
- Integrated mode: no `trusted_proxies`, so `{client_ip}` is the TCP peer. Probe I1/I2: spoofed `X-Forwarded-For`, `X-Aegis-Client-Ip` and `Forwarded` have no effect.
- Relay mode: `servers { trusted_proxies static <AEGIS_RELAY_TRUSTED_CIDRS>; trusted_proxies_strict }`. Mutual TLS still admits only the operator proxy. Strict right-to-left parsing takes the first untrusted address, which is the client the operator proxy appended. Probe R1–R6: correct client in every case. A holder of the operator client certificate connecting from outside the trusted CIDRs is keyed on its own address. Control C1 shows that without `trusted_proxies_strict` the left-most, client-supplied value wins. That setting is therefore mandatory.
- The installer refuses relay mode without `AEGIS_RELAY_TRUSTED_CIDRS` once WP-004 ships (DR-6), and refuses `0.0.0.0/0`, `::/0` and any CIDR broader than /16 for IPv4 or /48 for IPv6. Without it, every user would share one throttle key, and an attacker could lock everyone out (controls C2/C3).
- DRF's `NUM_PROXIES = 1` stays for the option C meta limiter. It is active only in integrated mode, where `X-Forwarded-For` holds the single value Caddy wrote, so nothing changes for ADR-014 option C.

### D8. Administrator source-address policy

`AEGIS_ADMIN_SOURCE_CIDRS` (installer configuration, comma-separated IPv4/IPv6 CIDRs, IPv4-mapped IPv6 normalised). If set, a request whose client address (D7) is outside it is refused with 403 `source-not-allowed` before any credential check, for: every setup operation, sign-in and MFA steps, and every operation that needs the administrator capability. The check runs on every request, not only at sign-in. An invalid value refuses start-up. Unset means unrestricted, and readiness reports it as informational (DR-6 asks whether to make it mandatory instead). The host-side recovery path (D9) is not subject to it.

### D9. Revocation and recovery

- Revocation deletes the registry row and the Django session row in one transaction. The next request with that cookie gets 401 with the `AEGIS-Session` challenge (database lookup on every request, no cache). Triggers: sign-out, sign out everywhere, an administrator revoking another account's sessions, password change (other sessions), MFA reset and account deactivation (all sessions).
- Recovery codes: 10 single-use codes of 12 base32 characters (60 bits each), stored as SHA-256 digests and shown once. They are consumed under a row lock. A recovery-code sign-in yields a restricted session that must enrol a new TOTP device, after which the old device and the remaining codes are replaced.
- Emergency local administrator: `aegisctl identity recover <username>` (or `--new-admin`), run on the host, issues a one-time recovery token exactly like D1 (TTL 1 h). It revokes all sessions of that account immediately. The browser then sets a new password and enrols a new TOTP device. This path does not depend on any identity provider. WP-055 must keep it available whatever SSO configuration exists. That is an acceptance condition carried forward.

### D10. Security events before WP-006

Slice S1 writes bounded security events (enrolment, sign-in success and failure class, MFA, recovery, revocation, policy refusal) to an `identity_security_event` table and the application log: actor, action code, target, outcome, client address, request ID and time. Passwords, codes, tokens and secrets are never recorded. WP-006 (ADM-019) adopts this table or migrates it into the audit store (DR-7).

### D11. API contract revision 6

Contract revision 6 adds only these operations (all `Cache-Control: no-store`, CSRF on unsafe methods): `getAuthCsrf`, `getSetupState`, `verifySetupToken`, `completeSetup`, `createSession` (password step), `verifySessionMfa`, `recoverSessionMfa`, `deleteSession` (sign out), `deleteOtherSessions`, `listSessions`, `revokeSession`, `startMfaEnrolment` and `confirmMfaEnrolment`. It also adds the problem codes `too-many-attempts`, `source-not-allowed` and `setup-unavailable`. `getCurrentSession` is unchanged. Revision 6 is proposed in S1 and locked by the PO before any of these operations is registered (DR-5).

## Migrations

All migrations are additive and run in the migration job as `aegis_migrator`. The existing default privileges give `aegis_app` DML on the new tables. The new tables are contenttypes, auth (WP-005 decides whether groups and permissions are used), sessions, and identity: `account`, `totp_device`, `recovery_code`, `enrolment_token`, `enrolment_completion`, `identity_session`, `login_counter`, `identity_security_event`. Each is listed in `release_manifest.json` as expand-safe. Expired sessions and counters are deleted opportunistically at sign-in until WP-008 provides a scheduler (`clearsessions`).

## Rollback considerations

- Before the first release containing D2, the user-model choice is reversible by editing migrations. After it, it is fixed (DR-10).
- Image rollback after the WP-004 migrations: the previous release does not know them, so the ADR-033 release gate refuses to start the previous image on the migrated database. The documented path is the pre-update backup plus the previous images (ADR-033 section 5), which loses identities created since the backup.
- Feature rollback without schema rollback: the setup and auth operations are registered only when the release includes them. A release that removes them leaves the tables unused, and every protected operation answers 401.
- Losing the identity key file (K1) makes every MFA secret unusable. Recovery is D9 for each account. The key file is therefore part of the host backup procedure (DEC-031/034).
- If relay operators cannot provide stable source CIDRs for their proxy, the fallback is to attach their proxy container to `edge` (WP-002 design section 7), with the coupling noted there.

## Consequences

- New runtime dependency only under K1 (`cryptography`), subject to DEC-056 and SEC-009 per image.
- The deployment suite gains identity sections in both proxy modes (evidence plan in the companion design).
- `aegisctl` gains `enrol` and `identity recover`, and validates `AEGIS_RELAY_TRUSTED_CIDRS` and `AEGIS_ADMIN_SOURCE_CIDRS`.
- RSK-023 stays High until S1–S3 evidence is reviewed.
