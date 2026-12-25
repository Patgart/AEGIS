# WP-004 I3b: client address and administrator source policy (DEV-050)

| Field | Value |
|---|---|
| Assignment | [COORD-20261221-PO-010](../../../../project/AGENT_COORDINATION.md#coord-20261221-po-010--wp-004-internal-client-address-and-source-policy): I3a accepted in isolation (F-053/F-055 closed); implement one client-address and administrator source-policy boundary in the disposable identity profile (ADM-020, SEC-007, ADR-034 D7/D8, AC-30–35/45–46, RSK-023). DEC-029 (PO-010 part): unattested relay mode keeps identity handlers disabled; fixed 503 `identity-unavailable` without invoking handlers; existing protected operations keep 401; reason through readiness; invalid or unknown enabled-mode configuration fails start-up; no revision 5 change. |
| Reviewed revision | DEV-049, tested `9e2abc18e0e7…`, submitted `7c7ab9375769…`. PO commit `7ca559d` merged as `b12c3de`. |
| Tested revision | `1e007f2013d10ba8ca7c2775477c75a305c8a6bff68be692574b6c9daec1db91`. Exact diff `git diff b12c3de 1e007f2` (three commits `6f350f2`, `6e7b39a`, `1e007f2`): `.github/workflows/ci.yml`, `.gitleaksignore` (4 scanner false positives of `6f350f2`, synthetic password literals since replaced), `backend/apidev/{identity_settings.py,identity_urls.py}`, new `backend/apidev/identity_wsgi.py`, `backend/identity/{admission.py (docstring),apps.py,problems.py,recover.py (docstring),recovery.py (docstrings),views.py}`, new `backend/identity/{boundary.py,checks.py,readiness.py}`, `backend/identity_tests/{conftest.py,support.py,test_recovery_outcomes.py,test_workers.py}`, new `backend/identity_tests/{test_boundary.py,caddy_boundary.py}`. |
| Submitted diff | Tested revision plus documentation, evidence, status and coordination only (`git diff 1e007f2 <submitted head>` has no `backend/` or workflow path). |
| Scope | Internal profile only (`apidev.identity_*`, package `identity`, outside the image). Unchanged: product settings, `aegis.urls`, the product Caddyfile and compose file, `aegisctl`, installer, image, migrations (still 18), dependencies and lockfiles, contract revision 5 and the revision 6 draft. |
| Status | Ready for PO review. Not accepted. |

## 1. Design as implemented (`identity/boundary.py`)

**Configuration** (validated by `apidev.identity_wsgi` before gunicorn serves, and by the deployment system check `identity.E001`; host recovery loads none of it):

| `AEGIS_PROXY_MODE` | `AEGIS_CLIENT_ADDRESS` | Other | Result |
|---|---|---|---|
| `integrated` | `peer` | – | identity available |
| `relay` | `relay-trusted` | `AEGIS_RELAY_TRUSTED_CIDRS` valid (D7: non-empty, valid, host bits zero, no `/0`, nothing wider than IPv4 /16 or IPv6 /48, ≤ 64) | identity available |
| `relay` | unset or empty | – | identity **unavailable** (`relay client address not configured`); service starts |
| missing or unknown mode; `integrated` without `peer`; any mismatch or unknown attestation; `relay-trusted` without valid CIDRs | | | start-up refused |
| any | any | `AEGIS_ADMIN_SOURCE_CIDRS` set but empty, invalid, host bits set, containing `0.0.0.0/0` or `::/0`, or > 64 entries | start-up refused (also in the unavailable relay mode) |

Messages name the entry position, never the configured text. The same module renders Caddy's relay `servers` block (`trusted_proxies static <validated CIDRs>` + `trusted_proxies_strict`), which the fixture run feeds to real Caddy.

**Client address.** Only `X-Aegis-Client-Ip`, which Caddy overwrites with `{client_ip}`. Exactly one value: an IPv4 or IPv6 address, canonicalised (IPv4-mapped IPv6 → IPv4). Missing, empty, comma-joined (a repeated header), padded, zone-scoped (`%`), port-suffixed, bracketed, prefixed, non-ASCII or over-long values are refused. `REMOTE_ADDR`, `X-Forwarded-For` and `Forwarded` are never read.

**Per operation** (order after the existing ADR-014 steps):

| Operation | Header missing/invalid | Outside `AEGIS_ADMIN_SOURCE_CIDRS` | Relay without attestation |
|---|---|---|---|
| `verifySetupToken`, `completeSetup`, `createSession`, `verifySessionSecondFactor` (CSRF → body → address → source → admission → verification) | 400 `validation-error` | 403 `source-not-allowed` | 503 `identity-unavailable`, handler not invoked |
| `confirmTotpEnrolment` (session → CSRF → body → address → source → admission) | 400 | 403 | 503 |
| `startTotpEnrolment` (session → CSRF → source) | only with a policy: unknown = outside, 403 | 403 | 503 |
| `getCurrentSession` (revision 5: no 403) | only with a policy: 401 | 401; the session is not revoked | 401 |
| `deleteSession` | ignored (event without address) | never refused | still signs out |
| `getAuthCsrf`, `getSetupState` (verify nothing; no 503 in the draft) | ignored | not applied | still answer |

Readiness (`/readyz` of the identity profile) adds `identity: {state, reason, proxy_mode, admin_source_policy}` with `admin_source_policy` `unset` or `enforced (N networks)`. Identity being unavailable does not make the service not-ready.

## 2. Tests

**Service and HTTP level** (`identity_tests/test_boundary.py`, 78 tests, PostgreSQL 18.7, real K1 ring):

- **Header parsing:** 19 values, including IPv6 canonical forms, IPv4-mapped, comma-joined, zone, port, brackets, full-width digits and over-long. Also: `REMOTE_ADDR` and forwarding headers never used.
- **Relay CIDRs:** 13 refused (empty, invalid, host bits, `/0`, `::/0`, /15, /47, zone, 65 entries); the documented bounds accepted and rendered; no echo of values.
- **Admin CIDRs:** unset, valid IPv4/IPv6/mixed, broad-but-explicit /1 accepted; empty, `/0`, `::/0`, host bits, invalid refused.
- **Mode/attestation matrix:** 14 cases. System check (deployment) and WSGI start-up for 5 environments in a subprocess (refused ones exit non-zero with `BoundaryConfigurationError`). Recovery modules do not reference the boundary.
- **HTTP:** missing and comma-joined header → 400, no admission row/event/context. 30 failures of one client address from changing `REMOTE_ADDR` and forged `X-Forwarded-For`/`Forwarded` exhaust that one address key (31st → 429), other address unaffected, events carry only Caddy values.
- **Source policy** (IPv4, IPv6, mixed with IPv4-mapped): outside → 403 for the right and a wrong password alike, before admission (no slot, event, context or streak change); inside works; CSRF still first; second factor from a changed source → 403 for TOTP and recovery code, context attempts unchanged and the recovery code still usable from inside; setup token and completion from outside → 403 without using the token, which then works from inside; live session from outside → `getCurrentSession` 401 (parity), TOTP start/confirm 403, unknown address 403, back inside 200, sign-out from outside 204.
- **Relay:** with attestation the Caddy value is used; without, all six handlers answer 503 (parity), `getCurrentSession` 401, no slot/event/context, `getAuthCsrf` 200, readiness reason, sign-out works.
- **Readiness:** policy `unset` / `enforced (2 networks)`.

**Behind real Caddy** (`identity_tests/caddy_boundary.py`; [caddy-boundary-local.txt](logs/caddy-boundary-local.txt)). Pinned official Caddy `caddy:2@sha256:ba5419d5…` (v2.11.9), nginx 1.29.8 operator-proxy fixture with the operator client certificate, throwaway PKI, private network 172.31.250.0/24, three gunicorn instances of the identity profile (`apidev.identity_wsgi`) with the configurations A (integrated, policy 172.31.250.32/28), B (relay-trusted, trusted 172.31.250.10/32, same policy), C (relay without attestation). Each case checks status/code, the client address of the recorded event, and that refused requests leave admission counters and events unchanged:

| Case | Result |
|---|---|
| I1 integrated, plain: event address = TCP peer | PASS |
| I2 integrated, forged `X-Forwarded-For`, `X-Aegis-Client-Ip`, `Forwarded`, `X-Real-IP`: ignored | PASS |
| I3/I4 integrated, outside the policy (also forging an allowed address): 403, nothing counted | PASS |
| I5 readiness: available, policy enforced | PASS |
| R1/R2 relay via operator proxy (also forged): the appended client address | PASS |
| R3 operator certificate from an untrusted peer, forged headers: keyed on its own address | PASS |
| R4/R5 direct without / with a rogue client certificate: TLS refused (curl 56) | PASS |
| R6/R7 relay, outside the policy (also forging an allowed `X-Forwarded-For`): 403, nothing counted | PASS |
| U1/U2 relay without attestation: 503 `identity-unavailable`, nothing counted; readiness reason | PASS |
| N1 control, Caddy without the `header_up`: 400, fail closed | PASS |
| N2 control (hazard), Caddy without the `header_up` and a forged `X-Aegis-Client-Ip`: the forged value reaches the app (here outside the policy, so 403) | PASS (hazard shown) |

**N2 is the boundary's dependency:** the app cannot tell a Caddy-written value from a client value that a misconfigured Caddy passes through. Protection rests on (1) Caddy always overwriting the header (`header_up X-Aegis-Client-Ip {client_ip}`; not yet in the product Caddyfile, which is O1 operator wiring) and (2) the app being reachable only from Caddy on the private application network. See decision (a) below.

**PO-010 informational follow-up (I3a):** recovery docstrings now describe the NULL transaction-status case (the attempt's own completion event alone decides; without it unknown) and call `SETTLE_WAIT` a polling budget, not an end-to-end timeout (connection and query time not yet bounded; before O1). Two regression tests (`test_expired_transaction_status_is_decided_by_the_attempt_event_alone[True/False]`) cover the CLI check and the automatic path.

## 3. Verification

Environment: DEV container, Docker 29, PostgreSQL 18.7 (`wp004pg`), Python 3.14.6, uv 0.13.15, K1 environment from `identity_tests/k1-env.sh`. All at `1e007f2`.

| Check | Result |
|---|---|
| Identity tests (`pytest -v identity_tests --ds=apidev.identity_settings`) | see [identity-tests-local.txt](logs/identity-tests-local.txt): 308 passed (228 + 78 + 2), none skipped; includes I1–I3a, terminal/pty, diagnostics canary, F-054/F-055 concurrency, F-053 outcomes, workers (now through `apidev.identity_wsgi`) |
| `migrations-pg.sh wp004pg` (plan 18, upgrade, refused downgrade, dump/restore, recovery as app) | [migrations-pg-local.txt](logs/migrations-pg-local.txt): 50 PASS, 0 FAIL, "I1 migration evidence: PASS (I1, I2 and I3a)" (I3b adds no migration; plan unchanged at 18) |
| Caddy fixture run | [caddy-boundary-local.txt](logs/caddy-boundary-local.txt): "I3b Caddy boundary: PASS (16/16)", Caddy v2.11.9 (pinned official digest), nginx 1.29.8 |
| Baseline: ruff, format, mypy (both environments), product pytest incl. isolation test, schema parity rev 5, `uv lock --check`, fresh `k1-env.sh`, revision 6 draft check | [baseline-local.txt](logs/baseline-local.txt): ruff clean, 117 files formatted, mypy 116 files clean in both environments, 611 passed + 1 skipped (no DSN), parity 5 passed, lock check ok, K1 cryptography 51.0.1 / OpenSSL 4.1.1, revision 6 draft PASS |
| CI at `1e007f2` (push) | ci [50856237139](https://github.com/Patgart/AEGIS/actions/runs/50856237139) success (job backend-postgres: 308 identity tests passed, migration evidence PASS, "I3b Caddy boundary: PASS (16/16)"); postgres-major-comparison [50856237172](https://github.com/Patgart/AEGIS/actions/runs/50856237172) success; deploy [50856237332](https://github.com/Patgart/AEGIS/actions/runs/50856237332): 807 ok per platform, only the F-018 scan gates (`image-db.grype`, `image-proxy.grype`) fail, as on every head since F-018 |

**Not run / not applicable:** IPv6 through real Caddy (no IPv6 in the DEV container or on the CI runners' Docker networks; IPv6 parsing and policy are covered at the HTTP level; the IPv6 overlay stays with O3 per design §9); the deployment suite sections 39/71 and AC-35/45/46 (`aegisctl`, installer: O1); load; independent specialist review.

## 4. Decisions for the PO

- (a) **Proxy path (N2).** Keep the trust on network isolation plus Caddy's overwrite (as D7 states), or add an app-side check that the TCP peer is Caddy (a new setting with Caddy's application-network address or range) before O1. DEV recommends the app-side peer check in O1 as defence in depth.
- (b) **Operations without a declared 403/503:** `getCurrentSession` from outside the policy answers 401 (session kept); `deleteSession` is never refused; `getAuthCsrf` and `getSetupState` keep answering while relay identity is unavailable. Alternative: add 503/403 to those draft operations (`getCurrentSession` is revision 5 and cannot change).
- (c) **Relay CIDRs in the app's environment:** the app requires valid `AEGIS_RELAY_TRUSTED_CIDRS` together with `relay-trusted` (defence in depth; `aegisctl` would pass both in O1).
- (d) **Readiness:** identity unavailability is reported but does not make the service not-ready.
- (e) **`migrate` independence:** the boundary check is a deployment check (`check --deploy`), so `migrate` and other management commands do not depend on the proxy configuration; the web start-up gate is the WSGI module.
