<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 identity in the standard product build (COORD-20261226-PO-004, DEC-085)

DEV, 2026-12-26 (DEV-103). For PO review of actual product parity (DEC-079/085). Nothing is
activated publicly; revision 5 stays the authoritative contract; revision 6 is staged, not
locked; no merge, release or production operation. Run numbers, cost and the case manifest are in
[dev-103.md](../../deploy-accounting/dev-103.md).

## 1. What the standard product now is

The DEC-083 candidate proved the chain on a disposable layer over the product image. DEC-085
authorised one product integration change; the product release itself now carries identity, and
the candidate build is removed (`deploy/candidate/`, `apidev/candidate_settings.py`, its manifest,
`frontend/src/candidate/`, `frontend/scripts/build-identity-candidate.mjs`).

| Part | Product file | What it does |
|---|---|---|
| Settings | `backend/src/aegis/settings.py` | Installs `identity`, `django.contrib.auth`, `contenttypes` and `sessions`; `AUTH_USER_MODEL = identity.Account`; the digest-keyed session store (`identity.sessionstore`, `identity.0005`) with the `__Host-aegis_session` cookie (Secure, HttpOnly, SameSite Lax, path `/`, 12 h); key ring directory and budget; D7 client address from `AEGIS_CLIENT_TRUST` and `AEGIS_RELAY_TRUSTED_CIDRS` (`identity.attestation.derive`, an inconsistent pair refuses start-up); D8 `AEGIS_ADMIN_SOURCE_CIDRS`; password validators (similarity, length 12, common). |
| Routes | `backend/src/aegis/urls.py` | The eight identity paths of revision 6 (csrf, setup state, token, completion, session, second factor, TOTP start and confirm); `/readyz` adds the identity member. Jobs and every other protected operation stay unregistered (404). |
| Start-up | `backend/src/aegis/wsgi.py` | `identity.boundary.current()` at import: integrated mode without peer attestation, or an invalid relay or source configuration, refuses to start; relay without ranges or no peers leaves identity unavailable. |
| Manifest | `backend/src/aegis/release_manifest.json` | Release `0.1.0.dev1` (was `0.1.0.dev0` without migrations): the 20 expand-safe migrations auth ×12, contenttypes ×2, identity 0001 to 0005, sessions 0001. |
| Image | `deploy/release/build-image.sh`, `deploy/image/Dockerfile` | `backend/identity` is shipped root-owned at `/app/src/identity` (not `apidev`). The package keeps its top-level name so the host commands `python -m identity.*` that `aegisctl` runs and the migration names stay unchanged (ADR-034 DEC-085 note). |
| Bundle | `deploy/bundle/compose.yaml` | The app receives `AEGIS_CLIENT_TRUST` (required), `AEGIS_RELAY_TRUSTED_CIDRS`, `AEGIS_ADMIN_SOURCE_CIDRS` (all rendered by `aegisctl`) and the key ring read-only at `/run/aegis-identity-keyring`; no fixture patch. |
| Frontend | `frontend/src/identity/IdentityShell.tsx`, `transport.ts`, `main.tsx` | The normal build serves the identity shell: routed `/setup` and `/sign-in`, the session bar, sign-out; the transport is same-origin and limited to the reviewed identity operations (everything else throws); translation keys in `en.json` (`identity.*`, `session.*`). |
| Host commands | `backend/identity/{enrol,keyring_check,keyring_reset_cmd,recover}.py` | Default to the product settings (`aegis.settings`) instead of the test profile. |

Unchanged: `aegisctl` (custody, setup token, source policy, invalidation, journal, exit codes),
`identity` behaviour and migrations, Python and npm locks, image pins and base image. The test
profiles (`apidev.identity_settings`, `apidev.settings`) are now thin layers over the product
settings.

## 2. Revision 6 staging and compatibility

- `backend/contracts/openapi/staged/aegis-api-v1.rev6.yaml` is a byte copy of the reviewed draft;
  `aegis-api-v1.rev6.yaml.sha256` records `06dbd41ed444aa7c886b52ef669a79f1c29efc576342c7859796435c85eb5c09`.
  `check-rev6.py` (now taking the file as an argument) passes on the staged copy.
- `backend/tests/test_contract_rev6_staged.py`: the staged copy equals the draft and its digest;
  the served `/api/v1` routes and view methods are exactly the staged operations minus `listJobs`,
  `getJob` and `cancelJob` (11 operations).
- `backend/schema_tests/test_parity.py`: the generated served set (revision 5 plus identity) is a
  subset of the staged revision 6.
- `backend/tests/test_openapi_contract.py`: revision 5 checks unchanged and authoritative; jobs are
  not served.
- Runtime closure smoke (`apidev/runtime_smoke.py`, CI `backend checks`): with exactly the image's
  runtime packages and what `aegisctl` renders for integrated mode, `GET /api/v1/session` is `401
  unauthenticated` with the `AEGIS-Session` challenge, jobs and schema `404`, `/readyz` reports
  identity unavailable without proxy peers, pagination is not loaded.

## 3. Criterion-by-criterion evidence map

