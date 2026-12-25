<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 O1 proxy integration (DEV-089, COORD-20261224-PO-006; corrected in DEV-091)

ADR-034 D7 (DEC-029 D7 O1 decision, DEC-067): the reviewed edge allocator and adapt guard of
`backend/identity/edge.py` (DEV-068, F-073 correction DEV-071) now drive the **product**
installer, deployment bundle and Compose/Caddy rendering. DEV-089 was reviewed with Changes
Requested (DEC-069: F-091, F-092); the corrections are in [f091-f092](f091-f092/README.md)
(DEV-091, COORD-20261224-PO-009), reviewed in COORD-20261224-PO-010: F-092 closed, F-091 open. DEV-092: [provenance design proposal](f091-provenance/README.md) and [DEC-070 option A and F-093 evidence](dec070-f093/README.md), reviewed in COORD-20261224-PO-012 (DEC-071: amended option C). DEV-093: [installation-owned networks and the F-093 correction](po013/README.md) (COORD-20261224-PO-013), reviewed in COORD-20261225-PO-001 (DEC-072: F-093 closed, F-091 open, F-094 new). DEV-094: [safe edge replacement and operator reconciliation](dec072/README.md) (COORD-20261225-PO-002). Not accepted.

Not part of this change (PO-006 item 2): no identity route or other protected route, no
`AEGIS_CLIENT_ADDRESS` attestation or other application trust activation (the product app image
does not read the new variables), no Unix socket, no new dependency, no migration, no K1 reset,
no contract change, no production access. Further activation needs same-origin runtime parity,
CSRF, migration/recovery, C-15i and the PO contract lock.

## 1. What changed

| Part | Where | Behaviour |
|---|---|---|
| Single source | `deploy/release/build-release.sh` | Packs `backend/identity/edge.py` unchanged as `aegis_edge.py` into every signed bundle (`--no-edge` only for the pre-integration test fixture). `edge.py` stays standard library only and imports on Python 3.9 (checked with CPython 3.9.25). Relay range validation moved into it (`parse_relay_cidrs`; `identity.boundary` keeps its API and messages). |
| Settings | `aegisctl init --ipv4-edge/--ipv6-edge/--relay-trusted-cidrs`; `AEGIS_IPV4_EDGE` (default `10.174.91.0/24`), `AEGIS_IPV6_EDGE`, `AEGIS_RELAY_TRUSTED_CIDRS` | Family checked per key; `edge.plan` limits (private ranges, IPv4 /16–/29, IPv6 /48–/124, host bits zero); relay ranges at most 64, none wider than /16 or /48, no `/0`, only in relay mode. Messages name the setting, not the value. |
| Plan | `Install.edge_settings` | Gateway network + 1, Caddy network + 2, Docker's range the upper half; app `AEGIS_PROXY_PEERS`/`AEGIS_PROXY_EDGE_SUBNETS` from the same plan; Caddy `AEGIS_CLIENT_TRUST` (`relay` only with validated ranges, otherwise `none`). |
| Compose | `deploy/bundle/compose.yaml`, `compose.ipv6.yaml` | Edge `ipam` and Caddy's `ipv4_address`/`ipv6_address` only from variables `aegisctl` sets (`:?` refuses a missing one); the app gets the pair; no app port. |
| Caddy | `deploy/bundle/caddy/Caddyfile`, `trust-none.caddy`, `trust-relay.caddy` | `header_up X-Aegis-Client-Ip {client_ip}`; `X-Forwarded-Host {host}`; trust snippet imported by `AEGIS_CLIENT_TRUST`: none, or `trusted_proxies static <ranges>` + `trusted_proxies_strict`. |
| Collision check | `Install.taken_networks` | Every other Docker network, every host route (procfs; default routes and routes inside the own edge network excepted) and the relay ranges; unreadable sources refuse. Since DEV-091 the own edge network is excepted only by its attributed ID; a network under its name that is not this installation's refuses (F-091). |
| Effective check | `Install.edge_effective` (install preflight, update preflight with the previous release still serving, every start, `proxy-check`) | `docker compose config` must equal the plan (ipam, internal, IPv6 flag, only Caddy with a fixed edge address, app pair, no app port, proxy trust values) and `caddy adapt` of the bundle's Caddyfile in the pinned Caddy image (offline, read-only, all capabilities dropped, uid 10002) must pass `edge.check_adapted`. Refusal = exit 5, nothing changed. Since DEV-091: first every existing project network must be attributable (F-091), and app and proxy must both be attached to `edge` (F-092). |
| Live check | `Install.edge_running_problems` after `up` | Live IPAM and Caddy's addresses equal the plan, else the start fails. Since DEV-091 also: the network is this installation's, and the running proxy and app are members of that network ID (F-092). Correction of the DEV-089 text: a live failure after an update's cutover does not roll back; the journal stays at `finalizing` for `aegisctl resolve`. |
| Edge transition | `Install.settle_edge_network` (before one-off app containers and `up`) | When the release to run declares another layout and no running container uses the network: remove it and the project's stopped containers referencing it; Compose recreates them. Since DEV-091 only an attributed network, its ID checked again, and only this installation's stopped containers, all by ID (F-091). |
| Diagnostics | `aegisctl proxy-check` | Read-only: plan, app pair, client trust, relay ranges, live comparison (exit 1 on a live difference, 5 for a release without plan). |

