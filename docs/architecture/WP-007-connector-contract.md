<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007: INT-001 connector contract, proposal v0.1 (COORD-20261226-PO-014)

| Field | Value |
|---|---|
| Status | **Proposal for PO review. Not approved, not integrated, not activated.** |
| Stream | WP-007, isolated implementation on `claude/project-thread-vubuqz` from `fbcc174` (WP-004 candidate, not accepted) |
| Code | `backend/outbound/contract.py`, `backend/outbound/conformance.py`, `backend/outbound/synthetic.py` |
| Requirements | INT-001 (connector contract), NFR-017 (versioned contracts), NFR-019 (unavailable status with time of last success), SEC-005 (egress and SSRF controls), ADM-022 (destination allowlist) |
| Depends on | The outbound client in `backend/outbound/client.py` (DEC-032 P1-P9). No other product code |

## 1. Scope of the contract

A connector is a versioned module that reads one kind of external source. It offers seven
operations. Six are mandatory; `discovery` is an optional capability.

| Operation | Mandatory | Network | Purpose |
|---|---|---|---|
| `contract_version` | yes | no | Exact version string, `INT-001/0.1` in this proposal |
| `capabilities()` | yes | no | Optional capabilities the connector implements. Known set: `{discovery}` |
| `validate(settings)` | yes | **no** | Checks non-secret settings only. Returns `Validation(ok, problems)` with closed, value-free problem texts |
| `test_connection(settings)` | yes | one attempt | Returns `ConnectionResult(ok, reason)`; `reason` is a closed token such as `unavailable:timeout` |
| `discover(settings)` | only with `discovery` | via fetcher | Resources with stable, unique identifiers |
| `collect(settings, resource_id, cursor)` | yes | via fetcher | One page of raw records and an opaque `next_cursor` (or `None`) |
| `normalise(raw)` | yes | **no** | Maps one raw record to `Record(source_id, fields)`. Pure and idempotent |
| `health()` | yes | no | Last recorded `HealthStatus` (NFR-019) |

## 2. Rules the host enforces

- **Secrets are out of contract.** Settings are plain, non-secret strings. Credentials are
  referenced through WP-006 and resolved by the host. A connector never receives a secret
  in `settings` and never returns one in a result, reason, status or problem text.
- **No sockets in connectors.** A connector receives a `Fetcher` (`str -> bytes`) from the
  host. The host builds it from `outbound.client.bytes_fetcher(policy)`, so every request uses the
  central allowlist, pinning, deadline and redaction rules. A connector that calls `socket`,
  `urllib` or `requests` directly is outside the contract.
- **Errors are closed.** A failed fetch surfaces as `OutboundError` with one of the rule names in
  `outbound.client.Rule`. The connector maps it to a reason string; it never includes a URL with
  path, query or user information.
- **Health keeps the last success.** `unavailable` carries the reason and the time of the last
  success. One attempt per observation: no retry loop inside a connector.
- **Versioning.** A change that alters an operation's signature, result shape or error set
  increments the minor version while the contract is `0.x`. Connectors declare the exact
  version they implement.

## 3. Proposed defaults and limits

- Settings: the synthetic connector accepts `base_url` only. Real connectors need their own
  ADR for each setting, including the allowlist entry the host must add.
- Pages: `collect` returns at most the page size the connector declares. Cursors are opaque
  strings; the host stores none beyond the next call.
- Records: `Record.fields` values are strings. Source identifiers are required and non-empty.

## 4. Conformance suite

`outbound/conformance.py` runs `check_connector(Harness)` and returns the names of failed checks;
an empty list means conformance. The harness controls the upstream (available or not), counts
outbound requests and supplies a canary that must never appear in a result.

| Check | Requirement |
|---|---|
| C1 contract version | Declares `INT-001/0.1` |
| C2 capabilities known | Only known optional capabilities |
| C3 validate accepts / refuses / no network / redacted problems | `validate` is pure |
| C4 connection ok; refused with a closed reason; no canary in reason | `test_connection` contract |
| C5 discovery stable and unique | `discover` is repeatable |
| C6 collect repeatable; next cursor shape | opaque cursors |
| C7 normalise idempotent; source id present | pure normalisation |
| C8 available after success; unavailable keeps last success; closed reason; no canary in health | NFR-019 |

`tests` in `backend/outbound_tests/test_conformance.py` run the suite on the synthetic connector
(must pass) and on three mutants that must fail: a `validate` that fetches (C3), a
non-idempotent `normalise` (C7), and a health status that forgets the last success (C8).

## 5. What is not in this proposal

- Real providers, stored credentials, configuration API or UI, Compose networks, Caddy egress,
  `aegisctl` settings, activation. Excluded by COORD-20261226-PO-014.
- Network-level enforcement for the integration slot holder: the app and connector containers
  need an egress path only to the proxy or the allowlisted destinations, enforced by network
  topology (not by the client alone), plus a configured proxy address that the policy validates.
  The client refuses forbidden destinations; it cannot stop a process that bypasses it.
- A bounded resolver pool. A stalled `getaddrinfo` is abandoned at the deadline, not cancelled
  (see the F-067 notes in `docs/architecture/wp-007-evidence/client/README.md`). The product
  client keeps that limit. Stalled lookups can still accumulate threads until the resolver returns.

## 6. Decisions requested from the PO

1. Approve or amend INT-001 `0.1` as the proposal shape (sections 1-3).
2. Confirm that the host, not the connector, builds the fetcher and holds all secrets (WP-006).
3. Confirm the bounded resolver pool is a required condition before any real connector is integrated.
