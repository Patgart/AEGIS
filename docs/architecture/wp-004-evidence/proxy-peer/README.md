<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 isolated proxy verification (DEV-068, COORD-20261222-PO-021)

ADR-034 D7 as decided in DEC-029 (D7 O1 decision): the app trusts `X-Aegis-Client-Ip` only from
the exact, installer-planned Caddy address of the request's address family, and the effective
Caddy configuration is checked by `caddy adapt`. Implemented **only** in the internal identity
test profile (`apidev.identity_settings`) and disposable Compose fixtures. No change to
`aegisctl`, the product bundle (`deploy/bundle/`), the product Caddyfile, product routes, the
API contract (revision 5 unchanged), migrations or dependencies. No live target.

## What was implemented

| Part | Where | Behaviour |
|---|---|---|
| Settings | `backend/identity/edge.py` (`parse_peers`, `parse_subnets`, `validate`), `backend/apidev/identity_settings.py` | `AEGIS_PROXY_PEERS` (at most one canonical address per family) and `AEGIS_PROXY_EDGE_SUBNETS` (one private subnet per family; IPv4 /16–/29, IPv6 /48–/124, host bits zero). Families must match; each peer must be a host of its subnet. Invalid values refuse start-up (`BoundaryConfigurationError`, system check `identity.E001`). |
| Allocation | `edge.plan(subnets, taken)` | Gateway = network + 1, Caddy = network + 2, Docker dynamic allocation confined to the upper half (`ip_range`). Refuses a subnet overlapping a network in use (same family). Deterministic: the same subnets give the same plan. Output feeds Compose `ipam`, `ipv4_address`/`ipv6_address` and the app environment. |
| Peer comparison | `identity.boundary.peer_verified`, `identity.views` (`IdentityView.initial`, `request_address`, `event_address`) | `REMOTE_ADDR` compared exactly with the peer of its family (IPv4-mapped IPv6 reduced) **before** the header is read. Mismatch = unavailable identity: credential/session operations 503 `identity-unavailable`, `getCurrentSession` 401, `deleteSession` signs out without a client address, `getAuthCsrf`/`getSetupState` answer. Peers unset: identity unavailable, readiness reason `proxy peer not configured`. |
| Readiness | `Boundary.readiness()` | Adds `proxy_peers` and `unexpected_peer_requests` (process-local counter); the service's readiness is unchanged (health compatibility). |
| Adapt guard | `edge.check_adapted(config, mode=, upstreams=, relay_ranges=)` | Walks the whole adapted JSON. Every `reverse_proxy`: static upstreams exactly the app, `X-Aegis-Client-Ip` set exactly once to `{http.vars.client_ip}`, no add/delete/replace or response operation, no other `headers` handler touching it. Integrated: no `trusted_proxies`, no `client_ip_headers`. Relay: `trusted_proxies` `static` with exactly the validated ranges and `trusted_proxies_strict`. |

Behaviour change outside the peer check: requests with a method that has no handler now get DRF's
405 before the identity checks (before: an unattested relay answered 503 for them). Found by
`test_secrets_and_view` (POST `/api/v1/setup`).

## Evidence

