<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007: Outbound network inventory (COORD-20261222-PO-007)

| Field | Value |
|---|---|
| Status | **Offline inventory** (DEV, 2026-12-22). Documentation only: no code, configuration, network test or connector was added or run against any external system. |
| Assignment | [COORD-20261222-PO-007](../../project/AGENT_COORDINATION.md), WP-007 part |
| Requirements | ADM-015 (proxy, DNS, CA), ADM-022 (destination allowlists, restricted network), INT-001 (connector contract), NFR-008 (local by default), NFR-017 (versioned contracts), NFR-019 (no mandatory internet), SEC-005 (egress and SSRF controls), TGT-007 (no paid services) |
| Method | `grep` and reading of `backend/`, `deploy/bundle/`, `frontend/src/` at the revision of this file; test references are to the deployment suite `deploy/tests/run-deployment-tests.sh` (section names) and the backend tests. Every "absent" entry means that nothing was found by that search, not that the absence was proven by a test. |

## 1. Outbound consumers that exist today

| # | Consumer | Where | Destination | Who decides | Transport and trust | Failure behaviour | Tests |
|---|---|---|---|---|---|---|---|
| O-1 | Caddy ACME issuance and renewal (`AEGIS_TLS_MODE=acme`) | `deploy/bundle/caddy/tls-acme.caddy` | `AEGIS_ACME_DIRECTORY` (operator), then the URLs the directory returns | Operator; `aegisctl` requires an `https://` URL and an email, and refuses ACME settings in other modes (`deploy/bundle/aegisctl`, config validation) | HTTPS; Caddy's system roots inside the official Caddy image; HTTP challenge disabled (TLS-ALPN on 443 only) | Caddy keeps retrying; the site has no certificate until issuance succeeds (not tested with an unreachable CA) | `80-acme-local-ca` (local ACME CA fixture on the ingress network, no public CA), refusal of ACME without a directory (same section) |
| O-2 | Caddy ACME with a private CA (`acme-private`) | `tls-acme-private.caddy` | as O-1 | Operator | HTTPS with `trusted_roots /certs/acme-root.pem` (operator CA file, required by `check_certificate_source`) | as O-1 | `80-acme-local-ca` (all four TLS modes) |
| O-3 | Docker daemon pull of runtime images (install, update, recovery when an image is missing) | `aegisctl` (`compose … pull --quiet --policy missing`), images pinned by digest, `pull_policy: never` on `up` | `docker.io` registry only (bundle refuses any other registry, repository or unpinned reference) | Release manifest and bundle | The **daemon's** proxy, DNS and CA settings, not AEGIS's; content verified by digest | Install or update fails before cut-over; recovery restarts the previous release | `65-non-atomic-failure-and-recovery`, `69-resolve-preflight` (registry blocked through `/etc/hosts`; requires no daemon proxy), `compose_pulled`/`no_pull` call traces |
| O-4 | Caddy OCSP stapling and ACME renewal information | Caddy defaults; the Caddyfile does not change them | The CA's OCSP responder or ARI endpoint named in the certificate or directory | Certificate issuer | HTTPS/HTTP from the proxy container | **Unknown, not inventoried by test.** Whether Caddy contacts an OCSP responder for `files` certificates depends on the certificate. | **None.** To be verified (case N-9). |

**Not outbound (verified):**

- The app (`backend/src/aegis`, `backend/identity`) makes no outbound connection. The only
  `urllib` use is query and URI building (`api/query.py`, `api/pagination.py`, `identity/totp.py`).
  The development smoke tool `apidev/runtime_smoke.py` talks to `127.0.0.1` only and is not in the
  image.
- The container health check calls `http://127.0.0.1:8000/readyz` (`compose.yaml`).
- The browser shell is limited by CSP `connect-src 'self'` (`backend/src/aegis/web/shell.py`).
  No `fetch(` to another origin was found in `frontend/src`.
- No mail, webhook, telemetry or error-reporting sender exists. `EMAIL_*`, SMTP and Sentry were
  not found in the settings.