## 2. Evidence (deployment suite, amd64 and arm64)

See section 3 for the runs. Fixture releases (`deploy/tests/build-fixture-releases.sh`): `fedge`
(product bundle), `fbadcaddy` (Caddyfile without the overwrite line), `fbadedge` (Caddy on the
gateway), `f2pre` (f2 with the pre-integration bundle in `deploy/tests/fixtures/pre-edge-bundle`,
no `aegis_edge.py`), and the existing `ffail` (failing migration). The N2 probe is
`deploy/tests/edge-probe.py`.

| PO-006 item | Section | Check |
|---|---|---|
| Upgrade from before the integration | 87 A, D | pre-integration installation has no plan (`proxy-check` refused); update to `fedge` recreates the edge network as planned, Caddy at `.2`, app in the upper half, app pair equals the plan, no app port |
| Verify before apply, preserve previous deployment | 87 B | `fbadcaddy` and `fbadedge` refused by the update preflight (exit 5), no journal, same release, edge network unchanged, still serving |
| Upgrade failure and rollback | 87 C, G | `ffail` from the pre-integration release and from the integrated release: exit 2, `PREVIOUS_EXACT`, previous release serving, plan intact |
| Restart | 87 F | stop/start, `docker restart` of the proxy, Compose recreation of the proxy: address unchanged, `live_problems` empty |
| N2 forged headers, exact peer | 87 E, 25, 70, 85 | probe in the app's place sees exactly one `X-Aegis-Client-Ip` (two forged spellings replaced) from the planned peer; `whoami` through Caddy: one valid client address, not the forged one, `REMOTE_ADDR` = planned peer |
| Relay | 70 | without ranges the client address is the operator proxy's; `/8` and `0.0.0.0/0` refused before anything changes, still serving; with the ingress range Caddy trusts the operator's `X-Forwarded-For` strictly and sets `127.0.0.1`; `X-Forwarded-Host` stays Caddy's |
| Dual stack | 85 | `proxy-check` plan with Caddy at `::2` and `.2`; forged header replaced over IPv6 |
| Collisions, negative configuration | 87 H | same subnet as another installation, a decoy network, a host route (where the runner has one), public subnet, `/30`, host bits, IPv6 value for the IPv4 key, relay ranges in integrated mode: all exit 5, no container, nothing installed |
| Unchanged behaviour | 25–38, 86, 95 | health, metadata, rate limiter sections, protected path `/api/v1/session` 404, isolated proxy fixture (86) and clean-host install (95) unchanged |

## 3. Runs and results

