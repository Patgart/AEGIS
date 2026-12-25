# WP-004 — Secure enrolment and local identity: design (revision 3)

| Field | Value |
|---|---|
| Status | **I1 Accepted at `c2ea8625300d…`; I2 Accepted in isolation at `392da3b207f7…`; I3a (internal host recovery) implemented in DEV-047, Changes Requested (F-052–F-054, COORD-20261221-PO-007), corrected in DEV-048; F-053 kept open and F-055 raised (COORD-20261221-PO-008), corrected in DEV-049; I3a Accepted in isolation at `9e2abc18e0e7…` (COORD-20261221-PO-010); I3b (internal client address and admin source policy, D7/D8) implemented in DEV-050, Changes Requested (F-056/F-057, COORD-20261221-PO-011), corrected in DEV-051, Accepted in isolation at `4150fff9a53b…` (COORD-20261221-PO-012); I3c key ring reset discovery in DEV-053, implemented internally in DEV-054 (COORD-20261222-PO-002, `identity.0004`); `identity.0003` shape approved (DEC-029)** ([COORD-20261221-PO-006](../../project/AGENT_COORDINATION.md#coord-20261221-po-006--wp-004-internal-host-recovery), [I2 evidence](wp-004-evidence/i2/README.md), [I2 corrections](wp-004-evidence/i2/corrections/README.md), [I3a evidence](wp-004-evidence/i3a/README.md)). **Revision 3 accepted for the bounded internal increment I1 only** ([COORD-20261221-PO-001](../../project/AGENT_COORDINATION.md#coord-20261221-po-001--wp-004-internal-bootstrap-slice), DR-16 to DR-20). I1 is implemented (DEV-043, [I1 evidence](wp-004-evidence/i1/README.md)). I2, I3, O1 and the revision 6 lock need separate decisions. **O1 proxy prerequisites** (COORD-20261224-PO-006) implemented in DEV-089 (installer, bundle, Compose and Caddy; no activation), Changes Requested (DEC-069: F-091, F-092), corrected in DEV-091 (COORD-20261224-PO-009: network ownership and app attachment) and submitted for PO review ([o1-proxy evidence](wp-004-evidence/o1-proxy/README.md), [F-091/F-092](wp-004-evidence/o1-proxy/f091-f092/README.md), ADR-034 D7). No production authentication, protected product route or runtime dependency adoption; K1 approved by the human owner subject to C-15i (COORD-20261221-PO-002). r3 was drafted under COORD-20261220-PO-010; r2 under COORD-20261220-PO-009. |
| Author / date | DEV, 2026-12-20 |
| Requirements | ADM-001, ADM-002, ADM-020 (AC-ADM-001/002/020), SEC-007 (AC-SEC-007), NFR-001; RSK-023; DEC-029 |
| Decisions | [ADR-034 r3 (Proposed)](../adr/ADR-034-local-identity-enrolment-and-sessions.md), D1–D11 |
| Baseline | Reviewed WP-003 development baseline (DEV-039 tested `7ff5ac13099b…`); ADR-014 boundary; ADR-033 proxy modes and release gate |
| Evidence | [wp-004-evidence](wp-004-evidence/README.md): probes P-1 to P-11 |

Revision 3 changes (PO-010):

- §1 scope.
- D6 hard window (§5 rewritten, T-21/T-22, AC-10/AC-16/AC-17).
- Host-terminal recovery (TB-1/TB-8, T-13/T-14/T-25 to T-27, AC-42 to AC-49, §6 without `redeemRecoveryGrant`, §8).
- The admin source policy (D8, AC-34) moves into O1 (§9).
- K1 runtime-image evidence and the OpenSSL inventory proposal (T-28, AC-18, C-15/C-15i).
- Evidence P-8 to P-10 (§10).
- Decision status after PO-010 (§11).

Revision 2 changes: §3 threat rows T-20 to T-24; §4 acceptance matrix renumbered against the new slices; §5 concurrency matrix (new, F-045); §6 contract draft (DR-5); §7 migration and suite plan (F-047); §8 operator procedures with upgrade; §9 slices (F-046); §10 every command marked **EXECUTED** or **PLANNED**. Correction: r1 said the TOTP reference had "36/36" checks. It has **35** checks plus one overall verdict line; the PO counted the same.

## 1. Scope

Revision 3 answers COORD-20261220-PO-010. F-044 and F-047 were closed at design level there, and DR-12 to DR-15 were disposed.

- **F-045:** a hard admission limit for the whole window. Rows are never reset, every factor counts, and codes check their context first. A separate failure streak, an exact key budget and a documented finite bound complete the design (ADR-034 D6; §5; P-8).
- **F-046:** emergency recovery completes on the trusted host terminal in one transaction, independent of the browser route, the relay attestation and the admin source policy. Policy repair is validated and has no bypass. Key ring loss, an aborted recovery and in-flight sign-ins are defined. O1 acceptance covers relay identity unavailable, source denied, lost authenticator and key ring unavailable (D7–D9; §4, §8, §9; P-9).
- **K1:** runtime-image evidence with the exact wheels as the non-root principal, SBOM visibility of the bundled OpenSSL, an explicit inventory and scan, notices and patch ownership (D4; P-10).

Unchanged from r2: F-044 (D1; P-4) and F-047 (§7; P-6), now closed at design level; their implementation-level proof stays in AC-06/AC-07 and AC-60/AC-61.

## 2. Trust boundaries (additions to [trust-boundaries.md](trust-boundaries.md))

| # | Boundary | WP-004 controls |
|---|---|---|
| TB-1 | Browser → Caddy (relay: → operator proxy → Caddy over mTLS) | Unchanged. Setup URLs carry no secret; the setup token travels only in TLS request bodies. Recovery has no web route (D9). |
| TB-2 | Caddy → app | Exactly one trusted client-address header, `X-Aegis-Client-Ip`, always overwritten by Caddy. In relay mode it is derived from `X-Forwarded-For` only for connections from validated `AEGIS_RELAY_TRUSTED_CIDRS`, parsing right to left. The app refuses identity in relay mode unless `AEGIS_CLIENT_ADDRESS=relay-trusted` (D7). The header is read only from the configured Caddy address of the request's family (`AEGIS_PROXY_PEERS`, internal profile since DEV-068). |
| TB-8 | Host operator → stack | Enrolment tokens are generated on the host; containers receive only digests (on stdin). Emergency recovery runs entirely on the host terminal (one-off app container on the private database network, TTY attached); new credentials are typed with echo off and never pass argv, environment, history or logs. Host access is the authority and needs no admission, proxy, client address or admin source policy. |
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
| T-05 | Password guessing or credential stuffing | Admission before verification per address and account; every factor counts; hard per-window limit (D6); P-5, P-8 | AC-10, AC-11, §5 |
| T-06 | Enumeration through responses or timing | Identical responses; hasher runs for unknown accounts; account key from the folded name whether or not the account exists | AC-12 |
| T-07 | TOTP brute force or replay | Context limit of 5 (conditional update); last-step replay refusal under row lock (D4) | AC-13, AC-14 |
| T-08 | Session fixation, theft or reuse | `__Host-` cookie; rotation; server-side delete; idle 30 min and absolute 12 h (D5) | AC-20 to AC-23 |
| T-09 | CSRF and login CSRF | ADR-014; `getAuthCsrf` | AC-24 |
| T-10 | Revoked session still accepted | Database lookup on every request; one-transaction revocation (D9) | AC-25, AC-26 |
| T-11 | Spoofed client address | Single Caddy-written header; strict relay parsing; P-2 | AC-30 to AC-32 |
| T-12 | Relay users share one address (lockout of all) | Relay identity refused without validated CIDRs (D7) | AC-33, AC-35 |
| T-13 | Lost authenticator or locked-out administrator | Recovery codes; host-terminal recovery in the first operator-facing slice (D9); P-9 R3 | AC-40, AC-42, AC-45 |
| T-14 | Recovery path abused | Keyed code digests, admission on redemption, forced re-enrolment; host recovery only with host access, no web route, one transaction, sessions revoked at commit, event recorded | AC-41, AC-43, AC-44 |
| T-15 | MFA secrets exposed through a database dump | AES-256-GCM under the K1 key ring; associated data binds account and key (D4); P-7 | AC-15 |
| T-16 | Secrets in logs or events | Bounded event codes; canary scan | AC-50 |
| T-17 | Repudiation | Interim security events (D10) | AC-51 |
| T-18 | XSS steals session or CSRF token | HttpOnly; React escaping; WP-003 CSP | AC-24, AC-52 |
| T-19 | Clock skew | Fixed ±1 step; host time sync documented | AC-14 |
| T-20 (new) | Reissue races completion: superseded token accepted, or a valid token orphaned after completion | One lock and version domain for issue, reissue and completion (D1); P-4 controls reproduce both anomalies in the r1 shape | AC-06, AC-07 |
| T-21 | In-flight verifications exceed the limit across workers, or a completed sign-in reopens the window (r2 reset) | Reservation before verification; rows never reset in their window (D6 r3); P-5 and P-8 controls over-admit | AC-10, AC-17, §5 |
| T-22 | Counter table growth through address or username spraying | Window retention plus an exact per-window key budget with one overflow key per kind; IPv6 keyed by /64 (D6 r3); P-8 | AC-16 |
| T-23 (new) | Identity served in relay mode without a trusted client address | Attestation `AEGIS_CLIENT_ADDRESS`; otherwise identity fails closed per method (D7; DEC-074 D-4, AC-33) | AC-33, AC-35 |
| T-24 (new) | Upgrade from the baseline opens setup to anyone | Migration creates `open` with no token; nothing completes without `aegisctl enrol` | AC-60, AC-61 |
| T-25 (r3) | Attacker holds a known account at its admission limit (targeted lockout) | Accepted cost of the hard limit, bounded to the window; admin source policy before admission (D8); host recovery is not subject to admission (D9) | AC-10, AC-46 |
| T-26 (r3) | Recovery unusable because the web path is refused (relay identity unavailable, source denied) | Host-terminal completion independent of the web path; validated policy repair without wildcards (D7–D9); P-9 R1, R2 | AC-45, AC-46 |
| T-27 (r3) | Key ring lost or unavailable | Fail closed (no password-only fallback); `keyring reset` revokes all sessions and forces re-enrolment; restore ring with its matching dump (D9); P-9 R4, P-10 | AC-47 |
| T-28 (r3) | Vulnerable OpenSSL inside the `cryptography` wheel goes unnoticed | Explicit CycloneDX inventory of the bundled OpenSSL merged into the SBOM and scanned; patch triggers (D4); P-10 | AC-18 |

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
| AC-10 | ADM-020, SEC-007 | Per account, no more than 10 verifications (password, code and recovery code together) start in a window, across 2 workers, app restarts, concurrent requests and completed sign-ins. Then 429 with `Retry-After`. | O1 | T, D | C-5, C-5d |
| AC-11 | ADM-020 | Per client address, no more than 30 verifications start in a window. Other addresses are unaffected. | O1 | T, D | C-5, C-9 |
| AC-12 | SEC-007 | Unknown and existing accounts are indistinguishable in status, body, admission and timing class. | O1 | T | C-5 |
| AC-13 | ADM-002 | At most 5 second-factor checks per password-verified context, under concurrency. Replay and older steps are refused. | O1 | T | C-6 |
| AC-14 | ADM-002 | The TOTP implementation matches the RFC 4226/6238 vectors, the window and the replay rule. | O1 | T | C-6 |
| AC-15 | ADM-002 | TOTP secrets are only sealed. A dump without the key ring opens nothing. A wrong account or tampering fails. | O1 | T, I | C-6, C-15 |
| AC-16 | SEC-007 | Distinct admission keys per kind and window stay at most budget + 1 (plus accounts for the account kind) under concurrent spraying. Windows older than the previous one are removed. | O1 | T | C-5 |
| AC-17 | ADM-020 (F-045) | A completed sign-in changes no admission row; it only resets `failed_streak`. Codes refused by their context take no account or address slot. | O1 | T | C-5 |
| AC-18 | SEC-009 (K1) | The image SBOM contains the bundled OpenSSL as an explicit component with the runtime-reported version, and the policy scan assesses it (old-version control matches). | O1 | T, D | C-15, C-15i |
| AC-20 | SEC-007 | Cookie name and attributes as ADR-014. | O1 | T, D | C-7 |
| AC-21 | SEC-007 | Rotation at password step, second factor and password change. Old keys get 401. | O1 | T | C-7 |
| AC-22 | ADM-002 | Idle (30 min) and absolute (12 h) expiry are enforced with a controlled clock. The expired session row is deleted. | O1 | T, D | C-7, C-8d |
| AC-23 | SEC-007 | Password-verified sessions and sessions restricted to TOTP re-enrolment (after a recovery code) can call only their next step. | O1 | T | C-7 |
| AC-24 | SEC-007 | Sign-in and all unsafe identity operations need the ADR-014 CSRF conditions. Login CSRF is refused. | O1 | T | C-7 |
| AC-25 | ADM-002 | Sign-out and host recovery make the revoked cookie get 401 on every worker. | O1 | T, D | C-8, C-8d |
| AC-26 | ADM-002 | Password change revokes other sessions; administrator revocation; sign out everywhere. | O2 | T | C-8 |
| AC-30 | ADM-020 | Integrated: the client address is the TCP peer. Spoofed headers have no effect. | O1 | D | C-9 |
| AC-31 | ADM-020 | Relay with validated CIDRs: the client address is the client the operator proxy appended. Spoofed headers have no effect. | O1 | D | C-9 |
| AC-32 | ADM-020 | Relay: a holder of the operator certificate outside the CIDRs is keyed on its own address. No certificate or a rogue certificate fails TLS. | O1 | D | C-9 |
| AC-33 | ADM-020 | Without a trusted client address (relay without validated CIDRs, missing or inconsistent attestation, request not from the exact peer): the identity routes stay registered and fail closed per method (DEC-074 D-4, superseding "unregistered"). Credential and factor operations (`verifySetupToken`, `completeSetup`, `createSession`, `verifySessionSecondFactor`, `startTotpEnrolment`, `confirmTotpEnrolment`) answer 503 `identity-unavailable` without verifying a secret, taking an admission slot or advancing state; `getCurrentSession` and protected reads answer 401 even with an existing session cookie; CSRF-checked `deleteSession` stays possible (204 on a valid request, 403 `csrf-failed` otherwise); `getAuthCsrf` answers 200 and `getSetupState` 200 or the closed-setup 404. Readiness says why without peer data in the public answer. Product 404s and source controls are unchanged. | O1 | T, D | C-9, C-10 |
| AC-34 | ADM-020 | `AEGIS_ADMIN_SOURCE_CIDRS`: allowed address admitted; other addresses get 403 before admission, in both modes, IPv4 (O1) and IPv6 (O3). Invalid values refuse start-up. | O1 | T, D | C-9, C-10 |
| AC-35 | ADM-020 | The installer refuses empty, invalid and over-broad relay CIDRs and renders `trusted_proxies_strict`. | O1 | T | C-10 |
| AC-40 | ADM-002 | Each recovery code works once and forces TOTP re-enrolment. The old device and codes are then invalid. | O1 | T | C-11 |
| AC-41 | ADM-002 | Codes are stored as keyed digests and shown once. Redemption passes admission. | O1 | T | C-11 |
| AC-42 | ADM-002 | `aegisctl identity recover` restores access on the host terminal without any identity provider, browser route or proxy: new password (echo off), new TOTP confirmed by one code, new recovery codes, in one transaction. | O1 | T, D | C-12 |
| AC-43 | ADM-002 | Revocation point is the recovery commit: all sessions and pending contexts of the account are deleted in that transaction; a sign-in that verified the old credentials cannot create a session afterwards. An aborted recovery changes nothing and records `host-recovery-aborted`. | O1 | T, D | C-12, C-12r |
| AC-44 | ADM-002 | The new password, TOTP secret and recovery codes typed or shown during host recovery are absent from argv, environment, shell history, container logs, events and the database in clear (canary scan). | O1 | T, I | C-12, C-13 |
| AC-45 | ADM-002, ADM-020 | Relay identity unavailable (no or invalid attestation): web identity refused with the documented reason; host recovery completes; `aegisctl configure --relay-trusted-cidrs` refuses wildcards and, with valid ranges, restores the web path with the new credentials. | O1 | D | C-12a |
| AC-46 | ADM-002, ADM-020 | Source denied by `AEGIS_ADMIN_SOURCE_CIDRS`: host recovery completes; `aegisctl configure --admin-source-cidrs` refuses wildcards; after adding the operator's range the operator signs in, other addresses stay denied. | O1 | D | C-12b |
| AC-47 | ADM-002 | Key ring unavailable: verification fails closed with no password-only fallback; `aegisctl identity keyring reset` revokes all sessions and marks every account for re-enrolment; host recovery re-enrols; restoring a ring with a dump from another time fails closed. I3c (DEV-054) proves the service and terminal part internally (real reset, recovery guard, paired and mismatched real dump/restore); the `aegisctl` part follows with O1. | O1 | T, D | C-12c, C-15 |
| AC-48 | ADM-002 | Lost authenticator with live sessions: host recovery revokes them, old TOTP and old recovery codes are refused, new codes work once. | O1 | T, D | C-12 |
| AC-49 | ADM-002 | `aegisctl identity recover --new-admin` creates an administrator when none is usable, with the same properties as AC-42 to AC-44. | O1 | D | C-12 |
| AC-50 | SEC-007 | No password, code, token, secret or key appears in any log or event over the whole suite (per-run canaries). | O1 | T | C-13 |
| AC-51 | ADM-002 | Every identity action in D10 writes one bounded event. Retention is enforced. | O1 | T | C-13 |
| AC-52 | SEC-007 | Setup, sign-in and TOTP re-enrolment pages pass the WP-003 CSP and accessibility checks. | O1 | T | C-2 |
| AC-60 | DEC-028/033 | The migration plan equals the manifest (19 names since I3c: `identity.0003` and `identity.0004` approved in DEC-029; all expand-safe; `0004` reversible only while no key ring reset event exists). Ownership and privileges as ADR-034. Fresh, upgrade and restore pass. | O1 | T, D | C-14, C-14d |
| AC-61 | NFR-001 | An upgrade from the WP-003 baseline yields `open` with no token. A relay installation without CIDRs upgrades with identity unavailable. | O1 | D | C-14d |

## 5. Concurrency acceptance matrix (F-045, D6 r3)

"Bound" is what must hold under any interleaving of workers, processes, requests and completed sign-ins. Windows are 15 minutes, aligned. Every factor (password, TOTP code, recovery code) consumes one address slot and one account slot. Admission rows are never reset inside their window.

| ID | Scenario | Bound | Response | Evidence |
|---|---|---|---|---|
| CC-1 | N concurrent sign-ins on one account, with a legitimate sign-in completing while they are in flight | ≤ 10 verification starts (all factors) per window, completion included | 429 + `Retry-After` for the rest | P-8 part 1: completion during an attack by 8 processes × 8 threads → 10 starts, row = 10, later attempt in the window refused (**EXECUTED**); P-5: 64 → 10 (**EXECUTED**, r2); C-5, C-5d (**PLANNED**) |
| CC-2 | N concurrent sign-ins from one address over many accounts, with a completion | ≤ 30 per window; per account ≤ 10 | 429 | P-8 part 2: 30 address reservations, 28 to 30 verification starts (slots taken before an account refusal stay spent), another address admitted (**EXECUTED**) |
| CC-3 | N concurrent codes on one context | ≤ 5 checked; refused codes take no account or address slot; each checked code takes one account slot | 401 (context discarded after the 5th) | P-8 part 3: 32 → 5 checked, 6 account slots (1 password + 5) (**EXECUTED**) |
| CC-4 | Recovery-code redemptions | As CC-3: context first, then address and account | As CC-1 | Same statements as CC-3 (**EXECUTED** in P-8 for TOTP codes); C-11 (**PLANNED**) |
| CC-5 | Completed sign-in during a window | No admission row changes; only `failed_streak` resets | — | P-8 part 6 (**EXECUTED**); control: r2 rule (delete on completion) over-admits, 12 to 13 of 10 in local runs (**EXECUTED**) |
| CC-6 | Concurrent TOTP submissions of the same valid code | At most one accepted (last step under row lock) | 401 for the others | C-6 (**PLANNED**) |
| CC-7 | Key growth from spraying | Distinct keys per kind and window ≤ budget + 1 (+ accounts for the account kind), exact | Overflow key shares the limit | P-8 part 4: 1,400 unknown names and 1,400 addresses from 8 processes, budget 200 → 200 + 1 each, existing account keeps its own key (**EXECUTED**) |
| CC-8 | Window boundary | ≤ 10 per window; ≤ 20 in any sliding 15 minutes (documented worst case) | — | P-8 part 5: 10 in the last second of window 0, 10 in the first second of window 1; retention keeps current and previous (**EXECUTED**) |
| CC-9 | Hashing under load | No lock held during verification | — | P-5, P-8 design (**EXECUTED**); C-5d (**PLANNED**, 2 workers) |
| CC-10 | Naive count-then-record (control) | Must exceed the limit | — | P-5: 57 of 10 locally, 64 in CI (**EXECUTED**) |
| CC-11 | Host recovery commits while a sign-in that verified the old credentials is in flight | No session from the old credentials after the commit | 401 | P-9 R6 (**EXECUTED**); C-12r (**PLANNED**) |

## 6. Contract revision 6 draft (DR-5; not registered, not locked)

All operations: `application/json` request and response, `Cache-Control: no-store`, `X-Request-ID`. Unsafe methods need ADR-014 CSRF (403 `csrf-failed` before anything else). The problem codes `too-many-attempts` (429 with `Retry-After`), `source-not-allowed` (403), `setup-unavailable` (404 for setup after completion; 409 for refused setup), `invalid-credentials` (401 with the `AEGIS-Session` challenge) and `identity-unavailable` (503, relay without attestation, only if the operation is registered) are added to the problem catalogue.

| operationId | Method and path | Session state | Request | Success | Errors |
|---|---|---|---|---|---|
| `getAuthCsrf` | GET `/api/v1/auth/csrf` | any | — | 200 `{csrf_token}` | — |
| `getSetupState` | GET `/api/v1/setup` | none | — | 200 `{state: "open"}` | 404 after completion |
| `verifySetupToken` | POST `/api/v1/setup/token` | none | `{token}` | 200 `{context_expires_at, totp: {secret, uri}}` (setup context in the session) | 409 `setup-unavailable`, 429, 403 |
| `completeSetup` | POST `/api/v1/setup/complete` | setup context | `{username, display_name, password, totp_code}` | 201 `Session` plus `{recovery_codes: [...]}` once | 400 `validation-error` (password policy, or `totp-code-invalid` at `#/totp_code`), 409, 429, 403, 503 |
| `createSession` | POST `/api/v1/session` | none | `{username, password}` | 200 `{next: "second_factor", expires_at}` | 401 `invalid-credentials`, 429, 403, 503 |
| `verifySessionSecondFactor` | POST `/api/v1/session/second_factor` | password-verified | `{totp_code}` or `{recovery_code}` | 200 `{next: "done", session}` (or `{next: "enrol_totp"}` after a recovery code) | 401, 429, 403, 503 |
| `startTotpEnrolment` / `confirmTotpEnrolment` | POST `/api/v1/session/totp`, POST `/api/v1/session/totp/confirm` | restricted to re-enrolment (after a recovery code) or authenticated | — / `{totp_code}` | 200 `{secret, uri}` / 200 `{recovery_codes}` | 401; confirm also 400 `validation-error` (`totp-code-invalid`), 429, 503 |
| `getCurrentSession` | GET `/api/v1/session` | authenticated | — | 200 `Session` (unchanged from rev 5) | 401 (rev 5 also declares 429; kept, see below) |
| `deleteSession` | DELETE `/api/v1/session` | any (pre-auth, CSRF) | — | 204, also without a session | 403 |

429 (DEC-029 on DEV-045 (a), corrected in DEV-046): only the operations that verify a token, password or code take D6 admission slots, and only they declare 429 `too-many-attempts` with `Retry-After` (`verifySetupToken`, `completeSetup`, `createSession`, `verifySessionSecondFactor`, `confirmTotpEnrolment`). The generic 429 `rate-limited` is removed from `getAuthCsrf`, `getSetupState`, `startTotpEnrolment` and `deleteSession`, which have no limiter. `getCurrentSession` is a revision 5 operation and keeps its revision 5 429: DEC-029 also names it, but revision 5 is locked and the draft must leave it unchanged, so DEV left it and recorded the conflict for the PO. Validation (DEC-029 on DEV-045 (b)): the password policy and invalid setup or enrolment confirmation codes are 400 `validation-error`; 422 is not used by identity operations. Sign-in failures stay the generic 401 `invalid-credentials`.

Emergency recovery has no operation (ADR-034 D9 r3: host terminal only); r2's `redeemRecoveryGrant` is withdrawn. The YAML draft for this table is [aegis-api-v1.rev6-draft.yaml](wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml) (DR-15). It is checked by `check-rev6.py`: OpenAPI 3.1 validity; every revision 5 element unchanged; the revision 5 convention rules with the pre-authentication set declared; and new pre-authentication rules (CSRF on every unsafe step, `no-store`, closed bodies, 429, no recovery operation) with mutations. Path segments use snake_case (`second_factor`) as the existing rules require, and `createSession` answers 200, because 202 is reserved for job references. Revision 5 stays authoritative. Identity operations answer 503 `identity-unavailable` when the relay attestation is missing or the key ring cannot open a secret (D7, D9).

The account-management slice (O2) adds `listSessions`, `revokeSession`, `deleteOtherSessions`, `changePassword` and the account operations. They are not in this draft.

**Compatibility and parity plan.**

- Revision 6 only adds operations, schemas and problem codes. Every revision 5 operation and schema is unchanged, so the contract's compatibility rules (open responses, open enums) hold.
- Existing contract tests run unchanged. New mutation tests cover each new operation's CSRF policy, `no-store` and problems.
- Schema parity (`schema_tests`) compares the drf-spectacular output with revision 6 for registered operations only. During the internal increments (§9) the operations are registered only in `apidev.urls`, and parity runs there. `aegis.urls` gains them only in O1.
- The digest file is updated with the PO lock.

## 7. Migrations, release manifest and suite entry points (F-047)

- **Graph and principals.** Verified by P-6 (**EXECUTED** on PostgreSQL 18.7, Compose pin): 16 migrations at the time (17 since I2, 18 since I3a with `identity.0003_host_recovery_events`, shape approved in DEC-029; `identity.0001` and `identity.0002` stay separate, DEC-029 on DEV-045 (c)), ownership and privileges as in ADR-034 "Migrations". The probe's model shapes are the starting point for `identity.0001`. Further identity tables (TOTP device, recovery codes, admission rows and key budgets, events; `credential_version`, `failed_streak` and `needs_reenrolment` on the account; r2's recovery grant table is withdrawn) are added to the same initial migration before the first release.
- **Manifest.** The first identity release lists all 18 (17 before I3a, 16 before I2) in `migrations` and `expand_safe`, with `non_atomic` empty. A CI check compares the manifest with `MigrationLoader.disk_migrations` (as `aegis.ops.state.artifact_migrations` does) and with `showmigrations --plan`.
- **Fresh, upgrade and restore plan:**
  1. Fresh install of the O1 release, the default for every suite section.
  2. Upgrade from the WP-003 baseline release (no migrations) to O1 through `aegisctl update`, with gate classification "expand-safe forward".
  3. Restore: `aegisctl` backup after enrolment, then restore into a fresh installation. The administrator signs in, and recovery codes still work with the restored key ring. Verification fails closed without the key ring, and with a ring from a later rotation than the dump (P-10).
  4. Rollback refusal: the baseline image on the O1 database is refused by the gate; the recovery path is the pre-update backup.
- **Suite entry points.** These numbers are free in `run-deployment-tests.sh`, whose existing sections are 00, 10, 15, 20, 25, 30, 35, 37, 38, 40, 45, 50, 55, 60, 65, 66, 68, 69, 70, 75, 80, 85, 90, 95 and 99:
  - `39-identity` (integrated mode: C-2, C-4, C-5d, C-8d, C-12, C-12b, C-12c, C-12r, C-13, C-15i), with `AEGIS_TEST_STOP_AFTER=39` added to the accepted values (DR-14 approved);
  - `67-identity-upgrade-restore` (C-14d);
  - `71-identity-relay` (after `70-relay-mode`: C-9, C-10 and C-12a in relay mode).

## 8. Operator procedures (to be written in docs/administration with O1)

1. **First start.** Run `aegisctl install` and `aegisctl up`. Then run `aegisctl enrol`, which prints the token on the terminal and the URL `https://<site>/setup`. Open the URL and type the token.
2. **Token lost or expired before enrolment.** Run `aegisctl enrol` again. The earlier token stops working at once.
3. **Lost authenticator.** Sign in with a recovery code and enrol a new device in the browser.
4. **Lost authenticator and codes, forgotten password, or locked-out administrator.** On the host, run `aegisctl identity recover <username>`. Type the new password twice (not shown; the command refuses if the terminal cannot hide it), add the shown TOTP secret to an authenticator, type one code, and store the new recovery codes. The command prints `outcome: recovered; sessions revoked at commit: N` when this attempt's commit is confirmed, or `outcome: not changed (<reason>)` when nothing was committed by it, in which case the command can be re-run. If it prints `outcome: unknown (…; attempt reference: R)`, the result of this attempt could not be established within the wait: do not re-run it; check it with `… recover <username> --check R` until the check reports `recovered` or `not changed`. `outcome`/`check: recovered, then changed again` means this attempt committed but the account's credentials changed again afterwards, so what it showed is no longer current. Exit codes: 0 recovered, 1 not changed, 2 usage, 3 unknown, 4 recovered then changed again. No browser step is needed.
5. **No usable administrator left.** `aegisctl identity recover --new-admin <username>`, with the same steps.
6. **Identity unavailable in relay mode** (readiness: `identity: unavailable (relay client address not configured)`). Recover credentials with step 4 if needed. Then run `aegisctl configure --relay-trusted-cidrs <cidrs>` with the operator proxy's source addresses as Caddy sees them; wildcard and over-broad ranges are refused. The proxy must append to `X-Forwarded-For` (nginx `$proxy_add_x_forwarded_for`). Readiness shows `identity: available` afterwards.
7. **Signed out by the admin source policy** (403 `source-not-allowed`). Recover credentials with step 4 if needed. Then run `aegisctl configure --admin-source-cidrs <cidrs>` including the address you sign in from; `0.0.0.0/0`, `::/0` and an empty value while the policy is enabled are refused. Disabling the policy is a separate, explicit `--admin-source-cidrs none` with a readiness warning.
8. **Key ring unavailable** (readiness: `identity: unavailable (key ring)`). Restore the key ring from the backup taken with the current database dump. If no usable ring exists, put the installation in maintenance and run `aegisctl identity keyring reset`: it refuses while the ring still works (`ring-usable`); otherwise it keeps the old ring aside, removes every TOTP secret, recovery code, session and pending sign-in, and prints `outcome: key ring reset; accounts to re-enrol: N; sessions revoked: M`. If it is interrupted, run it again: it finishes the same reset or reports `already-complete`. If it prints `outcome: unknown (attempt reference: <attempt>.<xid>)`, do not run it again before `--check <attempt>.<xid>` reports `committed` (then run it once more to activate) or `not changed`. If it prints `committed, not activated`, every credential is already revoked: correct the reported cause and run it again. If it prints `committed, activation not confirmed`, the new ring is already in place but writing it to disk could not be confirmed: correct the reported cause and run it again; it reports `activation confirmed` (or `already complete`) without revoking anything again. If it keeps printing `activation not confirmed (…; stage read-back)`, the new ring cannot be read: restore readability of the ring directory (storage, permissions, a damaged file) and run it again; it never starts a second reset by itself. Only if that ring is truly lost, run it with `--declare-lost <attempt>` (the attempt named in `.<ring>.reset-<attempt>.xid`): this performs one new reset and revokes every credential again. If it refuses with `ambiguous-state` because of an earlier attempt's leftover files, follow the review steps in ADR-034 D9 before running it again; nothing is deleted automatically. Host recovery refuses with `keyring-reset-incomplete` until the activation is done. The previous ring stays in `.<ring>.retired-<attempt>` (owner only) until you remove it; keep it if you may still restore its matching dump. Then run step 4 for each account. Internally implemented in I3c (DEV-054) as `python -m identity.keyring_reset_cmd`; the `aegisctl` wording follows with O1 (ADR-034 D9).
9. **Upgrade from a pre-identity release.** Run `aegisctl update` as usual (pre-update backup included). Setup is then open but needs `aegisctl enrol`. In relay mode without CIDRs, identity stays unavailable until step 6.
10. **Backups.** The identity key ring is part of the host backup set, never inside the database dump, with the same protection as other secrets. Restore the ring together with the dump from the same backup.

## 9. Slices (F-046)

**Internal increments I1–I3 (disposable, inaccessible to operators).** These carry the identity app, models, migrations, services and API views:

- I1: enrolment and accounts;
- I2: sessions, second factor and admission;
- I3: host recovery, key ring handling, the admin source policy and the client address.

They are registered only in a development URL configuration (since I1: `apidev.identity_urls` with `apidev.identity_settings`, so that `apidev.urls` stays the revision 5 parity set; neither is shipped in the image) and exercised by unit, PostgreSQL and schema tests. `aegis.urls` stays unchanged, so the packaged image exposes no identity operation. The release manifest does not change during the increments. Migrations exist only on the branch, and no image built for operators contains them. Each increment is submitted for review, but none is operator-facing.

**I1 as implemented (DEV-043).** The app lives in the internal package `backend/identity` (label `identity`), outside `src/aegis`, so the image's `COPY src/aegis/` cannot include it; it moves to `aegis.identity` at O1 with unchanged migration names. I1 delivers `identity.0001_initial` (account, enrolment row, interim events), the D1 services with rollback, the D3 password policy, the one-shot `python -m identity.enrol` command and the internal `getSetupState` view. The second-factor step of completion is an interface that only labelled test doubles implement until I2. Evidence and the revision-linked acceptance table: [wp-004-evidence/i1](wp-004-evidence/i1/README.md).

**I2 as implemented (DEV-045, COORD-20261221-PO-004).** Same package and development settings. `identity.0002` adds the TOTP device, recovery-code, password-verified context, session registry and admission tables (the planned first release lists 17 migrations; the PO kept the two identity migrations separate in DEC-029). DEV-046 corrected F-050 (first allocation of a new admission key serialised on the budget row, with the key rechecked under that lock) and F-051 (a non-ASCII key ring marker is unavailable, 503) ([I2 corrections](wp-004-evidence/i2/corrections/README.md)). Services `identity.totp`, `identity.keyring` (K1, with `cryptography` only in the separate hash-locked test environment `identity_tests/k1-env.sh`), `identity.admission` and `identity.signin`; the nine revision 6 operations other than `getSetupState` are internal views in `apidev.identity_urls`. The client address is `REMOTE_ADDR` as explicit trusted synthetic input until I3. Evidence, findings and the draft parity gaps: [wp-004-evidence/i2](wp-004-evidence/i2/README.md).

**I3a as implemented (DEV-047, COORD-20261221-PO-006).** Host recovery only, still internal: `identity.recovery` and `python -m identity.recover <username> [--new-admin]` against the development settings, with the real K1 ring. Covers AC-42, AC-43, AC-44, AC-48 and AC-49 at the service and terminal level (the `aegisctl`/container part of AC-42 and the operator wording of §8 step 4 follow with O1). `identity.0003` adds the two D10 host-recovery event actions (PO decision). DEV-048 (COORD-20261221-PO-007) corrected F-052 (hidden input fails closed, secret-free test diagnostics), F-053 (known rollback, confirmed success and unknown result with reconciliation and `--check`; §8 wording now implemented) and F-054 (re-enrolment serialised with recovery): [corrections](wp-004-evidence/i3a/corrections/README.md). DEV-049 (COORD-20261221-PO-008) correlates the result to the exact attempt (reference in the event `request_id`, transaction status with a bounded wait, `--check <reference>`; F-053) and makes the second-factor step lock the account first (F-055): [corrections 2](wp-004-evidence/i3a/corrections-2/README.md). The rest of I3 (key ring reset, admin source policy, client address) is not assigned. Evidence: [wp-004-evidence/i3a](wp-004-evidence/i3a/README.md).

**I3c as implemented (DEV-054, COORD-20261222-PO-002, DEC-029).** Host-only key ring reset and the recovery guard, still internal: `identity.keyring_reset` and `python -m identity.keyring_reset_cmd` with the real K1 ring, plus `identity.0004` (19 migrations). Rules in ADR-034 D9 ("I3c implemented") and D10 (marker retention). Covers the service and terminal level of AC-47 and AC-60; C-12c (section 39) stays planned for O1. Evidence: [wp-004-evidence/i3c/reset](wp-004-evidence/i3c/reset/README.md). F-060/F-061 corrected under COORD-20261222-PO-006 (classification of every leftover attempt before any removal; "activation not confirmed" after the rename, exit 5 with the failed stage as DEC-029 requires): [i3c/corrections](wp-004-evidence/i3c/corrections/README.md).

**I3b as implemented (DEV-050, COORD-20261221-PO-010).** Client address and administrator source policy in the internal profile only: `identity.boundary` (header-only client address, start-up validation of mode, attestation, relay CIDRs and admin CIDRs, source policy before admission), the unattested-relay behaviour decided in DEC-029 (fixed 503 without invoking handlers, 401 for `getCurrentSession`, readiness reason), and a fixture run behind real Caddy in integrated and mTLS relay mode with an nginx operator proxy (`identity_tests/caddy_boundary.py`, also in CI). Covers AC-30 to AC-34 at the fixture level; AC-35 (installer), AC-45/AC-46 (`aegisctl configure`) and the IPv6 overlay stay with O1/O3. The product Caddyfile, compose file and `aegisctl` are unchanged. Evidence: [wp-004-evidence/i3b](wp-004-evidence/i3b/README.md).

**I3b corrections (DEV-051, COORD-20261221-PO-011).** F-056: session resolution no longer records activity; `signin.record_activity` runs only for requests the boundary admitted (ADR-034 D5 note). F-057: one valid client address is required on every credential and session operation with or without a policy; the policy is CIDR membership only (D7 note). The denial evidence compares values (admission attempts per key and budget usage on seeded existing rows, context attempts, events, streaks, devices, codes, session activity) in the unit tests and the real-Caddy fixture, which now also signs a synthetic administrator in and uses the session through a Caddy without the overwrite and from outside the policy. The O1 peer-verification and N2-guard proposal is in ADR-034 D7 (DEC-029 (a)). Evidence: [wp-004-evidence/i3b/corrections](wp-004-evidence/i3b/corrections/README.md).

**Isolated proxy verification (DEV-068, COORD-20261222-PO-021).** The DEC-029 D7 peer comparison, deterministic edge allocation and `caddy adapt` guard implemented in the internal profile and disposable Compose fixtures (ADR-034 D7 note; [proxy-peer evidence](wp-004-evidence/proxy-peer/README.md)). Not yet in `aegisctl`, the bundle or the product proxy; O1 remains a separate decision.

**I3b accepted in isolation (COORD-20261221-PO-012) at `4150fff9a53b…`; I3c discovery (DEV-053).** Key ring reset proposal in ADR-034 D9 with an executable disposable probe ([i3c](wp-004-evidence/i3c/README.md)); migration proposal `identity.0004` (two event actions); D5/D8 activity definition stated in code comments and `identity_tests/test_activity_definition.py`; D7 O1 decision recorded; Ctrl-C timeout cause established (lost wake-up in the terminal read, correction proposed). No product reset implementation, migration, installer or proxy change.

| Slice | Scope | Acceptance (§4) | Gate |
|---|---|---|---|
| **O1 — first operator-facing slice** | I1–I3 registered in `aegis.urls`; contract revision 6 (§6); enrolment (D1); accounts and passwords (D2, D3); mandatory TOTP and recovery codes (D4, K1 subject to adoption); sessions with idle and absolute expiry (D5); admission (D6); client address in both modes with relay refusal (D7); admin source policy (D8); host-terminal emergency recovery, policy repair and key ring reset (D9); interim events (D10); `aegisctl enrol`, `identity recover`, `identity keyring reset`, `configure --relay-trusted-cidrs`, `configure --admin-source-cidrs`; K1 OpenSSL inventory in the image SBOM; suite sections 39, 67, 71; operator documentation | AC-01–AC-07, AC-10–AC-18, AC-20–AC-25, AC-30–AC-35, AC-40–AC-49, AC-50–AC-52, AC-60, AC-61 | PO approval of ADR-034 r3; contract revision 6 lock; K1 dependency decision (human owner) or an approved alternative; I1–I3 reviewed |
| **O2 — account and session management** | Additional accounts by invitation; password change; list and revoke sessions; sign out everywhere; configurable policy bounds | AC-26 | O1 accepted |
| **O3 — evidence consolidation** | SEC-007 regression set; both architectures; IPv6 overlay for sections 39 and 71 (including AC-34 for IPv6); performance of per-request session lookup | All, on the candidate | O1, O2 |

## 10. Evidence plan and commands

**EXECUTED** = run for this revision, with the result. **PLANNED** = the file, test or section does not exist yet.

| ID | Purpose | Status | Command and result |
|---|---|---|---|
| P-1 | Completion race | **EXECUTED** (DEV-040; again in CI) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/enrolment-race.py "<DSN>" 16 20`: PASS |
| P-2 | Client address, both modes | **EXECUTED** (DEV-040) | `bash docs/architecture/wp-004-evidence/probes/client-address/run.sh <caddy pin> nginx:1.29-alpine python:3.14-slim-trixie`: 11/11 PASS |
| P-3 | TOTP reference | **EXECUTED** | `python3 -I docs/architecture/wp-004-evidence/probes/totp-reference.py`: 35 checks PASS plus the overall PASS line |
| P-4 | F-044 issue/reissue/completion | **EXECUTED** (local; CI `backend-postgres`) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/enrolment-lifecycle.py "<DSN>" 50`: 50/50 rounds PASS (40 ended completed: 20 before any reissue, 2 between reissues with later reissues refused, 18 after all reissues; 10 ended open with only the last token valid); 3 design interleavings PASS; 2 controls reproduced the anomalies |
| P-5 | F-045 admission | **EXECUTED** (local; CI) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/throttle-admission.py "<DSN>"`: 8 PASS plus 4 controls (naive count-then-record over-admits; legacy whole-table assertion, whole-table cap and wall-clock window detected). Since F-081 (DEV-084) every statement takes an explicit instant, so the result no longer depends on when the probe runs ([F-081](wp-004-evidence/f081/README.md)) |
| P-6 | F-047 migration graph | **EXECUTED** (local; CI) | `bash ../docs/architecture/wp-004-evidence/migration-probe/run.sh <postgres container>` from `backend/`: 12 checks PASS (makemigrations check, manifest names, fresh, baseline, upgrade, ownership, privileges, restore; the plan is printed) |
| P-7 | K1 lifecycle and packaging | **EXECUTED** locally (amd64); CI `k1-probe` on amd64 and arm64 | `pip install --only-binary=:all: --require-hashes -r k1-probe/requirements.txt && python3 -I k1-probe/k1_probe.py` in the product base image: 14 checks PASS (amd64). `pip-audit --strict --require-hashes --disable-pip -r k1-probe/requirements.txt`: no known vulnerabilities |
| P-8 | F-045 hard window (r3) | **EXECUTED** (local; CI `backend-postgres`) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/admission-window.py "<DSN>"`: 7 PASS. Completion during an 8 × 8 attack keeps account starts at 10; r2 control 12 to 13; address 30 reservations (starts ≤ 30); context 5 checked with 6 account slots; key bound 200 + 1 per kind; window boundary 10 + 10; failure streak separate. F-097 (PO-008, DEV-097): parts 1 and 2 order the work by an explicit bounded synchronisation point (event after the legitimate reservation, 20 s bound) instead of a sleep; 5 ordered runs per case with order, wait, completion and counters reported, and a competitors-first negative control per case |
| P-9 | F-046 host recovery (r3) | **EXECUTED** (local; CI `backend-postgres`) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/host-recovery.py "<DSN>"`: R1 to R7 PASS (relay unavailable, source denied, lost authenticator, key ring unavailable, abort before commit, race with an in-flight sign-in, pty secret hygiene) |
| P-10 | K1 runtime image (r3) | **EXECUTED** locally (amd64, steps A and B); CI `k1-image-probe` on amd64 and arm64 (all steps, run 50669136232) | `bash docs/architecture/wp-004-evidence/k1-image/run.sh <out>`: lifecycle as UID 10001 PASS; Syft does not catalogue the bundled OpenSSL 4.1.1; inventory component scanned (control 3.0.0: 83 matches; 4.1.1: none); the probe adds no matched component; SEC-009 gate fails only on the base image's CVE-2026-150246 (shadow), already fixed in the product image by `debian-updates.txt` |
| P-11 | Contract revision 6 YAML draft (DR-15) | **EXECUTED** (local; CI `backend-postgres`) | `uv run --locked python -I ../docs/architecture/wp-004-evidence/contract-rev6/check-rev6.py` from `backend/`: OpenAPI 3.1 valid; revision 5 unchanged; revision 5 conventions and revision 6 pre-authentication rules PASS; 7 mutations caught |
| C-1 | Setup API | **PLANNED** | `cd backend && uv run --locked pytest tests/identity/test_enrolment.py tests/identity/test_setup_api.py` |
| C-2 | Clean enrolment, browser, leak scan | **PLANNED** | `AEGIS_TEST_STOP_AFTER=39 bash deploy/tests/run-deployment-tests.sh` (section `39-identity`; browser variables as section 38) |
| C-3 | Completion race in product code | **PLANNED** | `AEGIS_TEST_PG_DSN=<DSN> uv run --locked pytest tests/identity/test_enrolment_race.py` (32 threads × 50 rounds plus naive control) |
| C-3a | Reissue and rollback in product code | **PLANNED** | `AEGIS_TEST_PG_DSN=<DSN> uv run --locked pytest tests/identity/test_enrolment_lifecycle.py` (P-4 scenarios against the product service functions) |
| C-4 | Completion race over HTTP | **PLANNED** | Section 39: `deploy/tests/identity-client.py race --workers 16 --rounds 10` |
| C-5 | Admission in product code | **PLANNED** | `AEGIS_TEST_PG_DSN=<DSN> uv run --locked pytest tests/identity/test_admission.py` (CC-1 to CC-11, using P-8's scenarios against the product service functions) |
| C-5d | Admission over HTTP, 2 workers | **PLANNED** | Section 39: `identity-client.py burst --account <synthetic> --attempts 64 --concurrency 16`, judged as at most 10 started per window via event counts |
| C-6 | TOTP and sealing | **PLANNED** | `uv run --locked pytest tests/identity/test_totp.py tests/identity/test_sealing.py` |
| C-7 | Sessions and CSRF | **PLANNED** | `uv run --locked pytest tests/identity/test_sessions.py tests/api/test_boundary.py` |
| C-8 / C-8d | Revocation and expiry | **PLANNED** | `uv run --locked pytest tests/identity/test_revocation.py`; section 39 `identity-client.py revoke-check --workers 2` and expiry with a test-only short idle limit |
| C-9 | Client address | **PLANNED** | Section 39 (integrated) and section 71 (relay): the P-2 matrix against the product Caddyfile, address-keyed admission and the admin source policy (O1) |
| C-10 | Installer validation and relay refusal | **PLANNED** | `python3 -I deploy/tests/aegisctl-test.py -k relay_cidrs`; section 71 without CIDRs: identity unavailable, readiness reason |
| C-11 | Recovery codes | **PLANNED** | `uv run --locked pytest tests/identity/test_recovery_codes.py` |
| C-12 | Host emergency recovery | **PLANNED** | Section 39: `aegisctl identity recover <synthetic>` driven on a pseudo-terminal by `deploy/tests/identity-recover-tty.py` (P-9 R7 technique); earlier sessions 401; old TOTP and codes refused; leak scan; `--new-admin` |
| C-12a | Recovery with relay identity unavailable | **PLANNED** | Section 71: relay installation without CIDRs → web 503 `identity-unavailable`; host recovery; wildcard repair refused; valid repair; sign-in with new credentials |
| C-12b | Recovery with source denied | **PLANNED** | Section 39: `AEGIS_ADMIN_SOURCE_CIDRS` excluding the suite client → 403; host recovery; wildcard repair refused; repair; sign-in; another address still 403 |
| C-12c | Key ring unavailable | **PLANNED** | Section 39: remove the ring mount → 503; `aegisctl identity keyring reset`; all sessions 401; re-enrolment by host recovery |
| C-12r | Recovery races sign-in | **PLANNED** | `AEGIS_TEST_PG_DSN=<DSN> uv run --locked pytest tests/identity/test_recovery_race.py` (P-9 R6 against the product functions) |
| C-13 | Leak scan and events | **PLANNED** | Section 39 canary grep over all container logs; `uv run --locked pytest tests/identity/test_events.py` |
| C-14 / C-14d | Migrations | **PLANNED** | CI manifest-vs-graph check; section 67 fresh/upgrade/restore/rollback-refusal |
| C-15 | K1 in product | **PLANNED** (after a dependency decision) | Restore with and without the key ring, and with a ring from another time, in section 67 |
| C-15i | Bundled OpenSSL in the app SBOM | **PLANNED** (after a dependency decision) | Image build adds the inventory fragment (P-10 step C); section 90 checks the component, scans the merged SBOM, runs the old-version control and the SEC-009 gate |

Not verified in this revision: product identity code (none exists), IPv6 identity, browser flows, operator proxies other than nginx, more than one app replica, the real `aegisctl` commands (P-9 models them), and K1 sealing inside P-9 (a stand-in; K1 itself is P-7/P-10).

## 11. Decision status

PO-010 (DECISION_LOG.md, "DEC-029 — WP-004 corrected discovery review") disposed:

- DR-12: F-044 and F-047 directions accepted; ADR-034 r2 and I1–I3 deferred until F-045/F-046 are resolved.
- DR-13: K1 stays preferred; the recommendation is deferred until exact-wheel image SBOM and scan evidence, notices, update ownership, non-root key access and restore are shown.
- DR-14: approved (sections 39, 67, 71; stop point 39).
- DR-15: approved drafting revision 6 YAML additively for PO review. Revision 5 stays authoritative; no route registration.

Open requests:

| ID | Question | DEV recommendation |
|---|---|---|
| DR-16 | Approve ADR-034 r3 (D6 hard window, D9 host-terminal recovery) and with it I1–I3 (development URL configuration only) | Approve |
| DR-17 | Remove the r2 browser recovery grant and keep emergency recovery host-only (D9); self-service stays with recovery codes | Approve |
| DR-18 | Move the admin source policy (D8) into O1, as F-046 requires source-denied recovery in O1 acceptance | Approve |
| DR-19 | K1: with P-7 and P-10, recommend `cryptography` 51.0.1 to the human owner, **with** the explicit OpenSSL inventory (C-15i) as a condition. Decide only after the P-10 CI results show the scanner assesses the component | Recommend, conditional on C-15i; the P-10 control passed on both architectures |
| DR-20 | Revision 6 YAML draft ([aegis-api-v1.rev6-draft.yaml](wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml)) for review against §6 | Review; lock only with O1 |

## 12. Remaining risks

- RSK-023 stays High until O1 evidence is reviewed.
- The P-4 random rounds hit the "completion between reissues" interleaving 2 times in 50. The deterministic interleavings cover that ordering exactly. The product tests (C-3a) repeat both.
- A known username can be held at its admission limit for as long as an attack lasts (T-25). This is the accepted cost of a hard limit, bounded by the window. The admin source policy and host recovery mitigate it.
- Host recovery cannot be used remotely by design. An operator without host access cannot recover, which matches ADM-002's host-trust model.
- The `cryptography` wheel bundles OpenSSL. Its fixes follow `cryptography` releases. Syft does not catalogue it (P-10), so scan coverage depends on the explicit inventory (C-15i).
- Host trust (TB-8) covers recovery. Every use and every aborted attempt is recorded.
- Independent expert review of the authentication and cryptography design is not available to DEV (AGENTS.md section 6).
