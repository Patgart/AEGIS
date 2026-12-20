# WP-004 — Secure enrolment and local identity: design (revision 2)

| Field | Value |
|---|---|
| Status | **Draft for PO review, revision 2** under [COORD-20261220-PO-009](../../project/AGENT_COORDINATION.md#coord-20261220-po-009--wp-004-identity-design-corrections) (F-044 to F-047). Design only: no production authentication, no protected route, no contract change, no dependency adoption. |
| Author / date | DEV, 2026-12-20 |
| Requirements | ADM-001, ADM-002, ADM-020 (AC-ADM-001/002/020), SEC-007 (AC-SEC-007), NFR-001; RSK-023; DEC-029 |
| Decisions | [ADR-034 r2 (Proposed)](../adr/ADR-034-local-identity-enrolment-and-sessions.md), D1–D11 |
| Baseline | Reviewed WP-003 development baseline (DEV-039 tested `7ff5ac13099b…`); ADR-014 boundary; ADR-033 proxy modes and release gate |
| Evidence | [wp-004-evidence](wp-004-evidence/README.md): probes P-1 to P-7 |

Revision 2 changes: §3 threat rows T-20 to T-24; §4 acceptance matrix renumbered against the new slices; §5 concurrency matrix (new, F-045); §6 contract draft (DR-5); §7 migration and suite plan (F-047); §8 operator procedures with upgrade; §9 slices (F-046); §10 every command marked **EXECUTED** or **PLANNED**. Correction: r1 said the TOTP reference had "36/36" checks. It has **35** checks plus one overall verdict line; the PO counted the same.

## 1. Scope

This revision answers COORD-20261220-PO-009:

- **F-044:** one transaction boundary for issue, reissue and completion (ADR-034 D1; P-4).
- **F-045:** admission before verification, with a concurrency matrix (D6; §5; P-5).
- **F-046:** a first operator-facing slice that includes host recovery, session expiry and both proxy behaviours, with incomplete increments kept inaccessible (§9; D5, D7, D9).
- **F-047:** the verified migration graph, fresh/upgrade/restore plan, collision-free suite entry points, manifest mapping and command status (§7, §10; P-6).
- **K1 evidence** for DR-2 (D4; P-7).

## 2. Trust boundaries (additions to [trust-boundaries.md](trust-boundaries.md))

| # | Boundary | WP-004 controls |
|---|---|---|
| TB-1 | Browser → Caddy (relay: → operator proxy → Caddy over mTLS) | Unchanged. Setup and recovery URLs carry no secret; tokens travel only in TLS request bodies. |
| TB-2 | Caddy → app | Exactly one trusted client-address header, `X-Aegis-Client-Ip`, always overwritten by Caddy. In relay mode it is derived from `X-Forwarded-For` only for connections from validated `AEGIS_RELAY_TRUSTED_CIDRS`, parsing right to left. The app refuses identity in relay mode unless `AEGIS_CLIENT_ADDRESS=relay-trusted` (D7). |
| TB-8 | Host operator → stack | Enrolment and recovery tokens are generated on the host. Containers receive only digests (on stdin). Host access is trusted and bypasses admission and the admin source policy. |
| TB-10 | Browser session → app | Server-side sessions, rotation, idle and absolute expiry, registry, revocation; ADR-014 CSRF including login CSRF. |
| TB-11 | Authenticator → user | TOTP with ±1 step, replay refusal, admission limits; secrets sealed under the K1 key ring. |
| TB-7 | Identity key ring → app | Read-only mount like the other secrets, files 0600, never in image, database or logs, backed up separately. |

## 3. Threat model

| ID | Threat | Control (ADR-034) | Acceptance |
|---|---|---|---|
| T-01 | Attacker completes setup before the operator | Host-generated token (D1) | AC-01, AC-02 |
| T-02 | Concurrent completions create two administrators or a partial one | Locked versioned state row; single transaction (D1); P-1, P-4 | AC-03 |
| T-03 | Token leaks through logs, process list, shell history, container input or URL | Generated on host; digest only to containers; TTY or new 0600 file only; secret-free URL; body-only submission | AC-04 |
| T-04 | Setup reopens after enrolment | `completed` state with no token (constraint); setup answers 404; issuance refused | AC-05 |
| T-05 | Password guessing or credential stuffing | Admission before verification per address and account (D6); P-5 | AC-10, AC-11, §5 |
| T-06 | Enumeration through responses or timing | Identical responses; hasher runs for unknown accounts; account key from the folded name whether or not the account exists | AC-12 |
| T-07 | TOTP brute force or replay | Context limit of 5 (conditional update); last-step replay refusal under row lock (D4) | AC-13, AC-14 |
| T-08 | Session fixation, theft or reuse | `__Host-` cookie; rotation; server-side delete; idle 30 min and absolute 12 h (D5) | AC-20 to AC-23 |
| T-09 | CSRF and login CSRF | ADR-014; `getAuthCsrf` | AC-24 |
| T-10 | Revoked session still accepted | Database lookup on every request; one-transaction revocation (D9) | AC-25, AC-26 |
| T-11 | Spoofed client address | Single Caddy-written header; strict relay parsing; P-2 | AC-30 to AC-32 |
| T-12 | Relay users share one address (lockout of all) | Relay identity refused without validated CIDRs (D7) | AC-33, AC-35 |
| T-13 | Lost authenticator or locked-out administrator | Recovery codes; host recovery in the first operator-facing slice (D9) | AC-40 to AC-43 |
| T-14 | Recovery path abused | Keyed code digests, admission on redemption, forced re-enrolment; host grant versioned, 1 h, single use, revokes sessions | AC-41, AC-43, AC-44 |
| T-15 | MFA secrets exposed through a database dump | AES-256-GCM under the K1 key ring; associated data binds account and key (D4); P-7 | AC-15 |
| T-16 | Secrets in logs or events | Bounded event codes; canary scan | AC-50 |
| T-17 | Repudiation | Interim security events (D10) | AC-51 |
| T-18 | XSS steals session or CSRF token | HttpOnly; React escaping; WP-003 CSP | AC-24, AC-52 |
| T-19 | Clock skew | Fixed ±1 step; host time sync documented | AC-14 |
| T-20 (new) | Reissue races completion: superseded token accepted, or a valid token orphaned after completion | One lock and version domain for issue, reissue and completion (D1); P-4 controls reproduce both anomalies in the r1 shape | AC-06, AC-07 |
| T-21 (new) | In-flight verifications exceed the limit across workers | Reservation before verification (D6); P-5 control over-admits (57 of 10 locally, 64 in CI) | §5 |
| T-22 (new) | Counter table growth through address or username spraying | Window retention plus per-window caps with overflow keys; IPv6 keyed by /64 (D6) | AC-16 |
| T-23 (new) | Identity served in relay mode without a trusted client address | Attestation `AEGIS_CLIENT_ADDRESS`; identity unregistered otherwise (D7) | AC-33, AC-35 |
| T-24 (new) | Upgrade from the baseline opens setup to anyone | Migration creates `open` with no token; nothing completes without `aegisctl enrol` | AC-60, AC-61 |

## 4. Acceptance matrix

Type: T = automated test, I = inspection, D = deployment-suite demonstration. "Slice" refers to §9. Commands are in §10.

| AC | Requirement / risk | Statement | Slice | Type | Command |
|---|---|---|---|---|---|
| AC-01 | ADM-001, NFR-001 | A fresh or upgraded installation has no account and no default password. Everything except setup state, `getAuthCsrf`, meta and health answers 401 or 404. | O1 | T, D | C-1, C-2 |
| AC-02 | ADM-001 | Setup does not advance without the current, unexpired token. Wrong, expired and superseded tokens get the same refusal. | O1 | T | C-1 |
| AC-03 | ADM-001, RSK-023 | N ≥ 16 concurrent completions give exactly one administrator per round. The naive control races. | O1 | T, D | C-3, C-4 |
| AC-04 | ADM-001 | The token is absent from container logs, `docker inspect`, process arguments, environment, shell history and the database (digest only). | O1 | T, I | C-2 |
| AC-05 | ADM-001 | After completion, setup answers 404, issue is refused and no digest remains. A restart does not reopen setup. | O1 | T, D | C-1, C-2 |
| AC-06 | ADM-001 (F-044) | Reissue concurrent with completion never accepts a superseded token or leaves a valid token after completion. | O1 | T | C-3a |
| AC-07 | ADM-001 (F-044) | A completion that fails after the lock rolls back everything. The same token remains valid. | O1 | T | C-3a |
| AC-10 | ADM-020, SEC-007 | Per account, no more than 10 verifications start in a window, across 2 workers, app restarts and concurrent requests. Then 429 with `Retry-After`. | O1 | T, D | C-5, C-5d |
| AC-11 | ADM-020 | Per client address, no more than 30 verifications start in a window. Other addresses are unaffected. | O1 | T, D | C-5, C-9 |
| AC-12 | SEC-007 | Unknown and existing accounts are indistinguishable in status, body, admission and timing class. | O1 | T | C-5 |
| AC-13 | ADM-002 | At most 5 second-factor checks per password-verified context, under concurrency. Replay and older steps are refused. | O1 | T | C-6 |
| AC-14 | ADM-002 | The TOTP implementation matches the RFC 4226/6238 vectors, the window and the replay rule. | O1 | T | C-6 |
| AC-15 | ADM-002 | TOTP secrets are only sealed. A dump without the key ring opens nothing. A wrong account or tampering fails. | O1 | T, I | C-6, C-15 |
| AC-16 | SEC-007 | Counter state stays bounded under address and username spraying. Expired windows are removed. | O1 | T | C-5 |
| AC-20 | SEC-007 | Cookie name and attributes as ADR-014. | O1 | T, D | C-7 |
| AC-21 | SEC-007 | Rotation at password step, second factor and password change. Old keys get 401. | O1 | T | C-7 |
| AC-22 | ADM-002 | Idle (30 min) and absolute (12 h) expiry are enforced with a controlled clock. The expired session row is deleted. | O1 | T, D | C-7, C-8d |
| AC-23 | SEC-007 | Password-verified and restricted-recovery sessions can call only their next step. | O1 | T | C-7 |
| AC-24 | SEC-007 | Sign-in and all unsafe identity operations need the ADR-014 CSRF conditions. Login CSRF is refused. | O1 | T | C-7 |
| AC-25 | ADM-002 | Sign-out and host recovery make the revoked cookie get 401 on every worker. | O1 | T, D | C-8, C-8d |
| AC-26 | ADM-002 | Password change revokes other sessions; administrator revocation; sign out everywhere. | O2 | T | C-8 |
| AC-30 | ADM-020 | Integrated: the client address is the TCP peer. Spoofed headers have no effect. | O1 | D | C-9 |
| AC-31 | ADM-020 | Relay with validated CIDRs: the client address is the client the operator proxy appended. Spoofed headers have no effect. | O1 | D | C-9 |
| AC-32 | ADM-020 | Relay: a holder of the operator certificate outside the CIDRs is keyed on its own address. No certificate or a rogue certificate fails TLS. | O1 | D | C-9 |
| AC-33 | ADM-020 | Relay without validated CIDRs: identity unregistered, readiness says why, and protected operations answer 401. | O1 | T, D | C-9, C-10 |
| AC-34 | ADM-020 | `AEGIS_ADMIN_SOURCE_CIDRS`: allowed address admitted; other addresses get 403 before admission, in both modes, IPv4 and IPv6. Invalid values refuse start-up. | O2 | T, D | C-9, C-10 |
| AC-35 | ADM-020 | The installer refuses empty, invalid and over-broad relay CIDRs and renders `trusted_proxies_strict`. | O1 | T | C-10 |
| AC-40 | ADM-002 | Each recovery code works once and forces TOTP re-enrolment. The old device and codes are then invalid. | O1 | T | C-11 |
| AC-41 | ADM-002 | Codes are stored as keyed digests and shown once. Redemption passes admission. | O1 | T | C-11 |
| AC-42 | ADM-002 | `aegisctl identity recover` restores access without any identity provider, with a secret-free URL and a body-only token. | O1 | D | C-12 |
| AC-43 | ADM-002 | The recovery grant is versioned, single use and expires after 1 h. A new grant supersedes the old one. Issuing it revokes all of the account's sessions. | O1 | T, D | C-12 |
| AC-44 | ADM-002 | The recovery token has the same leak properties as AC-04. | O1 | T, I | C-12 |
| AC-50 | SEC-007 | No password, code, token, secret or key appears in any log or event over the whole suite (per-run canaries). | O1 | T | C-13 |
| AC-51 | ADM-002 | Every identity action in D10 writes one bounded event. Retention is enforced. | O1 | T | C-13 |
| AC-52 | SEC-007 | Setup, sign-in and recovery pages pass the WP-003 CSP and accessibility checks. | O1 | T | C-2 |
| AC-60 | DEC-028/033 | The migration plan equals the manifest (16 names, all expand-safe). Ownership and privileges as ADR-034. Fresh, upgrade and restore pass. | O1 | T, D | C-14, C-14d |
| AC-61 | NFR-001 | An upgrade from the WP-003 baseline yields `open` with no token. A relay installation without CIDRs upgrades with identity unavailable. | O1 | D | C-14d |

## 5. Concurrency acceptance matrix (F-045, D6)

"Bound" is what must hold under any interleaving of workers, processes and requests.

| ID | Scenario | Bound | Response | Evidence |
|---|---|---|---|---|
| CC-1 | N concurrent sign-ins on one account | ≤ 10 verifications start per window | 429 + `Retry-After` for the rest | P-5: 64 attempts from 8 processes → 10 (**EXECUTED**); C-5, C-5d (**PLANNED**) |
| CC-2 | N concurrent sign-ins from one address over many accounts | ≤ 30 start per window | 429 | P-5: 100 → 30; another address admitted (**EXECUTED**) |
| CC-3 | N concurrent second-factor codes on one context | ≤ 5 checked | 401 (context discarded after the 5th) | P-5: 32 → 5 (**EXECUTED**) |
| CC-4 | Recovery-code redemptions | Count against CC-1/CC-2 keys and the context | As CC-1 | C-11 (**PLANNED**) |
| CC-5 | Admitted attempts racing a successful sign-in | Reset only after both factors; admitted attempts remain bounded by the reservation | — | P-5 reset case (**EXECUTED**); C-5 (**PLANNED**) |
| CC-6 | Concurrent TOTP submissions of the same valid code | At most one accepted (last-step under row lock) | 401 for the others | C-6 (**PLANNED**) |
| CC-7 | Counter growth from spraying | Rows ≤ cap per kind and window, plus 1 overflow key, approximate by in-flight count | Overflow key shares the limit | P-5: 1,400 addresses → 1,000 + 1 (**EXECUTED**, sequential) |
| CC-8 | Hashing under load | No lock held during verification | — | P-5 design (**EXECUTED**); C-5d (**PLANNED**, 2 workers) |
| CC-9 | Naive count-then-record (control) | Must exceed the limit | — | P-5: 57 of 10 locally, 64 in CI (**EXECUTED**) |

## 6. Contract revision 6 draft (DR-5; not registered, not locked)

All operations: `application/json` request and response, `Cache-Control: no-store`, `X-Request-ID`. Unsafe methods need ADR-014 CSRF (403 `csrf-failed` before anything else). The problem codes `too-many-attempts` (429 with `Retry-After`), `source-not-allowed` (403), `setup-unavailable` (404 for setup after completion; 409 for refused setup), `invalid-credentials` (401 with the `AEGIS-Session` challenge) and `identity-unavailable` (503, relay without attestation, only if the operation is registered) are added to the problem catalogue.

| operationId | Method and path | Session state | Request | Success | Errors |
|---|---|---|---|---|---|
| `getAuthCsrf` | GET `/api/v1/auth/csrf` | any | — | 200 `{csrf_token}` | 429 |
| `getSetupState` | GET `/api/v1/setup` | none | — | 200 `{state: "open"}` | 404 after completion |
| `verifySetupToken` | POST `/api/v1/setup/token` | none | `{token}` | 200 `{context_expires_at, totp: {secret, uri}}` (setup context in the session) | 409 `setup-unavailable`, 429, 403 |
| `completeSetup` | POST `/api/v1/setup/complete` | setup context | `{username, display_name, password, totp_code}` | 201 `Session` plus `{recovery_codes: [...]}` once | 409, 422 (password policy), 429 |
| `createSession` | POST `/api/v1/session` | none | `{username, password}` | 202 `{next: "second-factor", expires_at}` | 401 `invalid-credentials`, 429, 403 |
| `verifySessionSecondFactor` | POST `/api/v1/session/second-factor` | password-verified | `{totp_code}` or `{recovery_code}` | 200 `Session` (or `{next: "enrol-totp"}` after a recovery code) | 401, 429 |
| `startTotpEnrolment` / `confirmTotpEnrolment` | POST `/api/v1/session/totp`, POST `/api/v1/session/totp/confirm` | restricted-recovery or authenticated | — / `{totp_code}` | 200 `{secret, uri}` / 200 `{recovery_codes}` | 401, 429 |
| `redeemRecoveryGrant` | POST `/api/v1/recovery` | none | `{token, new_password}` | 200 `{next: "enrol-totp"}` (restricted-recovery session) | 409 `setup-unavailable`, 422, 429, 403 |
| `getCurrentSession` | GET `/api/v1/session` | authenticated | — | 200 `Session` (unchanged from rev 5) | 401 |
| `deleteSession` | DELETE `/api/v1/session` | any | — | 204 | — |

The account-management slice (O2) adds `listSessions`, `revokeSession`, `deleteOtherSessions`, `changePassword` and the account operations. They are not in this draft.

**Compatibility and parity plan.**

- Revision 6 only adds operations, schemas and problem codes. Every revision 5 operation and schema is unchanged, so the contract's compatibility rules (open responses, open enums) hold.
- Existing contract tests run unchanged. New mutation tests cover each new operation's CSRF policy, `no-store` and problems.
- Schema parity (`schema_tests`) compares the drf-spectacular output with revision 6 for registered operations only. During the internal increments (§9) the operations are registered only in `apidev.urls`, and parity runs there. `aegis.urls` gains them only in O1.
- The digest file is updated with the PO lock.

## 7. Migrations, release manifest and suite entry points (F-047)

- **Graph and principals.** Verified by P-6 (**EXECUTED** on PostgreSQL 18.7, Compose pin): 16 migrations, ownership and privileges as in ADR-034 "Migrations". The probe's model shapes are the starting point for `identity.0001`. Further identity tables (TOTP device, recovery codes and grants, counters, events) are added to the same initial migration before the first release.
- **Manifest.** The first identity release lists all 16 in `migrations` and `expand_safe`, with `non_atomic` empty. A CI check compares the manifest with `MigrationLoader.disk_migrations` (as `aegis.ops.state.artifact_migrations` does) and with `showmigrations --plan`.
- **Fresh, upgrade and restore plan:**
  1. Fresh install of the O1 release, the default for every suite section.
  2. Upgrade from the WP-003 baseline release (no migrations) to O1 through `aegisctl update`, with gate classification "expand-safe forward".
  3. Restore: `aegisctl` backup after enrolment, then restore into a fresh installation. The administrator signs in, recovery codes still work with the restored key ring, and fail closed without the key ring.
  4. Rollback refusal: the baseline image on the O1 database is refused by the gate; the recovery path is the pre-update backup.
- **Suite entry points.** These numbers are free in `run-deployment-tests.sh`, whose existing sections are 00, 10, 15, 20, 25, 30, 35, 37, 38, 40, 45, 50, 55, 60, 65, 66, 68, 69, 70, 75, 80, 85, 90, 95 and 99:
  - `39-identity` (integrated mode: C-2, C-4, C-5d, C-8d, C-12, C-13), with `AEGIS_TEST_STOP_AFTER=39` added to the accepted values;
  - `67-identity-upgrade-restore` (C-14d);
  - `71-identity-relay` (after `70-relay-mode`: C-9 and C-10 in relay mode).

## 8. Operator procedures (to be written in docs/administration with O1)

1. **First start.** Run `aegisctl install` and `aegisctl up`. Then run `aegisctl enrol`, which prints the token on the terminal and the URL `https://<site>/setup`. Open the URL and type the token.
2. **Token lost or expired before enrolment.** Run `aegisctl enrol` again. The earlier token stops working at once.
3. **Lost authenticator.** Sign in with a recovery code and enrol a new device.
4. **Lost authenticator and codes, or locked-out administrator.** Run `aegisctl identity recover <username>`, open `https://<site>/recover` within 1 h and type the token.
5. **No usable administrator left.** Run `aegisctl identity recover --new-admin`.
6. **Relay mode.** Run `aegisctl configure --relay-trusted-cidrs <cidrs>` with the operator proxy's source addresses as Caddy sees them. The proxy must append to `X-Forwarded-For` (nginx `$proxy_add_x_forwarded_for`). Readiness shows `identity: available` afterwards.
7. **Upgrade from a pre-identity release.** Run `aegisctl update` as usual (pre-update backup included). Setup is then open but needs `aegisctl enrol`. In relay mode without CIDRs, identity stays unavailable until step 6.
8. **Admin source restriction (O2).** `aegisctl configure --admin-source-cidrs <cidrs>`.
9. **Backups.** Back up the identity key ring separately from database dumps, with the same protection as other secrets. A restore needs both.

## 9. Slices (F-046)

**Internal increments I1–I3 (disposable, inaccessible to operators).** These carry the identity app, models, migrations, services and API views:

- I1: enrolment and accounts;
- I2: sessions, second factor and admission;
- I3: recovery and the client address.

They are registered only in the development URL configuration (`apidev.urls`, not shipped in the image) and exercised by unit, PostgreSQL and schema tests. `aegis.urls` stays unchanged, so the packaged image exposes no identity operation. The release manifest does not change during the increments. Migrations exist only on the branch, and no image built for operators contains them. Each increment is submitted for review, but none is operator-facing.

| Slice | Scope | Acceptance (§4) | Gate |
|---|---|---|---|
| **O1 — first operator-facing slice** | I1–I3 registered in `aegis.urls`; contract revision 6 (§6); enrolment (D1); accounts and passwords (D2, D3); mandatory TOTP and recovery codes (D4, K1 subject to adoption); sessions with idle and absolute expiry (D5); admission (D6); client address in both modes with relay refusal (D7); host emergency recovery (D9); interim events (D10); `aegisctl enrol`, `identity recover`, `configure --relay-trusted-cidrs`; suite sections 39, 67, 71; operator documentation | AC-01–AC-07, AC-10–AC-16, AC-20–AC-25, AC-30–AC-33, AC-35, AC-40–AC-44, AC-50–AC-52, AC-60, AC-61 | PO approval of ADR-034 r2; contract revision 6 lock; K1 dependency decision (human owner) or an approved alternative; I1–I3 reviewed |
| **O2 — account and session management** | Additional accounts by invitation; password change; list and revoke sessions; sign out everywhere; configurable policy bounds; admin source CIDRs (D8) | AC-26, AC-34 | O1 accepted |
| **O3 — evidence consolidation** | SEC-007 regression set; both architectures; IPv6 overlay for sections 39 and 71; performance of per-request session lookup | All, on the candidate | O1, O2 |

## 10. Evidence plan and commands

**EXECUTED** = run for this revision, with the result. **PLANNED** = the file, test or section does not exist yet.

| ID | Purpose | Status | Command and result |
|---|---|---|---|
| P-1 | Completion race | **EXECUTED** (DEV-040; again in CI) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/enrolment-race.py "<DSN>" 16 20`: PASS |
| P-2 | Client address, both modes | **EXECUTED** (DEV-040) | `bash docs/architecture/wp-004-evidence/probes/client-address/run.sh <caddy pin> nginx:1.29-alpine python:3.14-slim-trixie`: 11/11 PASS |
| P-3 | TOTP reference | **EXECUTED** | `python3 -I docs/architecture/wp-004-evidence/probes/totp-reference.py`: 35 checks PASS plus the overall PASS line |
| P-4 | F-044 issue/reissue/completion | **EXECUTED** (local; CI `backend-postgres`) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/enrolment-lifecycle.py "<DSN>" 50`: 50/50 rounds PASS (40 ended completed: 20 before any reissue, 2 between reissues with later reissues refused, 18 after all reissues; 10 ended open with only the last token valid); 3 design interleavings PASS; 2 controls reproduced the anomalies |
| P-5 | F-045 admission | **EXECUTED** (local; CI) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/throttle-admission.py "<DSN>"`: 5 PASS plus the control over-admitting (57 of 10 locally, 64 in CI; the count varies per run) |
| P-6 | F-047 migration graph | **EXECUTED** (local; CI) | `bash ../docs/architecture/wp-004-evidence/migration-probe/run.sh <postgres container>` from `backend/`: 12 checks PASS (makemigrations check, manifest names, fresh, baseline, upgrade, ownership, privileges, restore; the plan is printed) |
| P-7 | K1 lifecycle and packaging | **EXECUTED** locally (amd64); CI `k1-probe` on amd64 and arm64 | `pip install --only-binary=:all: --require-hashes -r k1-probe/requirements.txt && python3 -I k1-probe/k1_probe.py` in the product base image: 14 checks PASS (amd64). `pip-audit --strict --require-hashes --disable-pip -r k1-probe/requirements.txt`: no known vulnerabilities |
| C-1 | Setup API | **PLANNED** | `cd backend && uv run --locked pytest tests/identity/test_enrolment.py tests/identity/test_setup_api.py` |
| C-2 | Clean enrolment, browser, leak scan | **PLANNED** | `AEGIS_TEST_STOP_AFTER=39 bash deploy/tests/run-deployment-tests.sh` (section `39-identity`; browser variables as section 38) |
| C-3 | Completion race in product code | **PLANNED** | `AEGIS_TEST_PG_DSN=<DSN> uv run --locked pytest tests/identity/test_enrolment_race.py` (32 threads × 50 rounds plus naive control) |
| C-3a | Reissue and rollback in product code | **PLANNED** | `AEGIS_TEST_PG_DSN=<DSN> uv run --locked pytest tests/identity/test_enrolment_lifecycle.py` (P-4 scenarios against the product service functions) |
| C-4 | Completion race over HTTP | **PLANNED** | Section 39: `deploy/tests/identity-client.py race --workers 16 --rounds 10` |
| C-5 | Admission in product code | **PLANNED** | `AEGIS_TEST_PG_DSN=<DSN> uv run --locked pytest tests/identity/test_admission.py` (CC-1 to CC-8) |
| C-5d | Admission over HTTP, 2 workers | **PLANNED** | Section 39: `identity-client.py burst --account <synthetic> --attempts 64 --concurrency 16`, judged as at most 10 started per window via event counts |
| C-6 | TOTP and sealing | **PLANNED** | `uv run --locked pytest tests/identity/test_totp.py tests/identity/test_sealing.py` |
| C-7 | Sessions and CSRF | **PLANNED** | `uv run --locked pytest tests/identity/test_sessions.py tests/api/test_boundary.py` |
| C-8 / C-8d | Revocation and expiry | **PLANNED** | `uv run --locked pytest tests/identity/test_revocation.py`; section 39 `identity-client.py revoke-check --workers 2` and expiry with a test-only short idle limit |
| C-9 | Client address | **PLANNED** | Section 39 (integrated) and section 71 (relay): the P-2 matrix against the product Caddyfile, address-keyed admission and (O2) admin source policy |
| C-10 | Installer validation and relay refusal | **PLANNED** | `python3 -I deploy/tests/aegisctl-test.py -k relay_cidrs`; section 71 without CIDRs: identity unavailable, readiness reason |
| C-11 | Recovery codes | **PLANNED** | `uv run --locked pytest tests/identity/test_recovery_codes.py` |
| C-12 | Host emergency recovery | **PLANNED** | Section 39: `aegisctl identity recover <synthetic>` → `identity-client.py recover --token-file …`; earlier sessions 401; leak scan |
| C-13 | Leak scan and events | **PLANNED** | Section 39 canary grep over all container logs; `uv run --locked pytest tests/identity/test_events.py` |
| C-14 / C-14d | Migrations | **PLANNED** | CI manifest-vs-graph check; section 67 fresh/upgrade/restore/rollback-refusal |
| C-15 | K1 in product | **PLANNED** (after a dependency decision) | Section 90 scans the app image including the wheel's bundled OpenSSL; restore with and without the key ring in section 67 |

Not verified in this revision: product identity code (none exists), IPv6 identity, browser flows, operator proxies other than nginx, more than one app replica, and Syft/Grype detection of the OpenSSL bundled in the `cryptography` wheel.

## 11. Decision status

PO dispositions (DECISION_LOG.md, "DEC-029 — WP-004 identity discovery reviewed") are reflected in ADR-034 r2: DR-1/5, DR-2 (K1 preferred, not adopted), DR-3/4/8/9, DR-6/7 and DR-10/11. Open requests:

| ID | Question | DEV recommendation |
|---|---|---|
| DR-12 | Approve ADR-034 r2 (D1–D11) for the internal increments I1–I3 | Approve |
| DR-13 | K1: with P-7 evidence, recommend `cryptography` 51.0.1 to the human owner as a runtime dependency (bundled OpenSSL, scan coverage to be shown in C-15) | Recommend; the alternative is to keep TOTP secrets unsealed, which DR-2 rejected |
| DR-14 | Suite entry points 39, 67 and 71 and `AEGIS_TEST_STOP_AFTER=39` | Approve |
| DR-15 | Contract revision 6 draft scope (§6) for formal YAML submission with I1 | Approve the scope |

## 12. Remaining risks

- RSK-023 stays High until O1 evidence is reviewed.
- The P-4 random rounds hit the "completion between reissues" interleaving 2 times in 50. The deterministic interleavings cover that ordering exactly. The product tests (C-3a) repeat both.
- The admission cap check is approximate under concurrency (count before insert). The bound is cap plus in-flight requests.
- The `cryptography` wheel bundles OpenSSL. Its fixes follow `cryptography` releases, and scanner coverage is unverified.
- Host trust (TB-8) covers recovery. Every use is recorded.
- Independent expert review of the authentication and cryptography design is not available to DEV (AGENTS.md section 6).