- CI-only consumers are out of product scope. They are recorded for completeness:
  - the official-image survey (`deploy/security/survey-official-images.sh`: docker pulls of
    Syft, Grype and candidates);
  - the npm registry check in `deploy/release/frontend-sbom.py` (a string comparison, no
    network).

## 2. Network controls that exist

| Control | Where | Evidence |
|---|---|---|
| App, migration job and database have no route off the host: networks `backend` and `edge` are `internal: true`; only the proxy joins `ingress` | `deploy/bundle/compose.yaml` (networks) | `35-containers-and-network`: `egress_checks app` (no default route v4/v6 via `route-check.py`, `getaddrinfo('pypi.org')` fails, TCP to `1.1.1.1:443` and `2606:4700:4700::1111:443` fails) and `egress_checks_db` (shell equivalents); network inspection prints `internal=` per network |
| Registry restricted to Docker Hub official images by digest | `aegisctl` bundle validation | deployment suite (DEC-057 tests) |
| ACME: exactly one explicit issuer; no implicit public CA; HTTP challenge disabled; `tls internal` makes no outbound connection | `tls-*.caddy`, `aegisctl` | `80-acme-local-ca` |
| Inbound relay trust (not egress): exact relay CIDRs and mTLS client CA | `identity/boundary.py`, `site-relay.caddy` | I3b evidence, Caddy fixture |

## 3. Absent controls (marked against the requirements)

