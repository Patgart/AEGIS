# DEC-083 isolated full-build candidate (COORD-20261226-PO-002)

DEV, 2026-12-26 (DEV-101). DEC-083 authorised, without another planning review, an isolated
full-build candidate of the reviewed identity chain: migrations through `identity.0005` and the
invalidator, the verified read-only key ring mount with explicit initialisation, a terminal-only
setup-token wrapper over the existing enrolment service, installer-validated source
configuration, browser setup and sign-in routes, and a same-origin transport limited to the
reviewed identity operations under `/api/v1`. Revision 5 stays public, the normal build stays
unchanged, jobs and protected operations stay disabled, nothing is activated publicly and no
revision 6 contract is locked. This page records what was built, how it is proven and what
remains before any activation decision.

## 1. What the candidate is

| Part | Where | What it does |
|---|---|---|
| Candidate shell | `frontend/src/candidate/` (`main.tsx`, `CandidateShell.tsx`, `transport.ts`, `candidate.css`, `locales/en.json`, `index.html`) | Routes `/setup` and `/sign-in` with the unchanged `SetupView` and `SignInView`; every other path shows the shell only with a session. On each load the shell asks the server (`GET /api/v1/session`, `GET /api/v1/setup`): signed out with setup open → `/setup`; signed out with setup complete → `/sign-in`; signed in → the shell with a session bar (`role=region`, "Your session") and sign-out. An unavailable server shows a retry state, never a guessed session. |
| Restricted transport | `frontend/src/candidate/transport.ts` | The only network code of the candidate (the one reviewed exception to the shell's no-network lint rule, disabled for that one line). Exactly the ten identity operations of the revision 6 draft (`GET /api/v1/auth/csrf`, `GET /api/v1/setup`, `POST /api/v1/setup/token`, `POST /api/v1/setup/complete`, `GET`, `POST`, `DELETE /api/v1/session`, `POST /api/v1/session/second_factor`, `POST /api/v1/session/totp`, `POST /api/v1/session/totp/confirm`); relative paths; `mode: same-origin`, `credentials: same-origin`, `cache: no-store`, `redirect: error`. Anything else throws before a request is made. No storage of any kind. |
| Candidate build | `frontend/scripts/build-identity-candidate.mjs <out>` | Vite with the candidate entry, outside `dist/`; then the normal `check-build.mjs` checks (CSP-compatible output, no inline script, notices, component record) on the output. `npm run build` is byte-identical to before (checked). |
| Candidate image | `deploy/candidate/Dockerfile`, `deploy/candidate/aegis-candidate-serve` | `FROM` the product image built by `deploy/release/build-image.sh` from the same checkout with the candidate shell as its frontend, plus `backend/identity` and `backend/apidev`; `DJANGO_SETTINGS_MODULE=apidev.candidate_settings`; labelled `org.aegis.candidate` and version `candidate`. |
| Candidate settings | `backend/apidev/candidate_settings.py`, `candidate_release_manifest.json`, `attestation.py` | The identity profile (`apidev.identity_settings`), the 20-migration manifest through `identity.0005`, the client-address attestation derived from the installer's rendering (rule moved unchanged from the test fixture into `apidev.attestation`; the fixture re-exports it), the source policy as rendered (empty = none). |
| Candidate bundle | `deploy/candidate/patch-bundle.py` | A scratch copy of the product bundle; only the app service gains `AEGIS_CLIENT_TRUST`, `AEGIS_RELAY_TRUSTED_CIDRS`, `AEGIS_ADMIN_SOURCE_CIDRS` and the read-only bind of `<home>/identity/store/keyring`. Every edit must match exactly once. |
| Build and signing | `deploy/candidate/build-candidate.sh` | build-image.sh → candidate layer → patched bundle → `build-release.sh` (aegis-release/1), signed with the suite's throwaway key. Built by `run-deployment-tests.sh` for groups `all` and `identity`; CI builds the shell in `deploy.yml` (`AEGIS_TEST_IDENTITY_CANDIDATE_DIST`). Never published. |
| Installer | `deploy/bundle/aegisctl` | `identity setup-token` (terminal only, host-generated token, only its SHA-256 reaches `python -m identity.enrol issue`; replaces an earlier token; exit 3 once setup is complete); `identity source-policy` (show, `--set`, `--clear`) and `init --admin-source-cidrs`, validated with the app's rule before anything is written; `AEGIS_ADMIN_SOURCE_CIDRS` is a known configuration key validated on every load. Runbook: [updates-and-recovery §4c](../../../administration/updates-and-recovery.md). |

No second authentication implementation, no fixture bypass, no new API operation, schema,
trust-model element or dependency: the candidate runs the same `identity` package, migrations and
views as the reviewed fixture. Jobs and protected operations are not routed (404).

## 2. Proofs

Suite section 88 (`deploy/tests/identity-integration.sh`) installs the candidate with the real
installer in three disposable installations; the other installations (V to Z) keep the test
fixture `fidentity`, which carries the same identity package.

| Installation | Proves on the candidate |
|---|---|
| I (integrated) | Product release first (revision 5 public, identity 404), then `aegisctl identity init` and `update candidate`: 20 migrations applied, ownership and privileges, setup open with no token; setup race (16 contexts, 16 concurrent completions, one administrator); token expiry and replacement; sessions, MFA, revocation, replay, idle expiry; source policy through `aegisctl identity source-policy` (wildcard, `::/0`, host bits, empty and garbage refused before writing; a set policy admits one client and refuses another before admission); invalid policy and wrong attestation refuse start-up; admission and throttling; the real browser's Origin and Sec-Fetch-Site; integrated client address; recovery limit back to the product (I10). |
| R (relay) | Relay mode without and with validated operator ranges (identity unavailable / available), TLS to the relay port, browser through the operator proxy, relay client address, concurrent wrong codes, recovery code, source policy in relay mode, unavailability with a live session, absolute expiry. |
| U (integrated, dual stack) | Interruption: `update candidate` killed at the locked migration; start and recover refused while open; `resolve` restarts the product release (nothing migrated); the update then completes. `identity setup-token` refused without a terminal, issued, replaced; the routed pages in a real browser with nothing intercepted (below); setup-token refused (exit 3) once complete; source policy over 127.0.0.1 and [::1]; recovery code; `update fidbroken` (RESTORE_REQUIRED) and `recover` (backup and key ring pairing restored, sessions invalidated before serving); sign-in afterwards; update back to the product refused; throttling. |

Browser checks of installation U (`deploy/tests/browser-identity-ui.mjs … candidate`; the
section 38 browser runtime with F-035 isolation, server key pinned by SPKI):

| Phase | Checks |
|---|---|
| setup (32) | The installation serves the shell with the product CSP (`default-src 'none'`, `script-src 'self'`, `connect-src 'self'`); `/findings` signed out leads to `/setup`, no navigation without a session; the replaced token refused (`setup-unavailable`); wrong token, common password, wrong code as translated, announced, focused errors; accessibility of every step; recovery codes once; no secret left in the page; CSRF rotation and refetch; Origin and Sec-Fetch-Site are the browser's own on every unsafe request; `__Host-` cookie flags; continue to the shell; nothing stored by the client (Web Storage, IndexedDB, service workers, Cache Storage; the only script-readable cookie is the server's `csrftoken`); sign-out revokes, replay refused with the AEGIS-Session challenge. |
| sign-in (18) | `/setup` leads to `/sign-in` once setup is complete; signed in, `/sign-in` leads to the shell; stale CSRF → `csrf-failed` before the credential check; keyboard-only; rotation; nothing stored; revocation. |
| denied (7 each) | Source not allowed (`403 source-not-allowed`) shown, no session, over 127.0.0.1 and [::1] under `192.0.2.1/32`; over the family the policy excludes. |
| allowed (8 each) | Sign-in admitted over the family the policy names (the ingress subnet of that family), session bar, sign-out and replay. |
| recovery (17) | Recovery code → TOTP re-enrolment only; new secret (manual entry) and codes; the replaced authenticator refused, the new one signs in. |
| throttle (6) | An unknown account until `429 too-many-attempts` with a numeric `Retry-After`; the wait shown in minutes, announced; accessible. |

