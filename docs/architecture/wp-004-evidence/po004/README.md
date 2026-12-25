<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 isolated identity integration (COORD-20261225-PO-004, DEC-073)

Submitted for PO review in DEV-095 (tested revision `cd0f495`); not accepted. **Test only.** The product release, image, bundle,
settings, URL configuration and installer are unchanged: no identity route is registered in the
product, there is no activation switch, no new migration, dependency, public route, production key
or contract lock. Revision 5 stays the authoritative public contract; the revision 6 draft is only
compared against.

## 1. Design of the integration fixture

The existing identity package (`backend/identity`, `backend/apidev`) runs on the real packaged stack:
the product image's Gunicorn, the product bundle's PostgreSQL and Caddy, installed and updated by
the real `aegisctl` with its D7 edge plan, the installer-derived trusted peers
(`AEGIS_PROXY_PEERS`, `AEGIS_PROXY_EDGE_SUBNETS`), the Caddy client-address overwrite
(`X-Aegis-Client-Ip`) and the existing middleware (`identity.boundary`, CSRF, sessions). No second
authentication path exists.

| Part | What it is | Where |
|---|---|---|
| Fixture release `fidentity` | Product image + `identity/` + `apidev/` + `aegis_identity_fixture` (settings importing `apidev.identity_settings`, release manifest with the 19 migrations, all expand-safe), served by `apidev.identity_wsgi` with the product's `serve_check` and Gunicorn configuration | `deploy/tests/fixtures/identity/`, built by `deploy/tests/build-fixture-releases.sh` |
| Scratch bundle | A copy of the product bundle with three environment lines and one read-only volume: `AEGIS_CLIENT_TRUST` and `AEGIS_RELAY_TRUSTED_CIDRS` (the values `aegisctl` already renders and validates) and a synthetic key ring mount. Every anchor must match exactly once | `fixtures/identity/patch-bundle.py` |
| Attestation | `AEGIS_CLIENT_ADDRESS` is derived in the fixture settings from the installer's proxy mode and client trust (integrated + none → `peer`, relay + relay → `relay-trusted`, anything else → unset → identity unavailable). The product installer renders no attestation yet; this mapping is a fixture, not a product decision | `aegis_identity_fixture/settings.py` |
| Key ring | Throwaway, generated per installation in the disposable home (`identity-test-keyring`, 0700), never a production key | `identity-integration.sh` `id_ring` |
| Clients | `identity-client.py` (stdlib HTTPS with certificate verification, one container per source address on the ingress network or the host network behind the operator proxy); secrets of a run stay in a private 0700 state directory, printed observations are redacted | `deploy/tests/identity-client.py` |
| Parity | `identity-parity.py` maps each observed response to the revision 6 draft operation and checks status, media type, declared headers, schema, problem code and session cookie attributes | `deploy/tests/identity-parity.py` |
| Browser | Chromium with the section 38 isolation (unprivileged account, sandbox on, server key pinned by SPKI) | `deploy/tests/browser-identity.mjs` |

