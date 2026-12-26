<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007: credential reference design for connectors (DEC-089, coded against DEC-092 / ADR-036)

| Field | Value |
|---|---|
| Status | **Design only, updated by DEC-093 (PO-027).** No encryption code, no value storage, no provider. The binding and health administration is implemented in isolation (`backend/outbound_admin/`). |
| Requirements | SEC-005 (egress and secret handling), INT-001 (no secrets in the contract), WP-006 (stored credentials, sealing), WP-005 (permissions), WP-006 audit events |
| Depends on | INT-001 0.1 (approved for isolated connectors, DEC-091). ADR-036 data keys as revised under DEC-092 (active key chosen by the database row, shared lock per encrypting transaction, restore with retired keys) |

## 0. DEC-093 amendments (implemented in `backend/outbound_admin/`)

- An administrator binds a credential reference to one connector and to exact destinations when it
  is created. The host refuses a reference that belongs to another connector or destination
  (`may_attach`). A change of connector settings or allowlist never redirects a credential, because
  the binding points at the destination row by identifier.
- Values are write-only. The administration API takes a reference, never a value. No table has a
  value, secret, token, password or ciphertext column (tested).
- The header name comes from a fixed list: `Authorization`, `X-Api-Key`. Other names are refused.
- The reference format is `cred:<connector>/<purpose>`, checked by the database and by the service.
- Audit: one `credential-job-summary` event per job and credential, with counts (D10). Refusals are
  audited in their own transaction, so they survive the rollback.

## 1. Rule

A connector never receives, stores, logs or returns a credential value. It names a credential by
an opaque **reference**. The host resolves the reference at request time, attaches the value
itself, and keeps the value out of every result, error, status and log line.

This keeps the INT-001 settings non-secret (`validate` stays pure) and the `Fetcher` shape
(`str -> bytes`) unchanged.

## 2. The reference

- Form: `cred:<connector_id>/<purpose>` where `purpose` is a short slug from the connector's
  declared set (for example `api-token`). The reference is a database identifier, not a name
  that can be guessed from a value.
- Stored in the connector's settings as a plain string. It is non-secret: knowing it lets nobody
  use the credential without the host's permission check.
- The connector declares its purposes in its manifest. A reference for an undeclared purpose is
  refused at `validate`.

## 3. Placement

- v0.1 supports one placement: an HTTP header named by the connector's manifest, for example
  `Authorization: Bearer <value>`. Query-string and body placement are refused, because they
  land in logs and proxies.
- The host adds the header after the policy check and before the TLS connection. The header
  value is not part of any URL, error or trace. The client's error text already names only a
  rule and `https://host:port`, so the value has no path to an error.
- Redirects: the credential header is sent only to the host that the reference was declared for.
  A redirect to another host drops it (the policy already refuses an unlisted host).

## 4. Resolution order

1. The connector asks the host to make a request with a reference, through `Fetcher`.
2. The host checks the permission for the requesting connector (`connector.run`).
3. The host loads the credential row. If it is missing, revoked or in its grace period past
   `valid_until`, the request is refused before any network call with the closed rule
   `unavailable:credential` (decision D1).
4. The host opens the value under the ADR-036 data key (design only). The plaintext lives in
   memory for the request and is not cached on the connector.
5. The client sends the request. Outcome is reported as usual.

## 5. Storage (design, no code)

- A `cred` row per reference: id, connector id, purpose, key id, ciphertext, created, rotated,
  revoked, `valid_until`, version. Ciphertext is sealed with the active ADR-036 data key.
- Writes are host-side only, through a permission-checked command: `connector.credentials.manage`
  (WP-005). Reads for a request happen only inside the host, under the same permission check.
- Version history: a rotation adds a version; the previous version stays for a grace period so
  in-flight requests complete. After the grace period it is destroyed.
- Restore: a dump restores reference rows. Values are restored only through the ADR-036 restore
  path (retired keys returned for decryption, custody checked). A reference without a restorable
  value is refused, not guessed.

## 6. Lifecycle events (WP-006 audit)

| Event | Written by | Carries |
|---|---|---|
| `credential-created` | host command | reference id, purpose, actor |
| `credential-rotated` | host command (not yet implemented) | reference id, new version, actor |
| `credential-revoked` | host command (not yet implemented) | reference id, actor, reason code |
| `credential-job-summary` | host, once per job and credential | reference id, connector id, counts of used and refused requests (DEC-093 D10) |
| `credential-refused` | host | reference id, closed rule |

No event carries a value, a header, a URL path or a query. The role that writes each event
follows the rule in DEC-092: the application role may not write a key event, so the credential
events are written by the same host path that holds the permission check.

## 7. Failure and redaction tests (for the conformance suite at integration)

- Canary credential: a value with a unique canary string. It must not appear in any `Response`,
  `OutboundError`, `HealthStatus`, `Record`, trace, log line or audit event. A failing variant must
  be caught, as in the INT-001 redaction checks.
- Revoked and expired references are refused before any socket is opened (trace shows no dial).
- A redirect to another host does not carry the header.
- A connector cannot obtain a value: it has no method that returns one, and `Fetcher` returns
  bytes only.

## 8. Not in this design

- Encryption, key generation, KDF and storage code. These wait for the amended ADR-036 model
  (DEC-092) to pass review.
- Credential types other than a static token: OAuth refresh flows need their own design and
  decision.
- Provider-specific placement or signing schemes.

## 9. PO-030 amendments (COORD-20261226-PO-030)

- A reference names one connector: the table requires `reference` to start with `cred:<connector_id>/`,
  and the application refuses any other binding (`invalid-reference`).
- A binding's connector, purpose, destination, header and reference cannot change; the runtime role has
  no privilege to change them, and a trigger refuses it for every role.
- Revocation is final. `revoked` cannot return to false (trigger). A revoked binding is never attached
  (`may_attach` is false). The revocation is audited as `credential-revoked` with the reference only.
- No value column exists; the test `test_no_table_holds_a_value_column` still holds.
