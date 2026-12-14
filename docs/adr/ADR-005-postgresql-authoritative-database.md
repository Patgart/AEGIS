<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-005 — PostgreSQL as the authoritative database: principals and driver packaging

| Field | Value |
|---|---|
| Status | **Proposed, revisions requested** (2026-12-14). PostgreSQL 18 is the selected design baseline. DEV revision r2 resubmitted for COORD-20261214-PO-008 (F-010, F-013). |
| Date / proposer | 2026-12-14, DEV (r1 at `0ac011c1d401`; r2 in DEV-008) |
| Approver | PO (pending). Driver packaging is DEC-027 D-04, the database is D-05. |
| Related | ADR-001, ADR-002, ADR-003, ADR-019, ADR-027, ADR-028, ADR-033, DEC-027, DEC-028, DEC-034, NFR-010, NFR-013, SEC-009, SEC-010, WP-002, WP-009 |
| Evidence | [WP-002 design r2](../architecture/WP-002-deployment-design.md) sections 2, 4 and 6; [probe runner and recorded runs](../architecture/wp-002-evidence/README.md) |

## Context

ADR-001 keeps job state and all authoritative records in PostgreSQL. WP-002 must choose the version, the container mode, the database principals and the driver packaging for the first deployable slice. PO-008 found that r1 gave the app and the migration job one superuser credential (F-010) and that the selected driver variant had no build proof (F-013).

## Options

| Option | Notes | Evidence |
|---|---|---|
| **PostgreSQL 18 (official image, Debian trixie) — proposed** | Current major, EOL 2030-11 | 18.7 hardened (UID 999, read-only root, no capabilities, no published port, SCRAM, data checksums) on amd64 and arm64 |
| PostgreSQL 17 | Shorter support | Not probed |
| One shared login for app and migrations (r1) | Superuser credential in the app | Rejected (F-010) |
| **Three principals: bootstrap, migrator, runtime — proposed** | Bootstrap superuser local-only; migrator owns the schema; runtime has DML only | Privilege matrices PASS on both architectures |
| Driver: `psycopg[binary]` | Bundles libpq, OpenSSL, krb5 and others outside package management | Not selected; kept only for offline DEV debugging |
| **Driver: pure `psycopg` + Debian `libpq5` 17.12-0+deb13u1 — proposed** | Libraries are Debian packages, in the SBOM, patched by Debian security | Built and run on amd64 and arm64; SBOM and Grype PASS as evidence |
| Driver: `psycopg[c]` + Debian `libpq5` | Faster; compiler in the build stage | Not probed; upgrade path |
| PGDG `libpq5` 18 | Same major as the server; additional APT source | Not probed; separate decision if ever needed |

## Decision (proposed)

- PostgreSQL 18, official image pinned by digest, hardened as above, on the internal `backend` network only, SCRAM and data checksums at initialisation.
- **Principals:**
  - `aegis_bootstrap`: the image's superuser. Password readable only by the db container; login only through the container-local socket for initialisation and administrator backup/restore; network login rejected by `pg_hba`.
  - `aegis_migrator`: no superuser, role, database, replication or RLS-bypass attributes, no memberships; owns schema `aegis`; the only principal that changes the schema. Credential only in the `migrate` job.
  - `aegis_app`: same attributes; `USAGE` on `aegis` and DML on tables and sequences through default privileges of the migrator; no write access to `django_migrations`. Credential only in the `app` container.
  - `CONNECT` and `TEMPORARY` revoked from `PUBLIC` on the database; all privileges revoked from `PUBLIC` on schema `public`.
  - The db container receives SCRAM verifiers, never the service-role passwords.
- **Driver:** pure `psycopg` loading Debian `libpq5` at an exact pinned version, installed with APT signature verification and held. No bundled-library fallback in released images.
- Product data never uses another database engine. The broker (WP-008) is not authoritative.

## Consequences

- **Security:**
  - A compromised app process can read and change business rows but cannot change the schema, rewrite migration history, read server files, run programs, create roles or databases, or assume another role.
  - libpq, OpenSSL, Kerberos, LDAP and SASL follow Debian security updates and appear in the SBOM.
  - The libpq closure adds ten Debian packages and six High scanner matches, all `wont-fix` upstream at the time of the scan.
- **Operations:**
  - Restores must re-create the database-level ACL before `pg_restore`; schema ownership, table ACLs and default privileges travel in the dump.
  - A libpq security update means bumping the pinned version and rebuilding; the build fails closed while the pin is stale.
  - libpq 17 talks to server 18 over protocol 3.0; libpq-18-only features are not used.
  - A major-version upgrade (18→19) stays an administrator-initiated dump/restore or `pg_upgrade`.
- **Licence:** PostgreSQL Licence; psycopg LGPL-3.0-only (dynamically imported, replaceable); Debian package licences via the SBOM and `/usr/share/doc/*/copyright`.

## Validation plan

- Implementation CI runs both privilege matrices, the `pg_hba` rejection and the per-container secret checks on amd64 and arm64.
- The image job asserts `pq.__impl__`, the `libpq5` version, the absence of `psycopg_binary`, and the SBOM entries; the scan gate applies the policy in the design, section 6.3.
- Restore tests with the principal model run at WP-009.

## PO review disposition

Apply [COORD-20261214-PO-008](../../project/AGENT_COORDINATION.md#coord-20261214-po-008--wp-002-design-review-and-correction-assignment). Separate bootstrap, migration and runtime roles and secrets. Verify a selected system-libpq build, linked-library inventory and scanner results before production packaging approval. Binary-wheel probe results do not approve a production fallback.

## Rollback / reversal

- If Debian `libpq5` cannot be kept current, move to PGDG `libpq5` (new APT source, separate decision) rather than to the binary wheel.
- The principal split can be relaxed only by a new ADR.
- The database choice is reversible only before product data exists.