Section 88 installations (identity group of the deployment suite, both architectures):
I integrated upgrade, R relay upgrade, U real browser and dual stack upgrade, F fresh install,
G fresh install with a browser, V to Z fixture releases for the store transition, invalidation and
custody (unchanged). "Upgrade" means from the accepted pre-integration product `0.1.0.dev0`
(built by its own `build-image.sh` and signed with its own bundle from `4b7d1b2`) to the standard
product `0.1.0.dev1`; "fresh" means an empty installation whose first release is the product.

| Criterion | What is required | Evidence in the standard product |
|---|---|---|
| ADM-001 / AC-ADM-001 | Secure first-start enrolment, automatic service initialisation, browser setup wizard; T: clean install and enrolment race | F: install refused before `identity init` (exit 5, nothing created), interrupted init and install with retry, open setup with no token and no account, terminal-only setup token with replacement, 16 concurrent completions and exactly one administrator. G: interrupted install completed by `start`, browser setup on the routed `/setup` and sign-in. I: upgrade, then setup race, expiry and replacement. U2 to U4: browser setup and sign-in after the upgrade. |
| ADM-002 / AC-ADM-002 | Local accounts, TOTP MFA, password and session policies, emergency local administrator independent of SSO; T: login, MFA, revocation, recovery | Password validators in the product settings (common password refused in the browser, U3). F6 and I4: rotation, TOTP enrolment and re-enrolment, revocation, replay, sign-out, signed-out cookie 401. R: idle and absolute expiry. U6: recovery-code sign-in and re-enrolment. `aegisctl identity recover` on the terminal (I, runbook 4c). Identity tests (610, real PostgreSQL) for D1 to D9. |
| ADM-020 / AC-ADM-020 | Restrict administrative access by source IP, rate-limit login attempts; T: trusted proxy and spoofed header cases | I5: `aegisctl identity source-policy` (refused values, 403 `source-not-allowed` before admission); U5: denied and allowed over 127.0.0.1 and [::1]; installer and app rule agreement; I and U8 throttling (429 with numeric `Retry-After`); R: relay trusted ranges and relay client address; spoofed forwarding headers on I; settings refuse an inconsistent trust pair at start-up (`test_bootstrap.py`). |
| SEC-002 | Encrypt sensitive data and backups; access control on evidence | K1 sealing of TOTP secrets with the key ring; ring read-only in the app only; Z custody cases; U7 restore with the ring pairing; update evidence root-only. |
| SEC-003 | No credential leakage through logs, API, browser storage | Setup token only on the terminal (digest to the app); canary scans of logs and evidence clean on I, U, F and G; nothing but the HttpOnly session cookie in the browser (U and G); F-064 JSON logs with the identity readiness. |
| SEC-007 | Sessions, CSRF, XSS, SQL injection, login throttling, token revocation, proxy handling | `__Host-` cookie, CSRF rotation and stale-token refusal (U4), strict CSP of the shell (U3), digest-keyed store, revocation and sign-out, throttling, D7 attestation; API and browser parity (P) including the `GET /api/v1/session` challenge. |
| SEC-009 | Pinned dependencies, scans, SBOM, signed releases, verification before update | No dependency change; section 90 scans the product image (which now contains identity) on both architectures with both OpenSSL inventories and SBOMs; U9 scans the exact image installation U ran; DEC-081 development comparison; releases signed and verified in section 15 and by every `release-add`. |
| DOD-010 | Identity behaviour preserved; no default passwords, bypasses or weakened TLS | No default account or password; setup open only with a host token; protected operations and jobs unavailable; the test CA is the only trust in the suite, nothing bypasses verification. |
| DOD-017 | Threat review and security regression tests | Trust boundaries unchanged from ADR-034 D7/D8 and DEC-082 custody; the full identity suite, section 88 and the case gate run on the exact head. |
| Upgrade, interruption, restore and rollback limits (ADR-033) | Update with backup, locked migration, gate; interruption; restore | I2 (upgrade with the 20 migrations and DML-only grants), I10 and U7 (update back to `0.1.0.dev0` refused by the migration gate; the product keeps serving), U1 (killed at the locked migration: start and recover refused, `resolve`, completed update), U7 (`fidbroken` RESTORE_REQUIRED, `recover` with ring pairing and session invalidation). |
| Relay and integrated modes, IPv4 and IPv6 | Both proxy modes, both address families | R (relay, with and without operator ranges); I, U, F, G (integrated); U dual stack on CI (IPv6 steps recorded NOT RUN only where the host has no IPv6). |
| Shell, accessibility and translation readiness | Preserved | `npm run check`: 68 frontend tests including the pseudo-locale, route and no-network rules; browser checks of labels, alerts, focus and keyboard-only use (U, G). |
| Revision 6 compatibility | Staged from the draft with explicit evidence | Section 2 above. |

## 4. Not done here and remaining activation gaps

Public activation, a real port 443 certificate, the revision 6 lock, merge and release (DEC-085
exclusions); WP-005 permissions; key rotation and off-host key backup. The PO reviews the whole
product diff and parity before activation.