| Check | Command (as run) | Environment | Result |
|---|---|---|---|
| Unit and view tests: peer and subnet parsing (24 cases), start-up refusal, exact match per family, plan determinism, `/29`, collisions, guard accept/refuse on adapted JSON (integrated, relay, error routes), view behaviour for a wrong peer (6 operations 503, session 401, no attempt/event/session change, counter), sign-out from a wrong peer, IPv4/IPv6/mapped acceptance, an IPv6-only peer refusing IPv4, unconfigured peer | `cd backend && uv run --no-sync pytest -v -rA -p no:cacheprovider identity_tests --ds=apidev.identity_settings` | K1 environment (`identity_tests/k1-env.sh`), PostgreSQL 18 container; Python 3.14 | Full identity suite: see the DEV-068 handoff (local and CI `backend-postgres`) |
| Real-Caddy boundary fixture (I3b, now with a peer per app; two extra apps behind the no-header Caddies) | `cd backend && uv run --no-sync python -m identity_tests.caddy_boundary` | Caddy v2.11.9 (bundle pin), nginx 1.29.8; IPv4 | PASS 25/25 locally; CI `backend-postgres` |
| Disposable Compose fixture, **after** | `python3 -I -B backend/identity_tests/proxy_peer.py --app-image <image> --caddy <bundle Caddy pin> --db <PostgreSQL> --client <nginx pin> [--ipv6]` (repository root) | Local: `aegis-k1-local:dev` (`sha256:9d5591eb…`, development K1 image with this checkout's `backend/` mounted read-only), Caddy v2.11.9, `postgres:18-trixie@sha256:64c8b0d3…`, nginx 1.29.8; IPv4 only (no IPv6 on this host). CI: deploy suite section 86 with the run's product image, the bundle's PostgreSQL and Caddy pins, dual-stack, amd64 and arm64 | Local PASS 34/34 ([log](logs/compose-after-ipv4-local.txt)); CI at `6b671ed`, deploy run 51141275807, dual-stack: PASS 36/36 on amd64 ([log](logs/deploy-51141275807-amd64.txt)) and arm64 ([log](logs/deploy-51141275807-arm64.txt)); accounting in [dev-068.md](../../deploy-accounting/dev-068.md) |
| Disposable Compose fixture, **before** (same live probes against the code before PO-021, revision `c636a21`, `git archive c636a21 backend`) | `... proxy_peer.py --legacy --backend <c636a21 backend/> <same images>` | As above | PASS 10/10 expected old outcomes ([log](logs/compose-before-ipv4-local.txt)) |

### Before/after per control

| Control (PO-021) | Before PO-021 (`c636a21`) | After (DEV-068) | Fixture case |
|---|---|---|---|
| Normal request through Caddy (IPv4) | 401, event records the client | 401, event records the client | N1 |
| Normal request through Caddy (IPv6) | not run (no IPv6 on the local host) | CI section 86 (`--ipv6`) | N2 |
| Forged `X-Aegis-Client-Ip` through the genuine Caddy | overwritten | overwritten | N1 (every client request carries a forged header and `X-Forwarded-For`) |
| Direct access from the edge network with a forged header (wrong peer) | **401 and the event records the forged 192.0.2.66** | 503 `identity-unavailable`, no event; counter | W1 |
| A correctly configured second Caddy at another edge address (wrong peer) | **401, event recorded** | 503, no event | W2 |
| Direct access from the client network | impossible (app not on that network) | impossible | topology; N1 clients are only on `front` |
| Missing peer configuration | **identity available (401)** | identity unavailable (503), readiness `proxy peer not configured`, app healthy | M1 |
| Peer outside the edge subnet | **starts (setting not read)** | start-up refused (exit 3) | M2 |
| Readiness reports the peer | no `proxy_peers` | `proxy_peers` and `unexpected_peer_requests ≥ 1` | H2 |
| Genuine Caddy at the peer address **without** the overwrite | (hazard) | forged value reaches the app: the peer check cannot see it (X1); the guard refuses this configuration (G3, G10) and the live probe detects it (X2) | X1, X2, G3, G10 |
| Adapted routes: integrated and relay rendered configurations | no guard | accepted (G1, G2); refused: missing overwrite (G3), extra `+` directive (G4), delete (G5), other upstream (G6), relay without strict (G7), wider relay range (G8), integrated trusting a proxy (G9), relay without overwrite (G10) | G1–G10 |
| Allocation and collision | no plan | Caddy holds the planned address (P1); Docker refuses a second container on it (P2); dynamic addresses only from the upper half (P3); a subnet in use (P4) or an enclosing overlap (P5) refused | P1–P5 |
| Restart and upgrade | — | same address and verified request after `restart` (R1); identical re-plan (R2); after recreating app (new image tag) and Caddy: same address, healthy, verified (R3) | R1–R3 |
| Health | — | container health check (loopback readiness, as the bundle) healthy in both modes (H1) and with peers unset (M1) | H1, M1 |

The fixture seeds synthetic stand-ins for the installer's `aegis_ops` records and the migration
integrity table (the product's db-init and migration job write these), so that product readiness
can become ready; it uses the PostgreSQL superuser of the disposable container, not the product
roles.

## F-073 correction (DEV-071, COORD-20261222-PO-025)

The PO review (COORD-20261222-PO-024) found that the DEV-068 settings accepted the gateway, pool
addresses and special ranges, and that two spellings of the client header passed the guard in one
order. Corrected in `backend/identity/edge.py`; the ADR-034 D7 note "F-073 correction" states the
rules.

| Check | Command (as run) | Environment | Result |
|---|---|---|---|
| F-073 cases against the corrected module | `python3 -I -B docs/architecture/wp-004-evidence/proxy-peer/f073_cases.py` | Python 3.13 (local), 3.14 (CI `backend checks`) | 28/28 ([log](logs/f073-cases.txt)) |
| The same cases against the DEV-068 module (before) | `... f073_cases.py --edge <6b671ed edge.py> --legacy` | as above | 28/28 old outcomes reproduced: gateway, pool, unplanned host, loopback, link-local, documentation and benchmarking subnets **accepted**, two spellings accepted with the canonical value last ([log](logs/f073-cases-legacy-6b671ed.txt)) |
| Unit and view tests | `cd backend && uv run --no-sync pytest -q -p no:cacheprovider identity_tests --ds=apidev.identity_settings` | K1 environment, PostgreSQL 18 container, Python 3.14 | see the DEV-071 handoff |
| Real-Caddy boundary fixture (each Caddy at network + 2 of its own /29) | `cd backend && uv run --no-sync python -m identity_tests.caddy_boundary --caddy <pin> --nginx <pin>` | Caddy v2.11.9, nginx 1.29.8, IPv4 | PASS 25/25 ([log](logs/caddy-boundary-f073-local.txt)) |
| Compose fixture with G11–G14, H3, M3, M4 | `python3 -I -B backend/identity_tests/proxy_peer.py ...` | local `aegis-k1-local:dev`, IPv4 | PASS 42/42 ([log](logs/compose-f073-ipv4-local.txt)); CI dual-stack: DEV-071 handoff |

Changes in the fixtures: `test_workers` no longer uses loopback as the peer (loopback is refused
now); a test-only WSGI wrapper (`identity_tests/peer_wsgi.py`) presents its loopback client as the
planned peer `172.31.0.2`, as the view tests do through `REMOTE_ADDR`. H2 now checks that the
answer through Caddy carries no addresses and no counter; H3 checks both on loopback inside the
app container.

**Fixture follow-up (DEV-071 addendum).** Deploy job 158359778862 (arm64, revision `e8832e8`)
failed N2 in both modes: the fixture wrote the expected IPv6 client address with the random run
id as text (`fd00:ae9e:071b:...`), while the app records the canonical form (`fd00:ae9e:71b:...`).
It happens when the run id's third hex digit is 0 (about 1 run in 16) and was latent since
DEV-068; product behaviour was correct. The fixture now builds every subnet and address with
`ipaddress` in canonical form ([log](logs/f073-fixture-canonical-ipv6.txt): the old and
corrected `fronts()` for run ids with and without a leading zero, and the local fixture 42/42).
Deploy accounting for the corrected revision: [dev-071.md](../../deploy-accounting/dev-071.md).

## Not verified

- IPv6 locally (the DEV host has no IPv6); IPv6 runs only in CI section 86.
- The product installer, bundle and product Caddyfile (unchanged by design; O1).
- More than one app replica or Caddy instance; a relay operator proxy other than nginx; mTLS relay
  (covered by the I3b fixture, not repeated here).
- The before run covers the live probes only (no guard or allocation existed before PO-021).