Tested revision `8b3555acf3b59e4b33cc29792acbab15bc1575f9ff75bb82ca62fb3e9ddd915e`: deploy push
run 51585600647 and pull request runs 51585606519, 51585610126, all six jobs (amd64 and arm64)
976 ok, 4 mismatches (the known F-076 and F-018 gates), 12 info; ci and the PostgreSQL major
comparison green. The first run at `f829cf5` failed on 57 new checks; causes and fixes are
reconciled in [dev-089.md](../../deploy-accounting/dev-089.md) section 1.

Observed at `8b3555a` (amd64 push job 159438088019):

- N2 probe: `{"peer": "10.174.98.2", "client_ip": ["172.22.0.1"], "xff": ["172.22.0.1"]}`; both
  forged spellings (`203.0.113.67`, `198.51.100.67`) replaced.
- `whoami` through Caddy after the update to `fedge`: `remote_addr` `10.174.98.2`,
  `X-Aegis-Client-Ip` `172.22.0.1`, `X-Forwarded-Host` `aegis.test`.
- Trusted relay: `X-Aegis-Client-Ip` `127.0.0.1` (the operator's client), `X-Forwarded-For`
  `127.0.0.1, 172.19.0.1`, `X-Forwarded-Host` `aegis.test`, `remote_addr` `10.174.91.2`.
- Rollback across the integration: `edge network …_edge removed with 2 stopped container(s):
  release ffail declares another layout`, then `PREVIOUS_EXACT`, `f2` serving; the update to
  `fedge` then recreates the planned network (`10.174.98.0/24 10.174.98.1 10.174.98.128/25`).
- Host-route collision exercised with the runner's `10.1.0.0/24` route.

Local checks (Linux x86_64, Docker 29, Compose v5.7.1 and v2.38.2): identity tests 590 passed
(`AEGIS_TEST_PG_CONTAINER`), `f073_cases.py` 28/28, ruff clean, `edge.py` and `aegisctl` import
on CPython 3.9.25, section 87 A–D and G reproduced with both Compose versions.

## 4. Commands

```sh
bash deploy/release/build-release.sh <image> <out> <key>          # bundle now contains aegis_edge.py
aegisctl init ... [--ipv4-edge 10.174.91.0/24] [--ipv6-edge fd00:…/64] [--relay-trusted-cidrs <ranges>]
aegisctl proxy-check                                               # read-only plan and live comparison
AEGIS_TEST_DISPOSABLE=1 bash deploy/tests/run-deployment-tests.sh <work> <logs>   # sections 70, 85, 87
```

## 5. Operator impact

- Upgrading an existing installation to the first release with the plan recreates the `edge`
  network once (default `10.174.91.0/24`; choose another with `AEGIS_IPV4_EDGE` if that range is
  in use, the update refuses a collision before anything changes). A rollback to an older release
  recreates it again. The previous release's stopped app and proxy containers are removed and
  recreated in that step; their logs go with them.
- Relay installations: nothing changes unless `AEGIS_RELAY_TRUSTED_CIDRS` is set; it is refused
  in integrated mode.
- The operator guide `docs/installation/deployment.md` describes the settings and `proxy-check`;
  the PO-owned `install-and-upgrade.md` is not changed (the upgrade note above is for the PO).

## 6. Remaining risks and limits

- No application behaviour depends on the plan yet; the product app image does not read the new
  variables. Activation (identity routes, attestation, the D7 unavailable behaviour) needs the
  steps listed above and PO review.
- The collision check sees Docker networks and the host's routing table, not addresses used
  elsewhere on the LAN without a route on this host.
- `settle_edge_network` relies on Compose recreating the removed network and containers; verified
  with Compose v2.38.2 and v5.7.1 only.
- The guard trusts the pinned Caddy's `adapt` output; a Caddy behaviour change needs the guard
  re-run (it runs on every start, so a changed pin is checked before use).
- IPv6 is verified on hosted runners only (the DEV container has no IPv6 stack).
