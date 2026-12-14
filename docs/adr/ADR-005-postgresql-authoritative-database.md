<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-005 — PostgreSQL as the authoritative database, with its driver packaging

| Field | Value |
|---|---|
| Status | **Proposed, revisions requested** (2026-12-14). PostgreSQL 18 is the selected design baseline. Role separation and driver packaging remain pending. |
| Date / proposer | 2026-12-14, DEV |
| Approver | PO (pending). Driver packaging is DEC-027 D-04, the database is D-05. |
| Related | ADR-001, ADR-002, ADR-003, ADR-019, ADR-027, ADR-028, DEC-027, DEC-028, DEC-034, NFR-010, NFR-013, SEC-009, WP-002, WP-009 |
| Evidence | [WP-002 design](../architecture/WP-002-deployment-design.md) sections 2, 3 and 5; [probe logs](../architecture/wp-002-evidence/logs/run-41f7876/) |

## Context

ADR-001 keeps job state and all authoritative records in PostgreSQL. WP-001 ran PostgreSQL 18.7 only in an unhardened probe. WP-002 must choose the version, container mode and driver packaging for the first deployable slice.

## Options

| Option | Notes | Evidence |
|---|---|---|
| **PostgreSQL 18 (official image, Debian trixie) — proposed** | Current major, EOL 2030-11. amd64 and arm64 in the index | 18.7 ran as UID 999, read-only root, no capabilities, no published port, SCRAM and data checksums; migrations, advisory lock, dump and restore PASS |
| PostgreSQL 17 | One more year of maturity, shorter support | Not probed |
| Alpine-based image | Smaller; musl differences and collation behaviour | Not probed |
| **Driver A: `psycopg[binary]` 3.3.10** | Bundles 14 libraries incl. libpq, OpenSSL and krb5; LGPL-3.0-only | PASS in probe; Syft did not list the bundled libraries as packages |
| **Driver B: `psycopg` / `psycopg[c]` + Debian `libpq5` — proposed for releases** | Libraries become Debian packages: visible in the SBOM, patched by Debian security | Not probed (Debian mirrors unreachable from the DEV environment) |

## Decision (proposed)

- Use PostgreSQL 18, official image, pinned by digest, in the hardened mode above, on an internal network only.
- Enable SCRAM authentication and data checksums at initialisation.
- Ship released images with driver B once it is proven in CI on amd64 and arm64.
- Keep driver A as the development default and fallback until then.
- Product data never uses another database engine. The broker (WP-008) is not authoritative.

## Consequences

- **Security:**
  - With driver B, the TLS and Kerberos libraries follow Debian security updates and appear in the SBOM.
  - The database never accepts connections from outside the backend network.
  - The password comes from a file secret owned by UID 999 with mode 0400.
- **Operations:**
  - A major-version upgrade (18→19) needs dump/restore or `pg_upgrade`. That is a documented, administrator-initiated operation, out of scope for routine updates.
  - Minor updates are image digest bumps.
- **Licence:** PostgreSQL Licence; psycopg LGPL-3.0-only (dynamically imported, replaceable); Debian package licences via the SBOM and copyright files.

## Validation plan

- CI builds driver B on both architectures and runs the WP-002 deployment suite against it.
- Scanner and SBOM jobs show `libpq5` and `libssl3t64` as packages.
- Restore tests run at WP-009.

## PO review disposition

Apply [COORD-20261214-PO-008](../../project/AGENT_COORDINATION.md#coord-20261214-po-008--wp-002-design-review-and-correction-assignment). Separate bootstrap, migration and runtime roles and secrets. Verify a selected system-libpq build, linked-library inventory and scanner results before production packaging approval. Binary-wheel probe results do not approve a production fallback.

## Rollback / reversal

- If driver B is blocked or lags, switch releases to driver A and record the bundled-library inventory per release.
- The database choice is reversible only before product data exists.
