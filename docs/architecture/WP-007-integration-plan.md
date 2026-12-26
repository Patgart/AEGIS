<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007: integration plan for the outbound client and connectors

| Field | Value |
|---|---|
| Status | **Plan, updated by DEC-093 (PO-027). No integration is authorised by this document.** The destination administration and health tables are built in isolation in `backend/outbound_admin/` and proven on disposable PostgreSQL. |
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

DEC-093 status: the egress proxy (section 2) is **not approved**. It needs a comparison and the
owner's decision before the first real connector. v0.1 ships no real connector, so no container
receives an outbound route for connectors. No enforcement component reads the database directly.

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

- **Storage:** a PostgreSQL table `outbound_destination` (host, port, scope, authorised CIDRs,
  enabled, version), implemented in `backend/outbound_admin/schema.sql`. It replaces a static file.
  The client reads it into a `Policy` at the start of each job (D3).
- **Authorisation rules (DEC-093):** loopback, link-local, metadata, multicast, unspecified and AEGIS's
  own networks are refused. A private range needs organisation scope, a fresh second factor and its
  own audit event (`destination-internal-authorised`). Public and reserved ranges are not
  authorisable.
- **Optimistic version:** every change names the version it was made against; a stale version is
  refused (`stale-version`). Removal disables the row, so existing bindings keep their meaning.
- **Permission:** `outbound.destinations.manage` (WP-005 interface, `Permissions.allowed`). Read
  access is a separate permission.
- **Audit (WP-006 stand-in):** `destination-added`, `destination-changed`, `destination-removed`,
  `destination-refused`, `destination-internal-authorised`, each with actor, host and port. The
  runtime role can append but not edit or delete audit events (tested).
- **Validation at write time:** the same rules as `Policy.__post_init__`: lower-case host, valid
  ports, no authorisation for an unlisted host, forbidden proxy addresses refused unless
  authorised. A rejected change writes no row and an audit event `destination-refused` with the
  closed reason.
- **Propagation:** a change takes effect at the next job. Jobs already running keep the policy they
  started with, so a removal cannot be undone mid-fetch by a racing change.

## 4. Health with the time of last success (NFR-019)

- One row per connector (`outbound_health`): status (`unknown`, `available`, `unavailable`), closed
  reason (a `RULE_NAMES` member, enforced by a database check), `last_success` and `last_attempt`.
  A failure keeps `last_success`; a success clears the reason (tested).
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

## 3a. PO-030 corrections to allowlist administration (COORD-20261226-PO-030)

- **Organisation authority (F-140):** `scope = organisation` is an authority granted by the
  permission port (`outbound.organisation.authority`), checked on add and change. The scope argument
  alone authorises nothing. Internal ranges still need a fresh second factor and their own audit event.
- **Embedded IPv4 forms (F-141):** ranges in `::ffff:0:0/96`, `64:ff9b::/96`, `64:ff9b:1::/48`,
  `::/96`, `2002::/16` and `2001::/32` are refused as authorisations. The client judges an address in
  those forms by its inner IPv4 address (`Policy.authorises`, `forbidden`). The AEGIS networks are a
  required argument of `Admin`; the database does not know them, so the application refuses them.
- **Database backstop (F-142):** a trigger refuses never-authorisable and embedded ranges in
  `authorised_cidrs`. The runtime role has column-level grants only: host and port cannot change; a
  binding's connector, purpose, destination, header and reference are fixed; revocation is final.
  A reference must start with `cred:<connector_id>/`.
- **Versioned policy read (F-143):** `Admin.policy_snapshot()` reads the enabled destinations in one
  REPEATABLE READ snapshot with a revision (`outbound_policy_state`, bumped by trigger on every
  destination change). A job builds its `Policy` from one snapshot and records the revision.
- **Revocation (F-143):** `Admin.revoke_binding` (permission `connector.credentials.manage`) sets
  `revoked`, audited as `credential-revoked`. A second revocation is refused (`already-revoked`).
- **Disable needs no second factor (F-143):** a change that names neither cidrs nor scope changes no
  authorisation and needs no second factor. Changing cidrs or scope is checked in full.
- **Closed errors (F-144):** database errors become closed codes (`database-refused`, `not-permitted`,
  `already-exists`, `already-bound`); a malformed host, connector or health reason is refused before
  it reaches the database (`invalid-destination`, `invalid-connector`, `invalid-reason`).
- **Proof:** the administration tests need `AEGIS_OUTBOUND_ADMIN_TEST_DSN` and fail without it. They
  run on the CI PostgreSQL 18 service (trust authentication, throwaway, synthetic data) in schema
  `aegis`, owned by role `aegis_migrator`, with the runtime role `aegis_app` reached by `SET ROLE`.

## 3b. Event mapping and shared files (PO-038, DEC-096, COORD-20261226-PO-038)

**Event names (DEC-096).** The action names are fixed by DEC-096 (governance 4763435). Seven WP-007
names stay as they are. A refusal is not a separate action: it records the attempted action with
outcome `refused`. The two refusal names of this package therefore disappear at integration.

| WP-007 name in this package | Action at integration (`identity_securityevent`) | Outcome | Write mode (WP-006, section 5) |
|---|---|---|---|
| `destination-added` | `destination-added` | `succeeded` | Same transaction as the change |
| `destination-changed` | `destination-changed` | `succeeded` | Same transaction |
| `destination-removed` | `destination-removed` | `succeeded` | Same transaction |
| `destination-internal-authorised` | `destination-internal-authorised` | `succeeded` | Same transaction |
| `destination-refused` | the attempted action (`destination-added` or `destination-changed`) | `refused` | Best effort, own savepoint |
| `credential-bound` | `credential-bound` | `succeeded` | Same transaction |
| `credential-revoked` | `credential-revoked` | `succeeded` | Same transaction |
| `credential-refused` | the attempted action (`credential-bound` or `credential-revoked`) | `refused` | Best effort, own savepoint |
| `credential-job-summary` | `credential-job-summary` | `succeeded` | One per job and credential, with counts (D10) |

The counts and references of an event go into a bounded `detail` column of `identity_securityevent`
(no value, no secret, no free text). The separate `outbound_audit_event` table is not integrated; it
is the stand-in of section 3 and disappears with this package's integration.

**Shared files.** The files this package changes that other streams also touch, and where:

- `.github/workflows/ci.yml`: the "WP-007 outbound client and connector conformance tests" step in the
  `backend-postgres` job, with `AEGIS_OUTBOUND_ADMIN_TEST_DSN` (PO-030). Other streams edit the same job.
- `backend/pyproject.toml`: `[tool.mypy] files` and `[tool.ruff.lint.per-file-ignores]` for the four
  WP-007 packages.
- `.gitleaksignore`: the reviewed PO-020 and PO-022 lines (already in the base branch as of 46be153).
- `project/status/streams/WP-007.md`: this stream's status only.
- `backend/outbound/`, `backend/outbound_tests/`, `backend/outbound_admin/`, `backend/outbound_admin_tests/`
  and `docs/architecture/WP-007-*.md` belong to this stream alone.

Integration order: after WP-006 has the action names in `identity_securityevent` (DEC-096), and after
WP-005 supplies the real `Permissions` and `SecondFactor` ports. No product wiring, route, Compose or
credential storage is part of this stream.