All observed responses go to the parity check (P) against the revision 6 draft, with the other
installations' observations.

Local evidence (this container has no IPv6 kernel support, so U ran IPv4-only with the IPv6 steps
recorded NOT RUN; CI runs dual stack): [local-section88-U-ipv4.log](logs/local-section88-U-ipv4.log),
101 checks passed (setup 32, sign-in 18, denied 7, allowed 8 ×2, recovery 17, throttle 6),
canary scan clean, no mismatch. The exact-head CI matrix is in the handoff accounting.

## 3. What this does not change

- Revision 5 stays the public contract; the product image, settings, routes and bundle are
  unchanged; `npm run build` output is byte-identical; jobs and protected operations stay 404.
- §88 and §90, both OpenSSL inventories and the scans run as before; the candidate image is an
  additional, disposable image in section 88 only.
- Recovery semantics are unchanged (ADR-033 decisions 9 to 11, ADR-034 D5/D9; DEC-076/082).

## 4. Remaining activation gaps

1. A PO decision to route identity in the product build (public activation) and to lock revision 6;
   both are excluded here.
2. The product's other views have no session yet: they stay behind the candidate's shell, which
   shows only the session bar (WP-005 permissions are out of scope).
3. The CSRF cookie is Django's non-HttpOnly `csrftoken` (as reviewed); the client never stores it.
4. Accessibility is a structural check (labels, names, alerts, focus, keyboard), not a full WCAG
   audit; translation readiness is shown by keys and the English catalogue only.
