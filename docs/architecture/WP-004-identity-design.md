# WP-004 — Secure enrolment and local identity: design discovery

| Field | Value |
|---|---|
| Status | **Draft for PO review** under [COORD-20261220-PO-008](../../project/AGENT_COORDINATION.md#coord-20261220-po-008--wp-004-identity-design-assignment). Design only: no production authentication, no protected route, no contract change is implemented. |
| Author / date | DEV, 2026-12-20 |
| Requirements | ADM-001, ADM-002, ADM-020 (AC-ADM-001/002/020), SEC-007 (AC-SEC-007), NFR-001; RSK-023; DEC-029 |
| Decisions | [ADR-034 (draft)](../adr/ADR-034-local-identity-enrolment-and-sessions.md), D1–D11 |
| Baseline | Reviewed WP-003 development baseline: DEV-039 tested `7ff5ac13099bc85539e4aea921e95b9759b12f2ca9898119718fc3651dcacd8e` (ADR-014 boundary, ADR-033 proxy modes) |
| Probe evidence | [wp-004-evidence](wp-004-evidence/README.md) |

## 1. Scope of this document

The PO asked for six deliverables (COORD-20261220-PO-008):

- a draft ADR with alternatives and rollback: [ADR-034](../adr/ADR-034-local-identity-enrolment-and-sessions.md);
- a threat model and trust boundaries (sections 2 and 3);
- a traceable acceptance matrix (section 4);
- migrations, operator procedures and dependencies (sections 5 to 7);
- staged slices with acceptance criteria and an evidence plan (sections 8 and 9);
- exact commands for clean enrolment, concurrent enrolment, MFA recovery, session revocation and trusted-proxy source address handling (section 9).

Every command in section 9 that names a file under `backend/tests/identity/`, `deploy/tests/identity-client.py` or a deployment-suite section 40 or 41 is **planned**: the file or section does not exist yet. Only the three probes in section 10 were run.

## 2. Trust boundaries (additions to [trust-boundaries.md](trust-boundaries.md))

| # | Boundary | Crossing | WP-004 controls |
|---|---|---|---|
| TB-1 | Browser → Caddy | HTTPS | Unchanged. In relay mode, browser → operator proxy → Caddy (mTLS, operator client CA). |
| TB-2 | Caddy → app | HTTP on `edge` | The app trusts exactly one client-address header, `X-Aegis-Client-Ip`, which Caddy always overwrites (D7). In relay mode Caddy derives it from `X-Forwarded-For` only for connections from `AEGIS_RELAY_TRUSTED_CIDRS`, parsing right to left. |
| TB-8 | Host operator → stack | `aegisctl`, one-shot containers | Enrolment and emergency-recovery tokens are created on the host and shown only on the host terminal (D1, D9). Host access is a trusted path and bypasses the admin source policy. |
| TB-10 (new) | Browser session → app | `__Host-aegis_session` cookie, CSRF token | Server-side session, rotation, idle and absolute expiry, registry and revocation (D5, D9). ADR-014 CSRF on every unsafe method, including sign-in (login CSRF, D11). |
| TB-11 (new) | Authenticator → user | TOTP codes typed into the browser | 30 s step, ±1 window, replay refusal, attempt limits (D4, D6). Secrets are encrypted at rest under a key outside the database (DR-2). |
| TB-7 | Keys → processes | Identity key file (K1) | Mounted read-only like the other secrets. Never in the image, database or logs. Backed up separately (DEC-031/034). |

## 3. Threat model

Assets: the first administrator account, session cookies, TOTP secrets, recovery codes, enrolment and recovery tokens, password hashes, the client address that policy and throttling rely on, and security events.

| ID | Threat (STRIDE) | Where | Control (ADR-034) | Verified by (section 4) |
|---|---|---|---|---|
| T-01 | Attacker completes setup before the operator (S/E) | `/setup` on a fresh install | Host-issued token; nothing is possible without it (D1) | AC-01, AC-02 |
| T-02 | Two completions race; two administrators or a half-created one (T/E) | Setup completion | Singleton completion row, token delete and account creation in one transaction (D1); probe P-1 | AC-03 |
| T-03 | Token leaks (logs, process list, shell history, database dump) (I) | Host, container logs, DB | Printed once to the terminal, never logged, never an argument; only a SHA-256 digest is stored; TTL; replaced on reissue | AC-04 |
| T-04 | Setup reopened after enrolment (E) | Setup routes | Completion row; setup answers 404; issuance refuses | AC-05 |
| T-05 | Online password guessing or credential stuffing (S) | Sign-in | PostgreSQL counters per account and per client address, shared by all workers; generic responses; no permanent lockout (D6) | AC-10, AC-11 |
| T-06 | Account enumeration through responses or timing (I) | Sign-in, throttling | Same status and problem code for unknown and existing accounts; Django runs the hasher for unknown users too; throttle keyed on the username digest whether or not the account exists | AC-12 |
| T-07 | TOTP brute force or code replay (S) | MFA step | 5 attempts per password-verified context, account counter, last-step replay refusal under row lock (D4); probe P-3 | AC-13, AC-14 |
| T-08 | Session fixation, theft or reuse after sign-out (S/E) | Session cookie | `__Host-` cookie, HttpOnly, Secure, SameSite=Lax; rotation at each step; server-side delete on sign-out; idle and absolute expiry (D5) | AC-20 to AC-23 |
| T-09 | CSRF, including login CSRF (T) | Unsafe methods | ADR-014 strict Origin/Referer and header token; anonymous CSRF token for sign-in (D5, D11) | AC-24 |
| T-10 | Revoked session still accepted (E) | Every request | Database lookup per request; revocation deletes both rows in one transaction (D9) | AC-25, AC-26 |
| T-11 | Spoofed client address bypasses source policy or throttling (S/E) | TB-2 | Single Caddy-written header; strict right-to-left relay parsing from trusted CIDRs only (D7); probe P-2 | AC-30 to AC-34 |
| T-12 | All relay users share one address, so one attacker locks out everyone (D) | Relay mode | Relay requires `AEGIS_RELAY_TRUSTED_CIDRS` (D7, DR-6); probe controls C2/C3 show the hazard | AC-33 |
| T-13 | Lost authenticator or administrator lock-out (D) | Recovery | Recovery codes; host-side emergency recovery independent of SSO (D9) | AC-40 to AC-43 |
| T-14 | Recovery path abused to take over an account (E) | Recovery codes, host recovery | Codes are single use, stored as digests and force TOTP re-enrolment. Host recovery requires host access, revokes all sessions and records an event | AC-41, AC-43 |
| T-15 | MFA secrets exposed through a database backup (I) | DB, backups | AES-GCM with a key outside the database (K1, DR-2) | AC-15 |
| T-16 | Secrets or codes written to logs or events (I) | Logs, event table | Bounded event codes; tests scan logs for synthetic secrets (D10) | AC-50 |
| T-17 | Repudiation of administrative identity actions (R) | Events | `identity_security_event` until WP-006 (D10) | AC-51 |
| T-18 | XSS in the wizard steals the session or CSRF token (I/E) | Frontend | HttpOnly session; no HTML injection paths (React escaping); CSP from WP-003 | AC-24, AC-52 |
| T-19 | Clock skew makes TOTP fail or widens its window (D) | Containers use the host clock | Fixed ±1 step; readiness reports host clock unsynchronised if detectable (S4) | AC-14 |

## 4. Acceptance matrix

T = automated test, I = inspection, D = demonstration in the deployment suite. "Command" refers to section 9.

| AC | Requirement / risk | Threat | Statement | Slice | Type | Command |
|---|---|---|---|---|---|---|
| AC-01 | ADM-001, NFR-001 | T-01 | A fresh installation has no account and no default password. Every operation except setup state, meta and health answers 401 or 404. | S1 | T, D | C-1, C-2 |
| AC-02 | ADM-001 | T-01 | Setup cannot advance without a valid, unexpired token. Wrong and expired tokens get the same refusal. | S1 | T | C-1 |
| AC-03 | ADM-001, RSK-023 | T-02 | N ≥ 16 concurrent completions with the same token over 50 rounds give exactly one administrator and one completion row. The naive-control fixture shows that the test detects a race. | S1 | T, D | C-3, C-4 |
| AC-04 | ADM-001 | T-03 | The token appears only on the issuing terminal. It is absent from container logs, `docker inspect` and the database (only the digest is stored). | S1 | T, I | C-2 |
| AC-05 | ADM-001 | T-04 | After completion, setup answers 404 and reissue refuses. A restart does not reopen setup. | S1 | T, D | C-1, C-2 |
| AC-06 | ADM-001 | — | The wizard works end to end in a real browser (pinned Chrome Headless Shell, synthetic operator). | S1 | D | C-2 |
| AC-10 | ADM-020, SEC-007 | T-05 | The 11th failed attempt on one account in 15 min is 429 with `Retry-After`, across 2 workers and across app restarts. | S1 | T, D | C-5 |
| AC-11 | ADM-020 | T-05 | The 31st failure from one client address in 15 min is 429. Another address is unaffected. | S1/S3 | T, D | C-5, C-9 |
| AC-12 | SEC-007 | T-06 | Unknown and existing accounts get the same status, problem code and throttling. | S1 | T | C-5 |
| AC-13 | ADM-002 | T-07 | TOTP codes: current ±1 step accepted; replay, older step, wrong code and a 6th attempt refused. | S1 | T | C-6 |
| AC-14 | ADM-002 | T-07, T-19 | The implementation matches the RFC 4226/6238 vectors. | S1 | T | C-6 |
| AC-15 | ADM-002 | T-15 | TOTP secrets are stored only encrypted. A database dump contains no usable secret. Without the key file, verification fails closed. | S1 | T, I | C-6 |
| AC-20 | ADM-002, SEC-007 | T-08 | The session cookie has the `__Host-` name and Secure, HttpOnly, SameSite=Lax, Path=/ and no Domain. | S1 | T, D | C-7 |
| AC-21 | SEC-007 | T-08 | The session key changes at the password step, at MFA completion and at password change. An old key gets 401. | S1/S2 | T | C-7 |
| AC-22 | ADM-002 | T-08 | Idle and absolute expiry are enforced, tested with a controlled clock. | S2 | T | C-7 |
| AC-23 | SEC-007 | T-08 | A password-verified session cannot call anything except the MFA step. | S1 | T | C-7 |
| AC-24 | SEC-007 | T-09 | Sign-in and all unsafe identity operations need the ADR-014 CSRF conditions. Login CSRF is refused. | S1 | T | C-7 |
| AC-25 | ADM-002 | T-10 | Sign-out, sign out everywhere and administrator revocation make the revoked cookie get 401 on the next request, on every worker. | S1/S2 | T, D | C-8 |
| AC-26 | ADM-002 | T-10 | A password change revokes other sessions. An MFA reset or deactivation revokes all of them. | S2 | T | C-8 |
| AC-30 | ADM-020 | T-11 | Integrated mode: the client address is the TCP peer. Spoofed `X-Forwarded-For`, `X-Aegis-Client-Ip` and `Forwarded` have no effect. | S1/S3 | D | C-9 |
| AC-31 | ADM-020 | T-11 | Relay mode: the client address is the client the operator proxy appended. Spoofed headers have no effect. | S3 | D | C-9 |
| AC-32 | ADM-020 | T-11 | Relay mode: a holder of the operator certificate outside the trusted CIDRs is keyed on its own address. No certificate or a rogue certificate fails TLS. | S3 | D | C-9 |
| AC-33 | ADM-020 | T-12 | The installer refuses relay mode without trusted CIDRs, and refuses over-broad CIDRs. | S3 | T, D | C-10 |
| AC-34 | ADM-020 | T-11 | `AEGIS_ADMIN_SOURCE_CIDRS`: allowed address admitted; other address gets 403 before any credential check, in both modes, IPv4 and IPv6. An invalid value refuses start-up. | S3 | T, D | C-9, C-10 |
| AC-40 | ADM-002 | T-13 | Each recovery code works once. A sign-in with one forces TOTP re-enrolment, then the old device and codes are invalid. | S2 | T | C-11 |
| AC-41 | ADM-002 | T-14 | Recovery codes are stored as digests and shown once. Regeneration invalidates the old set. | S2 | T | C-11 |
| AC-42 | ADM-002 | T-13 | `aegisctl identity recover` restores access with no external identity provider. All of the account's sessions are revoked first. | S2 | D | C-12 |
| AC-43 | ADM-002 | T-14 | The recovery token has the same handling as the enrolment token (AC-04), expires after 1 h and is single use. | S2 | T, D | C-12 |
| AC-50 | SEC-007 | T-16 | No password, code, token or secret appears in application logs or events in the whole suite (synthetic canary values). | S1–S4 | T | C-13 |
| AC-51 | ADM-002 (WP-006 later) | T-17 | Every identity action in D10 writes one bounded event. | S1/S2 | T | C-13 |
| AC-52 | SEC-007 | T-18 | Wizard and sign-in pages pass the WP-003 CSP and accessibility checks. | S1 | T | C-2 |
| AC-60 | DEC-028/033 | — | Migrations apply from the WP-003 baseline, the release manifest lists them as expand-safe, and the rollback procedure is demonstrated. | S1 | D | C-14 |

## 5. Migrations

See ADR-034 "Migrations". The order within S1 is contenttypes → auth → identity 0001 (custom user, which must exist before any auth data) → sessions → identity 0002 (devices, codes, tokens, completion, registry, counters, events). `release_manifest.json` lists each migration as expand-safe. `aegis_app` gets DML on the new tables through the existing default privileges, so no grant change is needed. The migration job is the only DDL path (ADR-005). Recovery from a failed or unwanted WP-004 update is the ADR-033 procedure: pre-update backup plus previous images.

## 6. Operator procedures (to be written in docs/administration with S1–S3)

1. **First start.** `aegisctl install` and `aegisctl up` as today. Then run `aegisctl enrol` and open `https://<site>/setup` within the token's lifetime.
2. **Lost or expired token before enrolment.** Run `aegisctl enrol` again. The earlier token stops working.
3. **Lost authenticator.** Sign in with a recovery code and enrol a new device.
4. **Lost authenticator and recovery codes, or a locked-out administrator.** Run `aegisctl identity recover <username>` and open the printed recovery link within 1 h.
5. **No usable administrator left.** Run `aegisctl identity recover --new-admin`.
6. **Suspected session theft.** Sign out everywhere, or have an administrator revoke the sessions. On the host, `aegisctl identity revoke-sessions --all` revokes every session.
7. **Relay mode.** Configure `AEGIS_RELAY_TRUSTED_CIDRS` with the source addresses of the operator proxy (as seen by Caddy). The proxy must append to `X-Forwarded-For` (nginx `$proxy_add_x_forwarded_for`). Verify with `aegisctl check` (S3).
8. **Admin source restriction.** Set `AEGIS_ADMIN_SOURCE_CIDRS`, then run `aegisctl up`. Keep host access as the fallback.
9. **Backups.** Back up the identity key file (K1) separately from database backups, with the same protection as the other secrets.

## 7. Dependencies

| Depends on / affects | What | Handling |
|---|---|---|
| WP-003 (reviewed baseline) | ADR-014 boundary, `boundary.py`, problems, request ID, shell | S1 implements `resolve_session` and registers identity operations after contract revision 6 is locked |
| ADR-014 contract | Revision 6 operations and problem codes (D11) | DR-5 |
| WP-002/ADR-033 | Caddy configuration (`X-Aegis-Client-Ip`, relay trusted proxies), `aegisctl` commands, release manifest | Changes stay in the existing bundle. The deployment suite gains sections 40 and 41 |
| WP-005 (ADM-004/005) | Administrator capability → RBAC; service accounts and API tokens; groups and permissions tables | S1 uses one built-in administrator capability behind a single predicate that WP-005 replaces. No bearer scheme in WP-004 |
| WP-006 (ADM-019/021, DEC-031, ADR-017) | Audit store; key lifecycle and rotation | D10 interim event table; K1 key identifier lets WP-006 rewrap |
| WP-008 | Scheduler for `clearsessions` and counter expiry | Opportunistic clean-up at sign-in until then |
| WP-055 (DEC-048) | SSO must never disable the local emergency path | Carry AC-42 into WP-055 acceptance |
| WP-075 / F-018 | Official runtime images | Not a WP-004 gate (DEC-060 follow-up) |

## 8. Slices

| Slice | Scope | Acceptance (section 4) | Gate before start |
|---|---|---|---|
| **S1 — Enrolment and first administrator** (first implementation slice) | Identity app and migrations; `enrol issue` command and `aegisctl enrol`; contract revision 6 subset (`getAuthCsrf`, setup, `createSession`, `verifySessionMfa`, `deleteSession`); wizard pages; password policy; mandatory TOTP enrolment and verification; recovery code generation; DB sessions with registry; sign-in/out; `getCurrentSession` registered; PostgreSQL login counters; `X-Aegis-Client-Ip` in Caddy (integrated mode); security events | AC-01–06, 10–15, 20, 21, 23–25, 30, 50–52, 60 | PO approval of ADR-034 D1–D11 and DR-2, DR-3, DR-5, DR-7, DR-10; lock of contract revision 6 (S1 subset) |
| **S2 — Session lifecycle and recovery** | Configurable password and session policies; idle and absolute expiry; list and revoke sessions; sign out everywhere; password change; recovery-code sign-in with forced re-enrolment; `aegisctl identity recover` and `revoke-sessions`; additional local accounts by invitation token | AC-21, 22, 25, 26, 40–43, 51 | S1 accepted |
| **S3 — Source-address policy and relay client address** | Relay `trusted_proxies` + `trusted_proxies_strict`; installer validation of `AEGIS_RELAY_TRUSTED_CIDRS` and `AEGIS_ADMIN_SOURCE_CIDRS`; admin source policy; IPv6 overlay | AC-11, 30–34 | S1 accepted; DR-6 |
| **S4 — Evidence and documentation** | Deployment-suite sections in both modes on amd64 and arm64; security regression set for SEC-007; operator documentation | All, re-run on the candidate | S1–S3 |

S1 is the smallest slice that gives a usable, secure instance: one administrator protected by password and TOTP, with throttled sign-in. Recovery codes are issued in S1 but can be redeemed only from S2. Until S2 is accepted, the documented fallback for a lost authenticator is reinstalling from backup. DR-11 asks whether the PO accepts that, or wants the host recovery path (AC-42) moved into S1.

## 9. Evidence plan and exact commands

Unit and integration tests run in `ci.yml`, `backend-postgres` (official PostgreSQL 18.7 service) and the PG19 comparison job. The deployment suite runs on amd64 and arm64. All data is synthetic; tokens and passwords are generated per run and redacted from committed logs with the existing redaction step.

| ID | Purpose | Command (planned unless marked run) |
|---|---|---|
| C-1 | Clean enrolment, unit and API level | `cd backend && uv run --locked pytest tests/identity/test_enrolment.py tests/identity/test_setup_api.py` |
| C-2 | Clean enrolment on a fresh installation, both proxy modes, with browser | `AEGIS_TEST_BROWSER_ROOT=/opt/aegis-test-browser AEGIS_TEST_BROWSER_USER=aegis-browser AEGIS_TEST_STOP_AFTER=40 bash deploy/tests/run-deployment-tests.sh` (new section `40-identity`: install, `aegisctl enrol`, `deploy/tests/identity-client.py setup`, browser wizard, sign-in, log scan for the token) |
| C-3 | Concurrent enrolment at database level | `cd backend && AEGIS_TEST_PG_DSN=<disposable DSN> uv run --locked pytest tests/identity/test_enrolment_race.py` (32 threads × 50 rounds with barrier start, plus the naive control). Probe already run: `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/enrolment-race.py "<DSN>" 16 20` (**run**, PASS) |
| C-4 | Concurrent enrolment through Caddy and gunicorn | Section 40: `deploy/tests/identity-client.py race --workers 16 --rounds 10` with a fresh installation per round. Expect one 201 and 15 identical refusals, and one account in the database |
| C-5 | Login throttling | `uv run --locked pytest tests/identity/test_throttle.py` (with PostgreSQL); section 40: `identity-client.py burst --account <synthetic> --attempts 12` and `--address-spread`, judged by a contrast script like `throttle-contrast.py` with 2 workers and after an app restart |
| C-6 | TOTP | `uv run --locked pytest tests/identity/test_totp.py` (RFC vectors, window, replay, attempt limit, encrypted storage, key missing). Reference probe: `python3 -I docs/architecture/wp-004-evidence/probes/totp-reference.py` (**run**, 36/36 PASS) |
| C-7 | Session and CSRF | `uv run --locked pytest tests/identity/test_sessions.py tests/api/test_boundary.py` (cookie attributes, rotation, pre-MFA restriction, expiry with a controlled clock, login CSRF) |
| C-8 | Session revocation | `uv run --locked pytest tests/identity/test_revocation.py`; section 40: two sessions, revoke one, the next request on each worker gets 401 (`identity-client.py revoke-check --workers 2`) |
| C-9 | Trusted-proxy source address | Section 41 (`41-identity-proxy`), both modes: the probe matrix (I1–I2, R1–R6, C1–C3) against the **product** Caddyfile, then the admin source policy allow/deny and address-keyed throttling. IPv6 with `compose.ipv6.yaml` in CI. Probe already run: `bash docs/architecture/wp-004-evidence/probes/client-address/run.sh <caddy pin> nginx:1.29-alpine python:3.14-slim-trixie` (**run**, 11/11 PASS) |
| C-10 | Installer validation | `python3 -I deploy/tests/aegisctl-test.py -k relay_cidrs` and `-k admin_cidrs` (refusals for missing, invalid and over-broad CIDRs) |
| C-11 | MFA recovery with codes | `uv run --locked pytest tests/identity/test_recovery_codes.py` |
| C-12 | Emergency local administrator | Section 40: `aegisctl identity recover <synthetic admin>`, then `identity-client.py recover --token-file …`. Earlier sessions get 401; new password and new TOTP work; no identity provider configured |
| C-13 | No secrets in logs; events | Section 40 greps all container logs for the per-run canary token, password and TOTP secret (must be absent); `pytest tests/identity/test_events.py` |
| C-14 | Migration and rollback | Section 40 (update case): from the WP-003 baseline release to the S1 release; then the ADR-033 restore to the previous release |

## 10. Probes run for this design (disposable, synthetic)

| Probe | What it shows | Result |
|---|---|---|
| P-1 [enrolment-race.py](wp-004-evidence/probes/enrolment-race.py) on official PostgreSQL 18.7 (Compose pin `768da55b…`) | 20 rounds × 16 concurrent completions: exactly one administrator and one completion row each round. Naive control: 16 administrators. Replay and wrong token refused | PASS ([log](wp-004-evidence/logs/enrolment-race.txt)) |
| P-2 [client-address/run.sh](wp-004-evidence/probes/client-address/run.sh) with the Caddy Compose pin (v2.11.9) and nginx 1.29.8 as operator proxy | D7 in both modes, mTLS refusals, and the hazards without `trusted_proxies_strict` or without trusted proxies | PASS 11/11 ([log](wp-004-evidence/logs/client-address.txt)) |
| P-3 [totp-reference.py](wp-004-evidence/probes/totp-reference.py) | RFC 4226/6238 vectors and the window and replay rule with the standard library only | PASS 36/36 ([log](wp-004-evidence/logs/totp-reference.txt)) |

Not verified: IPv6 client addresses (no IPv6 in the DEV container), Django integration of any of this, browser flows, behaviour under more than one app replica, and operator proxies other than nginx.

## 11. Decision requests

| ID | Question | DEV recommendation |
|---|---|---|
| DR-1 | Approve the ADR-034 direction (D1–D11) and register ADR-034 | Approve for S1 |
| DR-2 | TOTP secret protection: K1 (`cryptography`, dedicated key file), K2 (HKDF from `SECRET_KEY`) or K3 (plaintext) | K1, and approve `cryptography` as a runtime dependency |
| DR-3 | Password hasher: PBKDF2 (P1) or Argon2id (P2) | P1 now; P2 can follow later as a non-breaking change |
| DR-4 | TOTP implementation: standard library (M1), `django-otp` (M2) or `pyotp` (M3) | M1 |
| DR-5 | Contract revision 6 scope (D11); S1 subset first | Approve the scope; DEV submits the revision with S1 for locking |
| DR-6 | Require `AEGIS_RELAY_TRUSTED_CIDRS` in relay mode; leave `AEGIS_ADMIN_SOURCE_CIDRS` optional with a readiness notice, or make it mandatory | Require the relay CIDRs; keep the admin CIDRs optional |
| DR-7 | Interim `identity_security_event` table before WP-006 | Approve |
| DR-8 | Mandatory TOTP for every interactive local account | Approve |
| DR-9 | QR code during TOTP enrolment: S1 shows the secret and URI only; QR via a frontend package or server-side `segno` later | Secret and URI in S1; decide QR with S2 |
| DR-10 | Custom user model `identity.Account` from the first migration (cannot be changed later) | Approve |
| DR-11 | Lost-authenticator fallback before S2 (reinstall from backup), or move host recovery (AC-42) into S1 | Move AC-42 into S1 if the PO considers S1 releasable on its own; otherwise keep it in S2 |

## 12. Remaining risks

- RSK-023 stays High until S1–S3 evidence is reviewed.
- Relay deployments with dynamic proxy addresses cannot express stable trusted CIDRs. The fallback is attaching the operator proxy to `edge` (ADR-034 rollback considerations).
- The design trusts the host operator completely (TB-8): anyone with host access can issue recovery tokens. That matches ADR-019/029, and every use is recorded as an event.
- Database-only revocation adds one indexed lookup per request. This is acceptable for the target workload; it is to be measured in S4.
- External review: authentication and cryptography design require explicit PO review, and independent expert review where warranted (AGENTS.md section 6). DEV cannot provide independent review.