Suite section `88-identity-integration` (`deploy/tests/identity-integration.sh`) runs two disposable
installations: **integrated** (`home-identi`, Caddy on 127.0.0.1:8460, edge 10.174.120.0/24) and
**relay** (`home-identr`, Caddy relay port 8461 behind a host-network nginx operator proxy on 9461
with the installer's operator client certificate, edge 10.174.121.0/24). Both start from the normal
product release and are updated to `fidentity` by `aegisctl update` (backup, locked migration,
release gate). Section 99 removes everything.

## 2. Reproduction

In CI: the deployment workflow (`.github/workflows/deploy.yml`, both platforms) runs section 88 as
part of `AEGIS_TEST_DISPOSABLE=1 deploy/tests/run-deployment-tests.sh <work> <logs>`; the browser
step runs when section 38 prepared the browser (BSTATE=run). Locally (Docker 29, Compose 2.38 or
later, Python 3.13 with `uv`, Node 24 + Playwright Chromium):

```sh
deploy/tests/build-fixture-releases.sh <product-image> /tmp/fx <signing-key> --development
# harness/local-section88.sh: the suite's helper definitions, then section 88 only
REPO=$PWD REL=/tmp/fx APP_TAG=<product-image> ALLOWED=<allowed_signers> \
  [BROOT=<node+playwright dir> EXE=<chromium>] bash docs/architecture/wp-004-evidence/po004/harness/local-section88.sh
```

Local evidence environment: amd64 cloud container, Docker Engine 29, Compose 2.38.2, product image
built from this tree (binary variant, because the Debian mirror is not reachable from the container;
CI builds the system variant), Chromium 1243 (Playwright), Grype not used locally.

## 3. Operation matrix (revision 6 draft vs. observed HTTPS responses)

From the final local run ([88-identity-matrix.md](logs/88-identity-matrix.md), log
[88-identity-integration.log](logs/88-identity-integration.log)); the CI runs produce the same file
under `88-identity-matrix.md` in the job logs. Every one of the 11 identity operations of the draft
was observed; jobs are out of scope.

312 observed responses (all 11 operations). Parity errors are only the two documented D-1 entries.

| Operation | Method and path | Observed status (count) | Parity errors | Cases |
|---|---|---|---|---|
| completeSetup | POST /api/v1/setup/complete | 201 (2), 400 (3), 403 (1), 409 (16), 503 (2) | 0 | 23 |
| confirmTotpEnrolment | POST /api/v1/session/totp/confirm | 200 (2), 400 (1), 503 (2) | 0 | 4 |
| createSession | POST /api/v1/session | 200 (4), 401 (57), 403 (7), 429 (12), 503 (2) | 0 | 77 |
| deleteSession | DELETE /api/v1/session | 204 (4), 403 (1) | 0 | 4 |
| getApiMeta | GET /api/v1/meta | 200 (2) | 0 | 1 |
| getAuthCsrf | GET /api/v1/auth/csrf | 200 (94) | 0 | 86 |
| getCurrentSession | GET /api/v1/session | 200 (9), 401 (25) | 0 | 29 |
| getSetupState | GET /api/v1/setup | 200 (3), 404 (2) | 0 | 3 |
| startTotpEnrolment | POST /api/v1/session/totp | 200 (2), 401 (1), 503 (2) | 0 | 4 |
| verifySessionSecondFactor | POST /api/v1/session/second_factor | 200 (3), 400 (1), 401 (11), 503 (2) | 0 | 16 |
| verifySetupToken | POST /api/v1/setup/token | 200 (18), 400 (2), 403 (7), 409 (3), 415 (1), 503 (2) | 2 | 32 |

**Failure precedence observed:** CSRF before body validation (an invalid body without the CSRF
header gets 403 `csrf-failed`); with identity unavailable every identity operation answers 503
`identity-unavailable` while `getAuthCsrf`, `getApiMeta`, `getSetupState` and `deleteSession` stay
answered; the source policy answers 403 `source-not-allowed` before admission (the admission
fingerprint is unchanged); admission answers 429 with `Retry-After` before any credential check. The
relative order of the source policy, CSRF and media type checks was not exercised in one request.

## 4. Acceptance criteria

H = observed over real HTTPS through Caddy in section 88; U = unit/integration suites in CI
(`backend/identity_tests`, PostgreSQL, two Gunicorn workers; the existing race suites
`test_enrolment`, `test_admission_contention`, `test_sessions`, `test_workers`, `test_recovery*`
are reused unchanged); D = deployment suite section named.

| AC | Result | Evidence |
|---|---|---|
| AC-01 | H | I1: on the normal build every identity and protected route is 404 and `/api/v1/meta` is revision 5; I2: after the upgrade only setup state, `getAuthCsrf`, meta and health answer, everything else 401/404 (`preauth`) |
| AC-02 | H (wrong token) + U | Wrong token refused with the same 409 `setup-unavailable` as an absent context; expired and superseded tokens: `test_enrolment` (U) |
| AC-03 | H + U | I3/R3: 16 setup contexts, 16 concurrent completions → exactly one administrator (`one_account`); naive control in `test_enrolment` (U) |
| AC-04 | H, I | Token issued by digest on stdin; canary scan (I9) finds it in no container log, `docker inspect`, process arguments or environment, database dump, home directory or suite log |
| AC-05 | H | I3: setup 404 after completion, `enrol issue` exit 3, still closed after an app restart |
| AC-06, AC-07 | U | `test_enrolment` reissue/completion races and rollback (C-3a), unchanged |
| AC-10 | H + U | I6: 10 attempts for one account → 401, the 11th 429 `too-many-attempts`, `Retry-After` 1–900, two workers; restarts: U |
| AC-11 | H + U | I6: 30 attempts from one address → 429 with `Retry-After`; other addresses: U |
| AC-12 | H (status, body) + U (timing) | Unknown and existing accounts: 401 `invalid-credentials`, same schema; timing class in `test_admission` (U) |
| AC-13 | H | R5: 8 concurrent wrong codes on one password-verified context, at most 5 checked; replay of the accepted step refused (I4 `s3-replay`) |
| AC-14 | H (window, replay) + U (vectors) | I4; RFC 4226/6238 vectors in `test_totp_keyring` (U) |
| AC-15 | I + U | Canary scan: no TOTP secret or `otpauth` URI in the dump; sealing and tamper: U |
| AC-16 | U | Key budgets under spraying: `test_admission_contention` (U); section 88 uses only a few keys |
| AC-17 | H (source refusal) + U | I5: a 403 `source-not-allowed` leaves the admission fingerprint unchanged; completed sign-in: U |
| AC-18 | D | Section 90 K1 OpenSSL SBOM component and both §90 OpenSSL scan controls with their negative control, unchanged (DEV-095 accounting) |
| AC-20 | H | `__Host-aegis_session`: Secure, HttpOnly, SameSite=Lax, Path=/, no Domain, Max-Age 43200; `csrftoken`: Secure, SameSite=Lax, readable by script (ADR-014) |
| AC-21 | H | I4: key rotated at the password step and at the second factor; the pre-rotation key gets 401 |
| AC-22 | H | I8 idle (31 min) and R8 absolute (12 h) with the registry clock moved back: row deleted, cookie 401 |
| AC-23 | H | I4: password-verified session can only call the second factor; R6: recovery-code session can only re-enrol TOTP |
| AC-24 | H, browser | Missing/wrong token, foreign/http/absent Origin, `Sec-Fetch-Site: cross-site` → 403 `csrf-failed`; login CSRF refused; real Chromium: same-origin request passes, a cross-site page is refused without cookies or CORS headers |
| AC-25 | H + U | I4: the signed-out cookie gets 401 on repeated requests across two workers; host recovery revocation: U |
| AC-30 | H | I7: integrated, the event address is the TCP peer; forged `X-Forwarded-For`/`X-Real-IP`/`X-Aegis-Client-Ip` have no effect; a request from another edge address is refused (D7 exact peer) |
| AC-31 | H | R4: the event address is the one the operator proxy appended (127.0.0.3); forged headers ignored |
| AC-32 | H (no certificate) | R2: TLS without the operator certificate fails. Rogue client certificate: section 70 (relay mode, D), not repeated; a certificate holder outside the CIDRs was not exercised over HTTPS |
| AC-33 | H | R1/R9: relay without validated ranges → identity operations 503 `identity-unavailable`, readiness names the reason, a stored session gets 401. See discrepancy D-4 |
| AC-34 | H | I5 (integrated) and R7 (relay): allowed source reaches admission, other source 403 before admission; wildcard refuses start-up. IPv6 is O3 |
| AC-35 | D | Installer CIDR validation and `trusted_proxies_strict`: section 70 (over-broad and all-address ranges refuse start, exit 5), unchanged; `trusted_proxies_strict` rendering is in the bundle Caddyfile (DEV-089) |
| AC-40 | H | R6: recovery code works once (DB check `recovery_rows`), forces TOTP re-enrolment |
| AC-50 | H, I | I9 and the relay canary scan: 83 run canaries (setup token, passwords, TOTP secrets/URIs, recovery codes, CSRF tokens, session keys) absent from container logs, inspect output, process data, home and the suite's own logs (29 and 30 files scanned). Exception reported, not hidden: D-3 |
| AC-51 | H | I9: bounded security events with the expected codes and addresses |
| AC-60 | H, D | I2: applied plan equals the 19-name manifest, all expand-safe, owner and DML-only grants as ADR-034. Fresh install: CI `migrations-pg.sh` (U). Upgrade: I2/R1. Restore: see §6 |
| AC-61 | H | I2: after the upgrade setup is `open` with no token and no account; R1: relay without ranges upgrades with identity unavailable |

Not in scope of PO-004 (no change): AC-26 (O2), AC-41–AC-49 host recovery and key ring reset (I3a/I3c
suites, U), AC-52 (no identity pages yet).

## 5. Discrepancies for PO decision (no change made)

- **D-1** `verifySetupToken` (and every identity operation with a JSON body) answers a non-JSON body
  with 415 `unsupported-media-type` from `aegis.api.boundary.enforce_json_body`; the draft declares
  no 415 and does not list that code. Options: declare 415 in the draft, or map to 400.
- **D-2** The draft prose names the TOTP re-enrolment level `enrol-totp`; its enum and the
  implementation use `enrol_totp`.
- **D-3** Session keys in clear at rest: Django's database session backend stores each live
  session's key in `django_session.session_key`, so the database dump (and therefore backups)
  contains them (15 hits in the integrated run). The identity registry stores only SHA-256 digests.
  ADR-034 D5 describes the registry; whether the Django session table may hold the raw key needs a
  PO decision (options: accept with backup protection, or a session store that keys by digest).
- **D-4** AC-33 says identity is "unregistered" and protected operations answer 401; the I3b
  implementation and the draft keep the routes and answer 503 `identity-unavailable` for every
  identity operation (`getCurrentSession` 401, `deleteSession` 204). Parity with the draft holds;
  the AC wording differs.
- **D-5** The attestation (`AEGIS_CLIENT_ADDRESS`) is derived by the fixture. Activation needs an
  installer-rendered attestation; that is an activation decision, not taken here.
- **D-6** With an operator proxy that sets `Host` to the site name, the browser's Origin must be the
  site name without port (`USE_X_FORWARDED_HOST=False`); a relay operator who exposes another port
  must keep `Host` and Origin consistent. Documented for the operator guide, no change.
- Observation: the deleting `Set-Cookie` for `__Host-aegis_session` (Max-Age 0) omits HttpOnly
  (Django `delete_cookie`); it carries no value.

## 6. Migrations, upgrade, rollback and recovery limits (AC-60/61)

- Plan: 19 migrations (auth 0001–0012, contenttypes 0001–0002, identity 0001–0004, sessions 0001),
  all expand-safe, equal to the fixture manifest; `migration_status` clean; tables owned by the
  owner role, the app role has DML only.
- Upgrade: product → `fidentity` by `aegisctl update`: writers stopped, pre-update backup captured,
  locked migration, release gate, finalized. Setup `open` without a token (AC-61).
- Rollback limit (I10): `aegisctl update` back to the product release stops writers, captures a
  backup, then the locked migration refuses ("applied migrations without a matching integrity
  record", 19 identity migrations unknown to the product); the release gate allows only the
  previous release (`PREVIOUS_EXACT`), `fidentity` is restarted and stays available. No schema change
  is made. Going back to the product after finalization means restoring the pre-update backup into
  a new installation; `aegisctl recover` serves only an open update. A manual restore was not
  exercised (omitted check, §8).
- Rollback of this work: delete the fixture directory, section 88 and the two CI lint entries; the
  product is unaffected.

## 7. ADR-034 status and operator impact

ADR-034 stays revision 3 accepted for I1 (with I2/I3a accepted in isolation, I3b/I3c and O1
prerequisites as recorded); this work adds a status note only. Operator impact: none. No product
file, default, port, route or migration changes; the fixture is labelled `org.aegis.test-fixture=true`
and is never part of a release.

## 8. Failed and omitted checks

- Final local run: 141 ok, 0 mismatches (amd64), [log](logs/88-identity-integration.log), [summary](logs/local-run-summary.txt); the committed harness `harness/local-section88.sh` reproduced it (141 ok, 0 mismatches). CI at the tested revision `cd0f495`: ci green; deploy 1374 ok / 4 known gates / 16 info on all six jobs (amd64 and arm64, push and two pull request runs), section 88 138 ok / 0 / 0 with the browser step passed and the operation matrix equal to the local one on every job ([dev-095.md](../../deploy-accounting/dev-095.md)).
- Omitted: manual restore of the pre-update backup to the product; IPv6 (O3); AC-26, AC-41–AC-49,
  AC-52; timing class over the network (unit level only); rogue operator certificate (section 70); key ring reset over HTTPS; expired/superseded setup tokens over HTTPS.
- Local build uses the binary image variant (mirror blocked); CI uses the system variant.