| Requirement | Control | State |
|---|---|---|
| ADM-015 | AEGIS-level HTTP/HTTPS proxy setting (for connectors and the proxy's ACME) | **Absent.** Caddy honours `HTTPS_PROXY` from its environment, but `compose.yaml` passes none and `aegisctl` has no setting. Image pulls use the daemon's own proxy. |
| ADM-015 | Custom DNS resolvers | **Absent.** Containers use Docker's embedded DNS, which forwards to the host resolver. There is no `dns:` setting. |
| ADM-015 | Trusted CA bundle for outbound TLS | **Partial.** Only the ACME root exists, for `acme-private`. There is no general trust store for connectors. |
| ADM-022 | Outbound destination allowlist | **Absent.** The proxy container on `ingress` can reach any destination. The app has no egress at all, which a connector would need to change. |
| ADM-022 / NFR-019 | Restricted-network operation | **Partial.** `internal`, `files` and `acme-private` work without internet access (suite fixtures are local). Pulls need a registry unless images are present (pre-staging is WP-068). |
| SEC-005 | SSRF controls: resolved-address validation (IPv4/IPv6, private, loopback, link-local, metadata), redirect re-validation, DNS rebinding pinning | **Absent.** No outbound HTTP client exists in the app yet. |
| SEC-005 | Redaction of destinations or credentials in outbound error logs | **Absent.** There is no outbound client to redact. The identity log rule (error class only, F-062) is the pattern to reuse. |
| INT-001 / NFR-017 | Connector contract (validation, connection test, capabilities, discovery, collection, normalisation, health), versioned | **Absent.** No connector code or contract exists. |
| NFR-019 | Display of unavailable or stale internet-dependent data | **Absent.** No such data exists yet. |
| NFR-008 / TGT-007 | Optional external disclosures documented; no mandatory paid service | **Holds for the current consumers.** ACME is optional, and the registry is Docker Hub official images. |

## 4. Proposed synthetic deny and allow cases (not run)

All cases use local fixtures only: a stub HTTP server, a local DNS stub and a local CA, on
disposable Docker networks. No public destination is contacted. Destinations use documentation
or reserved ranges and the `.test` domain.

| Id | Case | Expected |
|---|---|---|
| N-1 | Destination in allowlist (`svc.test`, resolves to a fixture address) | allowed; TLS verified with the configured CA bundle |
| N-2 | Destination not in allowlist | refused before DNS resolution; error names the rule, not the full URL with credentials |
| N-3 | Allowlisted name resolving to `127.0.0.1`, `::1`, `10/8`, `172.16/12`, `192.168/16`, `fc00::/7`, `fe80::/10`, `169.254.169.254`, `fd00:ec2::254`, IPv4-mapped IPv6 | refused after resolution unless a specific authorisation names the range |
| N-4 | DNS rebinding: first answer public fixture, second answer loopback | connection uses the validated address only (pinned), or is refused |
| N-5 | Redirect from an allowed to a disallowed host, scheme downgrade to `http`, or redirect to a private address | refused at each hop; redirect count bounded |
| N-6 | Proxy configured (local stub proxy) | traffic goes through the proxy; `NO_PROXY` exceptions only for allowlisted names; proxy credentials never logged |
| N-7 | Custom CA: fixture server with a private CA; with and without the bundle | verified with the bundle, refused without it; no option to disable verification |
| N-8 | Destination unreachable or DNS failure | bounded timeout; status `unavailable` with time of last success (NFR-019); no retry storm |
| N-9 | Caddy with a `files` certificate containing an OCSP URL that points to a fixture, and with `ocsp_stapling off` | observe whether the proxy contacts the fixture (settles O-4) |
| N-10 | Proxy egress restricted to the ACME directory host (if ADM-022 applies to the proxy) | ACME against the local CA works; any other destination from the proxy container fails |

## 4a. DEC-032 policy proposal and fixture results (COORD-20261222-PO-010; not approved)

DEC-032 decided:

- a central application allowlist, with addresses validated at connection and on every redirect;
- enforceable network isolation;
- Caddy egress falls under ADM-022;
- ACME follow-up destinations and certificate-status traffic are inventoried;
- proxy resolution cannot bypass the policy;
- clients are compared on local fixtures.

The proposal is implemented as a design prototype (not product code) in
[wp-007-evidence/client](wp-007-evidence/client/README.md). The Caddy cases are in
[wp-007-evidence/caddy](wp-007-evidence/caddy/README.md). All ten cases N-1 to N-10 were run
locally, and none is blocked.

**Application policy (P1–P9):**

- **P1 Allowlist.** Exact host names with ports. Anything else is refused before resolution.
- **P2 Scheme.** `https` only; no user information in the URL.
- **P3 Addresses.** One injected resolver. Every answer is checked. Loopback, private,
  link-local and metadata addresses (`169.254.169.254`, `fd00:ec2::254`), unique-local,
  multicast, reserved, unspecified and shared space are refused. So are IPv4-mapped, NAT64,
  6to4 and compatible forms of these. An exception is an explicit CIDR authorisation per host
  name.
- **P4 Pinning.** The client connects to the validated address. The name is used only for SNI
  and certificate checks.
- **P5 Redirects.** At most 5, each re-checked by P1–P4. A downgrade to `http` is refused.
- **P6 TLS.** Verification is always on with the configured CA bundle; TLS 1.2 minimum. There is
  no switch to disable it.
- **P7 Proxy.** The proxy is configuration only; environment variables are ignored. The client
  validates the destination and sends `CONNECT <address>:<port>`, so the proxy cannot resolve
  the name differently. Credentials are never shown in errors or `repr`.
- **P8 Limits.** Connect and read timeouts per operation, ONE total monotonic deadline and a
  response size limit. No automatic retry. The NFR-019 status is `unavailable`, keeping the
  time of the last success. F-067 (COORD-20261222-PO-012): the deadline bounds resolution,
  the proxy exchange, TLS, every redirect and slow reads. A watchdog stops peers that trickle
  bytes; no result is returned after the deadline
  ([client evidence](wp-007-evidence/client/README.md#f-067-one-monotonic-deadline-coord-20261222-po-012)).
- **P9 Errors.** An error names the rule and `https://host:port` only.

**Results.** All of the following pass:

- `check_outbound.py`: 59 cases, 5 mutations caught.
- `n9-n10.sh`: 7 checks, with the pinned Caddy image.

| Case | Result |
|---|---|
| N-1 | Allowed, verified against the private CA bundle, dialled at the pinned address |
| N-2 | Refused before resolution: unlisted name, unlisted port, user information. A secret canary in the path, query or user information never appears in an error |
| N-3 | 22 forbidden address forms refused. Mixed answers are refused as a whole. An authorisation for one name does not apply to another |
| N-4 | Rebinding: one resolution, connection pinned; a later request is re-validated and refused |
| N-5 | Redirects to an unlisted name, to `http`, or to a private address are refused at the hop. A redirect loop stops after 6 requests |
| N-6 | `HTTPS_PROXY` from the environment is ignored. The configured proxy sees `CONNECT 127.0.0.2:<port>` (a literal). A forbidden destination is refused before the proxy is contacted. Wrong credentials are refused without echoing them |
| N-7 | Refused: without the bundle; another CA; a name not in the certificate |
| N-8 | Closed port: quick `unavailable`, last success kept. Resolution failure. A silent server times out after 0.5 s with one connection and no retry. Oversized response |
| N-9 | **Settles O-4.** Caddy 2.11.9 (pinned image) contacts the OCSP URL in a `files` certificate on start (1 request in 15 s). With `ocsp_stapling off` it makes none |
| N-10 | Caddy obtains a certificate from a local ACME CA on an internal network that holds only the CA. It reaches no other network, by name or address, and has no internet route |

**Client comparison** (local fixtures; the libraries already present in the development
environment; nothing adopted):

- **Standard library `urllib`:**
  - honours `HTTPS_PROXY`;
  - sends the host name in `CONNECT`, so the stub proxy resolved it to the wrong address;
  - allows an unverified context.
- **requests 2.34.2:**
  - honours `HTTPS_PROXY` by default (`trust_env`);
  - sends the name in `CONNECT`;
  - follows 30 redirects by default;
  - `verify=False` is a single argument.
- **urllib3 2.8.0:** `ProxyManager` sends the name in `CONNECT`.
- **No resolver hook.** None of the three offers one for pinning. Each would need the same
  wrapper (custom connect).

**Recommendation:** the standard library (`http.client` + `ssl`) behind one AEGIS wrapper that
implements P1–P9. That means no new dependency. The wrapper is small (about 250 lines in the
prototype), and pinning and proxy handling need custom code with any of the three.

**Network level (ADM-022):**

- The proxy's egress is enforced by network membership. N-10 shows this works for a CA that
  sits on a dedicated network.
- For a public CA (Let's Encrypt and others), Docker networks cannot limit egress to one host
  name. That needs an egress filter: either a forward proxy with an SNI or host allowlist, or
  host firewall rules (`DOCKER-USER`). This is a decision and an O1 item. Host firewall rules
  need host-level permissions, which are not used in this assignment.
- ACME follow-up destinations to allow:
  - the directory;
  - the `newNonce`, `newAccount`, `newOrder`, authorisation, challenge, finalize and
    certificate URLs that it returns;
  - `renewalInfo` (ARI) when present.

  These are normally on the CA's own host or hosts.
- Certificate-status traffic (OCSP, N-9) goes to the responder in the certificate. For `files`
  certificates, the proposal is `ocsp_stapling off` unless the operator allows the responder.

## 5. Open decisions

1. Whether the egress allowlist is enforced in the application (an HTTP client wrapper with
   resolution pinning), at the network level (an egress proxy container on its own network), or
   both. Both is recommended: the application check gives precise errors, and the network check
   catches code that bypasses the wrapper.
2. Whether the proxy container's general egress (O-1, O-4) falls under ADM-022, or stays limited
   to ACME by documentation.
3. Which client library (standard library versus a new dependency) the connector layer uses. A
   dependency needs PO approval and was not added. Recommendation in §4a: standard library
   behind one wrapper.
4. For a public ACME CA: egress filter type (forward proxy with host allowlist, or host firewall
   rules), and whether `ocsp_stapling off` is the default for `files` certificates (N-9).
5. Whether the per-name CIDR authorisation (P3) is an operator setting, and who may set it.
