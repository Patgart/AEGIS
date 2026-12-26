<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007: integration plan for the outbound client and connectors

| Field | Value |
|---|---|
| Status | **Plan for PO review. No integration is authorised by this document.** |
| Owner at integration | The WP-004 integration slot holder (Compose, Caddy, `aegisctl`, settings, image) with WP-005 and WP-006 for permissions and audit |
| Depends on | INT-001 0.1 (DEC-091), the credential reference design (`WP-007-credential-reference-design.md`), the resolver pool (`backend/outbound/client.py`, `ResolverSlots`), DEC-032 P1-P9 |

## 1. CA bundle delivery (DEC-091)

- **Image bundle (default):** the application image ships a fixed CA bundle file at a read-only
  path, for example `/etc/aegis/outbound-ca.pem`. Its SHA-256 is recorded in the release manifest
  and checked by `aegisctl` before cut-over, like the image digests.
- **Operator bundle (override):** the operator may point `aegisctl` at their own PEM file. The
  file is copied into the bundle path, hashed, and recorded in the installation record. A change
  needs an operator action and a restart of the worker that sends outbound requests.
- No environment variable chooses the bundle. The client already ignores `SSL_CERT_FILE`.
- Test: the bundle hash in the running container matches the manifest; a rogue bundle is refused
  with `tls-verification-failed` (the N-7 case, run in the deployed image).

## 2. Network-level egress enforcement (Compose)

The client refuses forbidden destinations, but a process that skips the client must be stopped
by the network. The integration design:

- Application, worker and database containers join only `internal: true` networks, as today.
- A single egress proxy container joins an `egress` network with a route out. It is the only
  container with an external route.
- The application and workers reach the proxy by name. The client sends `CONNECT <validated
  literal>:<port>` (P7), so the proxy does not resolve names differently.
- The proxy allows CONNECT only to destinations that appear in the allowlist table (section 3).
  A second, independent check sits at the proxy, so a destination passes only if both the client
  and the proxy allow it.
- Tests (extend the deployment suite at integration, not in this stream): no default route from
  the app and worker containers; direct TCP to a public address fails; CONNECT to an allowlisted
  destination succeeds; CONNECT to any other destination, a private address or the metadata
  address fails at the proxy.

## 3. Destination allowlist administration

- **Storage:** a PostgreSQL table `outbound_destination` (host, port, authorised CIDRs, enabled,
  version). It replaces a static configuration file, so that administrators can change it at
  runtime. The table is the source of truth. The client reads it into a `Policy` at the start of
  each job, never caches it longer than one job (decision D3).
- **Permission:** `outbound.destinations.manage` (WP-005). Read access is a separate permission.
- **Audit (WP-006):** `destination-added`, `destination-changed`, `destination-removed`, each with
  actor, host and port. The authorised CIDR list is itself an exception to P3, so an entry with a
  CIDR also writes `destination-authorised`.
- **Validation at write time:** the same rules as `Policy.__post_init__`: lower-case host, valid
  ports, no authorisation for an unlisted host, forbidden proxy addresses refused unless
  authorised. A rejected change writes no row and an audit event `destination-refused` with the
  closed reason.
- **Propagation:** a change takes effect at the next job. Jobs already running keep the policy they
  started with, so a removal cannot be undone mid-fetch by a racing change.

## 4. Health with the time of last success (NFR-019)

- One row per connector: status (`unknown`, `available`, `unavailable`), closed reason (a
  `RULE_NAMES` member, never a URL), `last_success` timestamp and the time of the last attempt.
- The worker updates it once per scheduled attempt. There is no retry loop inside a connector.
- The UI shows the status, the reason and the age of `last_success`. Data collected before the
  last success is marked stale when the status is `unavailable`.
- Metrics (WP-008): a bounded gauge per connector, labelled by connector id and status only, with
  no destination or reason text.

## 5. Behaviour without a network (ADM-022, NFR-019, NFR-008)

- The product works with no outbound route: `validate`, `normalise` and the UI do not need the
  network, and no connector is required for the core product.
- Each attempt fails within the deadline (default 30 s) with `unavailable:*`. The job records the
  failure and stops; it does not loop.
- Stored data stays readable and shows its staleness. No feature silently substitutes empty data.
- Installation and update with no network need pre-staged images (WP-068, already noted in the
  inventory). Outbound connectors are disabled by default in an offline install.
- Test: with the egress network removed, every connector reports `unavailable` with a closed reason
  in bounded time, the UI renders stale data, and no job retries.

## 6. Sequence at integration

1. WP-004 slot holder adds the `egress` network, the proxy service and the bundle files. No
   connector is enabled.
2. WP-005 adds the two permissions; WP-006 adds the audit events and the credential tables, as
   designed in section 5 of the credential note, after the encryption model is reviewed.
3. The `outbound_destination` table and the health table are added with their migrations.
4. One real connector is integrated in a separate, reviewed change, after the resolver pool,
   credential design and proxy tests pass. Until then the synthetic connector is the only one.

## 7. Out of scope

- Real providers, OAuth flows, provider-specific signing.
- Any change to `backend/src/aegis/` made by this stream. Integration is the slot holder's work.