5. Key ring rotation and off-host key backup are not built (ADR-034 D4, WP-009).

## 5. Handoff record (DEV-101)

**Contract digest.** No contract file changed in this assignment. Revision 6 draft
[`aegis-api-v1.rev6-draft.yaml`](../contract-rev6/aegis-api-v1.rev6-draft.yaml) SHA-256
`06dbd41ed444aa7c886b52ef669a79f1c29efc576342c7859796435c85eb5c09` (unchanged since `2f94714`),
`check-rev6.py`: PASS. The candidate transport's ten operations are that draft's identity
operations; every response observed in installations I, R and U goes to the parity check (P).

**Measured cost.** Run 51919120620 (`0320e74`): 182.3 job minutes (DEV-100 handoff run: 177.9),
wall 34.2 min, longest job amd64 identity 33.7 min (DEV-100: 31.7). Per job:
dev-101.md section 1.

**Acceptance map** (corrected in DEV-102 for PO-003 F-106: ADM-020 is the source restriction and
login rate limit requirement, and ADM-001 now rests on fresh installations; the DEV-101 version
listed custody under ADM-020).

| Reference (REQUIREMENTS.md) | Evidence |
|---|---|
| ADM-001 secure first-start enrolment, automatic service initialisation, browser setup wizard; T: clean install and enrolment race | Fresh installations without a prior product install ([fresh-install.md](../po003/fresh-install.md)): F (custody bootstrap required before install, interrupted ring init and install with retry, setup token replacement, 16 concurrent completions with exactly one administrator), G (interrupted install with `aegisctl start`, browser enrolment: setup 32 and sign-in 18 checks). Upgrade path: I (race, expiry, replacement), U2 to U4 |
| ADM-002 local accounts, TOTP MFA, session policies, emergency local administrator; T: login, MFA, revocation, recovery | F6 and I4 (rotation, TOTP re-enrolment, revocation, replay, sign-out, signed-out cookie 401); R (idle and absolute expiry); U and G sign-in (stale CSRF, keyboard-only, AEGIS-Session challenge after sign-out); U6 (recovery code, re-enrolment); `aegisctl identity recover` (I, runbook 4c) |
| ADM-020 restrict administrative access by source IP, rate-limit login attempts; T: trusted proxy and spoofed header cases | I5 (`aegisctl identity source-policy`, refused values, 403 before admission), U5 (denied and allowed over 127.0.0.1 and [::1]), installer and app rule agreement (25 cases); I and U8 throttling (429 with numeric Retry-After); R (relay trusted ranges, relay client address), spoofed forwarding headers (I spoof), integrated client address |
| Custody and recovery (DEC-082, ADR-034 D4/D9, SEC-002/003, DOD-010) | Z1 to Z9 (F-103/F-104, custody.md section 8); F1 (install refused without a ring, interrupted init resumed); U1 (killed at the locked migration, start and recover refused, resolve, completed update); U7 (`update fidbroken` RESTORE_REQUIRED, `recover` with ring pairing, sign-in afterwards, update back to the product refused); I10 |
| Relay and integrated modes | R (relay, with and without operator ranges); I, U, F and G (integrated) |
| Real browser, accessibility, translation readiness, no browser credential persistence | U and G phases (section 2 table): CSP, route guards, keyboard, labels and alerts, focus, Origin and Sec-Fetch-Site, nothing stored |
| No external calls, CSP and no-network rule outside the candidate | transport limited to ten same-origin operations, everything else throws; normal build byte-identical; section 90 and both OpenSSL inventories unchanged; canary scans clean |
| SEC-009 scan evidence (F-105) | [scan-review.md](../po003/scan-review.md): applicability probes in sections 38, 88 U and 90, the exact candidate image scanned in section 88 U9 |
| SEC-009, DOD-017 case evidence (F-100) | dev-101.md sections 2 and 3; dev-102.md |

**Not proven here.** Real port 443 and a public certificate; a product release that routes
identity; WP-005 permissions; key rotation and off-host key backup (section 4).
