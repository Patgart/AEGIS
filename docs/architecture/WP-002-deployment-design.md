<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-002 deployment and controlled-migration design (r3)

| Field | Value |
|---|---|
| Status | r3 approved at design level by COORD-20261214-PO-011 (ADR-033 r3, WP-002 recovery portion of DEC-028). Implemented for PO review; see section 13. Gunicorn is approved (DEC-053). |
| Work package | WP-002 / v0.1 (ADM-012, ADM-016; NFR-001/005/009/010/013, SEC-005/007/009/010) |
| Base | WP-001 accepted at `75b44e1dd490` (PO-007). r1 reviewed at `0ac011c1d401` (PO-008); r2 reviewed at `0280a786eadf` (PO-010) |
| Findings addressed | r3: F-014 bound recovery evidence (section 5). r2: F-010 database principals (section 4), F-011 partial and non-atomic releases (section 5), F-012 existing-proxy trust and egress (section 3), F-013 driver, image and scan evidence (section 6) |
| Decisions requested | ADR-005 (D-04 driver, D-05 database and principals); ADR-033 (D-07 proxy modes, WP-002 portion of DEC-028); the scan gate policy in section 6.3 |
| Evidence | [wp-002-evidence/](wp-002-evidence/README.md): runner, inputs and raw logs of the recorded runs on GitHub-hosted amd64 and arm64 runners |

Changes in r3: section 5 only. The known-state record becomes an installer-owned update record bound to the installation, database, update, artifacts, migration integrity and backup. The gate validates that binding before any decision, and a restore must pass a gate on the restored database before cutover. Sections 2, 3, 4 and 6 are unchanged from r2.

Changes from r1 (r2): the existing-proxy overlay with a loopback app port is withdrawn and replaced by a relay mode (section 3.1). The database now has three principals (section 4). Failed updates are classified by a release gate against a recorded known state (section 5). The driver is pure `psycopg` with Debian `libpq5`; the image has an explicit file list; SBOM and scan ran (section 6).

## 1. Recommendation in one paragraph

Ship the first deployable slice as Compose services on one host: `db` (PostgreSQL 18), a one-shot `migrate` job, `app` (Django under gunicorn) and `proxy` (Caddy 2) with a `proxy-init` one-shot that only fixes Caddy volume ownership. Caddy is always the only path to the app, in both proxy modes:

- **Integrated mode:** Caddy terminates public TLS (operator certificate, Caddy internal CA, or ACME with an explicitly named directory).
- **Relay mode:** the operator's existing reverse proxy terminates public TLS and connects to Caddy with a client certificate issued by an installer-generated CA. Caddy rejects every other client in the TLS handshake.

The app, the migration job and the database sit only on internal Docker networks in every mode, so they have no route off the host. Three database principals separate bootstrap, schema changes and runtime work. Updates run the new release's migration job first. If it fails, a release gate first checks that the installer's update record belongs to this installation, database, update, artifacts and backup, then compares the database with it and decides whether the old release may keep running, whether a corrected release may resume, or whether the verified pre-update dump must be restored into a new database.

## 2. Candidate versions, digests and obligations

All digests were observed on 2026-12-14 and are multi-architecture indexes containing amd64 and arm64. The release pipeline must re-pin them.

| Component | Candidate | Licence | Upstream support / patch owner |
|---|---|---|---|
| PostgreSQL | 18.7, `docker.io/library/postgres:18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` (re-pinned 2026-12-16) | PostgreSQL Licence | PGDG; major 18 EOL 2030-11. Docker Official Image |
| App base | Python 3.14.11 on Debian 13.8, `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` | PSF-2.0; Debian packages under their own licences | CPython security releases; Debian security |
| libpq | Debian `libpq5` **17.12-0+deb13u1** (source `postgresql-17`), from the base image's Debian archive; `.deb` SHA-256 amd64 `b93ae6e0…53ec98`, arm64 `bd9032e8…c1c3bb` (from the APT-verified `Packages` index) | PostgreSQL Licence (`/usr/share/doc/libpq5/copyright`) | Debian security team, `trixie-security` |
| Driver | `psycopg` **3.3.10, pure Python** (`pq.__impl__ = python`), loads `libpq.so.5` | LGPL-3.0-only | psycopg project |
| Proxy | Caddy v2.11.9, `docker.io/library/caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | Apache-2.0 | Caddy project; Docker Official Image |
| Volume init | BusyBox 1.37, `docker.io/library/busybox:1.37@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028` (re-pinned 2026-12-16) | GPL-2.0 | Only `chown`, as an unmodified separate image |
| Django, gunicorn | 6.1.4, 27.0.1 (gunicorn approved, DEC-053) | BSD-3-Clause, MIT | Django project, gunicorn project |
| asgiref, sqlparse | 3.13.0, 0.6.1 | BSD-3-Clause | Django project |

Test fixtures only, never part of a deployment: `nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de` as the operator proxy, a second Caddy container running `acme_server` as a local ACME CA, Syft `anchore/syft@sha256:e97e20b6…` and Grype `anchore/grype@sha256:66158370…`.

**libpq 17 against server 18.** Debian trixie ships libpq from PostgreSQL 17. libpq is compatible with newer servers over protocol 3.0, and the probe ran every check against the 18.7 server through it. Features that need libpq 18 (for example protocol 3.2 or OAuth client flow) are not used by AEGIS. Using libpq 18 would mean the PGDG APT repository, which is an additional package source and therefore a separate decision.

**Source and notice obligations** are unchanged from r1, with one addition: the `libpq5` dependency closure adds ten Debian packages (section 6.1). Their copyright files stay in the image under `/usr/share/doc/*/copyright`, and the SBOM lists them with licences. The recommendation stays to reference the official PostgreSQL, Caddy and BusyBox images by digest rather than mirror them.

## 3. Topology, proxy modes and egress (F-012)

```
 integrated: client ──TLS──▶ proxy (Caddy) ──edge (internal)──▶ app ──backend (internal)──▶ db
 relay:      client ──TLS──▶ operator proxy ──mTLS──▶ proxy (Caddy) ──edge──▶ app ──backend──▶ db
                                                                  migrate (one-shot) ──backend──┘
```

| Service | User | Root FS | Capabilities | Networks | Published |
|---|---|---|---|---|---|
| db | 999:999 | read-only, tmpfs `/var/run/postgresql`, `/tmp` | none | backend | none |
| migrate | 10001:10001 | read-only | none | backend | none |
| app | 10001:10001 | read-only, tmpfs `/tmp` | none | backend, edge | none |
| proxy-init | 0:0, exits | read-only | `CHOWN` only | none | none |
| proxy | 10002:10002 | read-only, volumes `/data`, `/config` | none | edge, ingress | `127.0.0.1:<port>:443` in the probe |

`backend` and `edge` are `internal: true`. Only the proxy joins `ingress`. The proxy listens on 443 inside its own network namespace through the namespaced sysctl `net.ipv4.ip_unprivileged_port_start=443`, which needs no capability and changes nothing on the host. Port 443 is needed for ACME TLS-ALPN validation. The probe publishes on loopback; a production install publishes `443` on the host interface the operator chooses.

### 3.1 Proxy modes

| | Integrated (`AEGIS_PROXY_MODE=integrated`) | Relay (`AEGIS_PROXY_MODE=relay`) |
|---|---|---|
| Public TLS | Caddy | Operator proxy (any product that can present a client certificate) |
| Who may connect to Caddy | Any client | Only holders of a certificate from the installer's operator-proxy CA (`client_auth require_and_verify`, `trust_pool file`) |
| App exposure | Only on internal `edge` | Same. No app port is published in any mode |
| App, migrate and db egress | None | None |

**Identity and trust rule (F-012).**

1. The app accepts requests only on `edge`, where the only other member is the AEGIS Caddy proxy. Network membership is the hop identity.
2. Caddy has no `trusted_proxies`. It therefore ignores client-supplied `X-Forwarded-For`, `-Proto` and `-Host` and sets its own. It also removes `Forwarded`, `X-Real-IP` and `X-Forwarded-Port`.
3. Django trusts `X-Forwarded-Proto` (`SECURE_PROXY_SSL_HEADER`) because rule 1 guarantees that only Caddy can set it. `USE_X_FORWARDED_HOST` stays off; Host is validated by `ALLOWED_HOSTS`.
4. In relay mode, Caddy admits only the operator proxy, identified by its client certificate. The installer generates the client CA and one client certificate and key for the operator to configure in their proxy.

**Limitation.** In relay mode the app sees the Docker gateway address as the client address, not the end user's address. Propagating it needs `trusted_proxies` in Caddy, which is safe only because every relay connection is already mTLS-authenticated. That is not implemented or tested here; it is needed before audit records rely on client addresses.

**Egress boundary (F-012).** The enforceable boundary for app, migration job and database is Docker's `internal` network: no default route, no external name resolution, no outbound TCP. The probe checks all three in integrated and relay mode. The proxy is the only container with an outbound route, because it needs one for ACME. Restricting proxy egress further needs host firewall rules (DOCKER-USER chain), which is a host and WP-007 matter. Outbound access for assessments will be designed at WP-007 (DEC-032) as a separate, controlled path.

**Probe results (both architectures):**

- Integrated mode with spoofed `X-Forwarded-For: 203.0.113.66`, `X-Forwarded-Proto: http`, `X-Forwarded-Host: evil.test`, `Forwarded`, `X-Real-IP` and `X-Forwarded-Port`: the app saw `X-Forwarded-Proto: https`, a Caddy-set `X-Forwarded-For` (the Docker gateway), its own Host, `secure_request: true`, and none of the other headers.
- Relay mode through a real nginx 1.29.8 operator proxy with the same spoofed headers: same result, and `/readyz` 200.
- Direct connection to the relay without a client certificate: TLS failure (curl exit 56). With a certificate from a rogue CA: TLS failure (curl exit 56).
- The trusted client sending spoofed headers directly: still sanitised. The trusted client with Host `evil.test`: HTTP 421.
- App: no published port, no default route, external DNS lookup fails, TCP to `1.1.1.1:443` fails.

### 3.2 Certificates

Caddy imports exactly one TLS snippet selected by `AEGIS_TLS_MODE`. There is no implicit ACME default:

| Mode | Snippet | Issuers in the adapted config | Probe |
|---|---|---|---|
| `files` | `tls /certs/cert.pem /certs/key.pem` | none (loaded certificate) | HTTPS 200 with the synthetic CA; curl exit 60 without it |
| `internal` | `tls internal` | `internal` | HTTPS 200 with the extracted Caddy root |
| `acme` | `issuer acme { dir …; email …; disable_http_challenge }` | one: the given directory | Configuration only (public ACME is excluded) |
| `acme-private` | as `acme`, plus `trusted_roots` | one: the given directory | **Issued** by the local ACME CA fixture, TLS-ALPN-01, both architectures |

The ACME fixture is a second Caddy container with `acme_server`, reachable as `acme.test` on the `ingress` network; the proxy is reachable there as `aegis.test` for validation. The issued certificate had issuer `CN = AEGIS probe ACME fixture CA - ECC Intermediate`, SAN `aegis.test` and a 12-hour lifetime, and verified against the fixture root. This shows the explicit-issuer configuration and the TLS-ALPN path work. It does not show public-CA issuance, rate limits or DNS-01, which stay out of scope.

## 4. Database principals (F-010)

| Principal | Credential and holder | Attributes | Privileges |
|---|---|---|---|
| `aegis_bootstrap` | Password file read only by `db` (UID 999). Used by the image's first-run initialisation and by administrator backup and restore through the container-local socket | Superuser (image default) | All. **Network login rejected** by `pg_hba` |
| `aegis_migrator` | Password file only in `migrate` (UID 10001) | `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS`, no memberships, `search_path = aegis` | `CONNECT` on the database; owner of schema `aegis` and every object in it |
| `aegis_app` | Password file only in `app` (UID 10001) | same attributes as the migrator | `CONNECT`; `USAGE` on schema `aegis`; `SELECT, INSERT, UPDATE, DELETE` on tables and `USAGE, SELECT` on sequences through `ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator`. `INSERT, UPDATE, DELETE, TRUNCATE` on `django_migrations` revoked after each migration run |

- **Initialisation.** `db-init/10-aegis-roles.sh` (read-only mount at `/docker-entrypoint-initdb.d`) runs once. The database container receives only SCRAM-SHA-256 verifiers for the two service roles, never their passwords. The script validates the verifier format before use.
- **Database and schema ACLs.** `REVOKE ALL ON DATABASE aegis FROM PUBLIC` (removes `CONNECT` and `TEMPORARY` for other roles) and `REVOKE ALL ON SCHEMA public FROM PUBLIC`.
- **Client authentication.** `pg_hba.conf` is replaced by three lines: `local all all trust` (the socket directory is a private tmpfs inside the db container), `host all aegis_migrator,aegis_app samenet scram-sha-256`, and `host all all all reject`.
- **Restore keeps the model.** `pg_dump -Fc` carries schema ownership, table ACLs and default privileges. The restore procedure creates the new database with the same database-level ACL before `pg_restore` (section 5.5).

**Probe results (both architectures).** The runtime role passed a 24-item privilege matrix:

- Allowed: `SELECT`, `INSERT`, `UPDATE`, `DELETE` on business tables, reading `django_migrations`, `SET ROLE` to itself.
- Denied with SQLSTATE 42501: writing `django_migrations`, `TRUNCATE`, `CREATE TABLE` in `aegis` and `public`, `ALTER TABLE`, `CREATE INDEX`, `DROP TABLE`, `CREATE SCHEMA`, temporary tables, `CREATE ROLE`, `SET ROLE` to the migrator, the bootstrap superuser or `pg_read_server_files`, `pg_read_file`, `COPY … TO PROGRAM`, `CREATE EXTENSION dblink`, `ALTER SYSTEM` and `CREATE DATABASE`.
- Role attributes all false, zero memberships.

The migrator passed its own matrix: schema changes in `aegis` allowed; everything outside its schema and every elevation path denied as above. The runtime role running `manage.py migrate` for release 2 failed with `permission denied for schema aegis`, and no migration was recorded. A TCP login as `aegis_bootstrap` with the correct password was refused by `pg_hba`. Each container's `/run/secrets` held only its own credential.

## 5. Controlled migrations and failed updates (F-011)

### 5.1 Ownership, serialisation and readiness (unchanged from r1, re-run)

Only the `migrate` job applies migrations, under a PostgreSQL session advisory lock (two concurrent jobs serialised, no duplicate rows). `/readyz` returns 503 while any migration of the running release is pending.

### 5.2 Maintenance invariant and consistent recovery point (F-014)

v0.1 has **no zero-downtime update**. Every update runs in a maintenance window:

1. The installer stops every application writer (the `app` service; at WP-008 also workers and the scheduler) and confirms that the runtime role has zero database sessions.
2. Only then does it write the update marker, read the state and take the backup. Nothing writes to the database between those steps, so the recorded state and the dump describe the same recovery point.
3. Writers stay stopped until either the migration job succeeds, or the release gate returns an allow decision, or the recovery gate allows cutover to a restored database.

The installer must refuse to capture a record while any runtime session exists. The probe captures the session count into the record instead, and the gate refuses any record whose `consistency` block does not show writers stopped and zero sessions.

### 5.3 Installer-owned update record

**Release manifest (unchanged from r2).** Every release ships the full list of migrations it knows, the subset of its new migrations that are **expand-safe** (the previous release keeps working when they are applied), and the subset that is **non-atomic** (`atomic = False`, `CREATE INDEX CONCURRENTLY`, or any operation that commits on its own). The gate stops if the image's migration files differ from its manifest.

**Installer-owned objects in the database.** Schema `aegis_ops` is owned by `aegis_bootstrap`, with `PUBLIC` revoked. The runtime role may only read it; the migrator has no access. It holds:

- `installation`: one row with a random `installation_id`, created at install time;
- `update_marker`: one row per update attempt (`update_id`, time), inserted by the installer when capture starts;
- `recovery`: attestations `(update_id, dump_sha256)` that the installer inserts into a database it has just restored from a verified backup.

**Migration integrity.** The locked migration job keeps `aegis_migration_integrity(app, name, sha256)`. After applying each migration it stores the SHA-256 of that migration file from the image. Before applying anything, it refuses to continue if any applied migration has no integrity row. The runtime role cannot write this table or `django_migrations`.

**The update record** (`aegis-update-record/1`) is written by the installer, mode 0600, never overwritten. The installer keeps its SHA-256 separately and passes it to the gate. It contains:

| Field | Binds the record to |
|---|---|
| `update_id`, `installation_id` | this update attempt on this installation (the marker just inserted) |
| `database.name`, `database.oid`, `database.schema` | the database being updated. The OID changes when a database is recreated with the same name |
| `previous` / `target`: release, migration file SHA-256s, expand-safe and non-atomic lists, image ID | the two artifacts involved |
| `state`: applied migrations with their integrity hashes, table shape fingerprints, data fingerprints (row count and an MD5 over the sorted rows of each table) | the recovery point |
| `consistency`: writers stopped, runtime sessions | the maintenance invariant |
| `backup`: file, size, SHA-256, SHA-256 of the `pg_restore -l` catalogue | the verified backup of that same recovery point |

### 5.4 Release gate

The gate runs with the runtime role, reads the record on standard input and takes the installer's digest as an argument. It works in two steps.

**Step 1: evidence binding.** Any of the following is `STOP_UNVERIFIED` (exit 4: start no release, investigate):

- no record, a record that does not match the installer's digest, or an unreadable, incomplete or unknown-format record;
- a record not captured with writers stopped and zero runtime sessions, or without a backup digest;
- a different `installation_id`;
- a stale or foreign record: the newest update marker in the database is not the record's `update_id`;
- a different schema;
- the image is not the release the record names (target in update mode, previous in recovery mode), its migration files differ from its own manifest, or their SHA-256s differ from the recorded artifact;
- update mode: the database name or OID differs from the record;
- recovery mode: the database has the record's OID (it must be a new database), or carries no attestation for this `update_id` and backup digest;
- migration integrity: an applied migration in the record whose hash is not the previous artifact's hash, or a live applied migration without an integrity row or with a hash that is neither the recorded previous hash (for migrations in the record) nor the target hash (for migrations applied since).

**Step 2: classification**, only after step 1 passed.

| Mode | Condition | Decision | Next step |
|---|---|---|---|
| update | Nothing applied since the record; shapes and data of recorded tables unchanged | `PREVIOUS_EXACT` (0) | The previous release may start. Retry later with a corrected release |
| update | Only expand-safe target migrations applied; shapes and data unchanged | `PREVIOUS_COMPATIBLE` (0) | The previous release may start. Resume with a corrected release whose already-applied migration files are byte-identical |
| update | A recorded migration missing, a recorded table changed shape or content, a non-expand-safe migration applied, or a non-atomic migration attempted | `RESTORE_REQUIRED` (3) | Keep all releases stopped. Restore into a new database and pass the recovery gate |
| recovery | Applied migrations, integrity hashes, table shapes and data equal the record | `RESTORED_VERIFIED` (0) | Cut over to the restored database and start the previous release |
| recovery | Anything differs | `STOP_UNVERIFIED` (4) | Do not cut over |

Equal migration names are not enough: the integrity hashes must match the recorded artifacts. Equal shapes and row counts are not enough: the data fingerprint covers row content. "Changed content" excludes only `django_migrations` and the integrity table, which the migration job writes by design.

### 5.5 Recovery procedures

- **Resume.** A corrected release keeps the already-applied migration files byte-identical and fixes the failed one. The locked migration job checks the integrity rows before applying anything, so a release that changed an applied file is refused.
- **Fresh restore, entirely before cutover.** The failed database is kept for analysis and not overwritten:
  1. check the record against the installer's digest, then the dump's size and SHA-256 against the record. A mismatch stops here and no database is created;
  2. refuse if the target database name already exists;
  3. `CREATE DATABASE <new>`, revoke `PUBLIC`, grant `CONNECT` to the two service roles, revoke `PUBLIC` on schema `public`;
  4. `pg_restore --exit-on-error` as `aegis_bootstrap`, keeping owners and ACLs; check the catalogue digest against the record;
  5. insert the recovery attestation `(update_id, dump_sha256)` as `aegis_bootstrap`;
  6. run the recovery gate with the **previous** release image against the new database;
  7. only on `RESTORED_VERIFIED`: switch `AEGIS_DB_NAME`, start the previous release, check `/readyz` and a real read path.

Image rollback is never presented as schema rollback. The full recovery procedure including files and key material is WP-009 (DEC-034).

### 5.6 Probe results (both architectures)

All decisions below come from the recorded runs listed in the [evidence README](wp-002-evidence/README.md); every case has an expected exit status that the runner checks.

| Scenario | Database after the failed job | Gate (update mode) | Recovery shown |
|---|---|---|---|
| Atomic failure (`fail`) | Nothing applied, no partial table | `PREVIOUS_EXACT`. After one row was changed: `RESTORE_REQUIRED` (`changed content: probecore_item`). After reverting it: `PREVIOUS_EXACT` | Previous release restarted after the allow decision |
| Partial release (`partial`: `0001` committed, `0002` failed) | `0001` applied with its integrity hash | `PREVIOUS_COMPATIBLE` | Fresh restore into `aegis_r1`: recovery gate `RESTORED_VERIFIED`, then cutover. Separately, resume on the retained database with `partialfix` (byte-identical `0001`, corrected `0002`) |
| Non-atomic release (`nonatomic`: rename, then fail) | Rename committed, not recorded | `RESTORE_REQUIRED` (shape changed, non-atomic attempted) | Fresh restore into `aegis_r2`: `RESTORED_VERIFIED`, then cutover |

Refusals (section 73 of the probe), each expected and observed as `STOP_UNVERIFIED` (exit 4) unless noted:

| Case | Reason reported |
|---|---|
| No record | no update record supplied |
| Record edited after capture | does not match the installer's digest |
| Record from another installation | installation mismatch |
| Record for `aegis_r1` presented against `aegis_r2` | wrong database (name and OID) |
| Previous update's record on the same database | stale or foreign record (only this reason) |
| Previous update's record on another database | stale record and wrong database |
| `partial` record with the `partialfix` image | release, artifact and integrity mismatch |
| Recovery gate on the updated database | same OID as the record, no attestation |
| Restored database without attestation | no recovery attestation |
| Attested restore with one modified row | data differs from the recovery point |
| Corrupted backup file | restore refused before `CREATE DATABASE`; target database not created (non-zero exit, database count 0) |

The non-atomic case still shows why migration records alone are not a compatibility check: the previous release's readiness check passed on a schema it could not use.

### 5.7 Limitations of the probe evidence

- **Simulated releases.** All releases run from one probe image selected by `PROBE_RELEASE`, so the recorded image IDs are equal. The artifact binding is shown through the migration file hashes and the release name. The real installer must also compare image digests.
- **Record storage.** The probe keeps the record and its digest in the same scratch directory. The installer must keep the digest where the database principals and containers cannot write. The record is not signed.
- **Data fingerprint cost.** It is a full scan of every table of the previous release. Acceptable for the v0.1 maintenance window; large evidence tables may need a different method at WP-005.
- **Expand-safe and non-atomic lists** are still declared by release engineering. The gate trusts them, so migration review must check them.
- **Migrator trust.** The migrator writes the integrity rows. A compromised migration job could forge them; the gate compares them with hashes of the image files.

## 6. Driver, image, SBOM and scan (F-013)

### 6.1 Selected driver variant

Pure `psycopg` 3.3.10 with Debian `libpq5` 17.12-0+deb13u1. One variant only; the binary wheel is kept in the probe for offline debugging in the DEV container and is not a production fallback.

- **Provenance.** The runtime stage runs `apt-get install --no-install-recommends libpq5=<exact version>`, which fails closed if that version is unavailable, then `apt-mark hold`. APT verifies the signed `InRelease` files with the Debian archive keyring in the pinned base image. The probe records `apt-cache policy` (candidate from `trixie/main` and `trixie-security/main`) and the `.deb` SHA-256 from the signed index.
- **Loaded library.** `ctypes.util.find_library('pq')` returns `libpq.so.5`; `psycopg.pq.version()` is 170012; `psycopg_binary` is absent.
- **Linked libraries.** `ldd` of `libpq.so.5`: libssl3, libcrypto3, libgssapi_krb5, libkrb5, libk5crypto, libkrb5support, libcom_err, libkeyutils, libldap, liblber, libsasl2, libz, libzstd, libresolv, libm, libc. All are Debian packages.
- **Packages added to the base image:** `libpq5`, `libgssapi-krb5-2`, `libkrb5-3`, `libk5crypto3`, `libkrb5support0`, `libcom-err2`, `libkeyutils1`, `libldap2`, `libsasl2-2`, `libsasl2-modules-db`.
- **Notices.** `/usr/share/doc/libpq5/copyright` is present (SHA-256 `afcc052a946b4117667527211b4ca303f07044f5585222f4c8f577e0764b2123`, `Files: * / License: PostgreSQL`) together with the copyright files of the added packages.
- **Cost.** The pure-Python `pq` implementation is slower per call than the C or binary implementation. `psycopg[c]` would need a compiler in the build stage; it is the upgrade path if profiling at WP-003 shows the driver matters.
- **Update path.** A Debian security update to `libpq5` or its closure means bumping the pinned version (and the base image digest) and rebuilding. Dependabot does not track it; the release checklist and the scan gate must.

### 6.2 Image contents

- Build stage: hash-locked wheels installed with `pip --no-index --require-hashes` into `/opt/venv`, then pip removed from the venv.
- Final stage: explicit `COPY` list of `manage.py` and the application packages only. The base image's own pip and its bundled `ensurepip` wheel are removed because the app runs from the venv.
- Probe check in the built image: no `*.whl`, no `requirements*` files, no `Dockerfile`, no `/build`, no `/app/wheels`, no pip anywhere. PASS on both architectures.
- Image size: 179 MB (amd64), 215 MB (arm64), against 305 MB for the r1 probe image.

### 6.3 SBOM and vulnerability scan

- **SBOM.** Syft (pinned) from `docker save`, CycloneDX: 2,800 components (amd64) and 2,799 (arm64). `libpq5`, `libssl3t64`, the Kerberos, LDAP and SASL libraries, `psycopg`, Django and gunicorn appear as packages with purls and licences. Nothing is bundled outside package management.
- **Scan.** Grype (pinned) against that SBOM, database v6.1.10 built 2026-12-14T06:33Z, on the GitHub runners: 214 matches on each architecture, **0 Critical, 64 High, 64 Medium, 13 Low, 73 Negligible**. 63 of the High matches are marked `wont-fix` by Debian and 1 is `not-fixed` (`perl-base`, from the base image). **No High or Critical finding has a fix available.** The packages added for libpq contribute 6 High matches (one Kerberos CVE across four packages, one SASL CVE across two), all `wont-fix`.
- **Proposed gate (PO decision).** Fail the build on any Critical or High finding with a fix available. Record `wont-fix` and `not-fixed` findings in the risk register with the package and the reason the package is present; review them at each base-image bump. Do not silence findings with ignore rules.
- The raw CycloneDX and Grype JSON are in the job logs of the recorded runs, not committed.

## 7. Verification matrix

| Criterion | Evidence in the recorded runs | Status |
|---|---|---|
| AC-NFR-001 clean install, no default password | Fresh install, generated per-principal secrets, `/readyz` 200 | PASS (amd64, arm64) |
| AC-ADM-016 proxy modes, custom certs, optional ACME | Integrated: files and internal CA; relay through real nginx with mTLS; ACME issuance from the local ACME CA fixture | PASS; public ACME not run (excluded) |
| AC-NFR-010 least privilege, private ports, no socket | `docker inspect` assertions for all services; internal networks; egress denial; three database principals with privilege matrices | PASS |
| AC-ADM-012 / AC-NFR-013 controlled migration and recovery | Concurrent migrations, upgrade, atomic, partial and non-atomic failures, bound gate decisions, resume, verified fresh restore gated before cutover; stale, foreign, wrong-database, tampered, wrong-artifact, unattested, modified and corrupted evidence refused | PASS (synthetic releases in one probe image; limitations in section 5.7) |
| AC-SEC-009 pinning, SBOM, scan | Digests, hashed wheels, exact `libpq5`, SBOM, Grype with a loaded database | PASS for evidence; gate policy pending PO |
| AC-NFR-009 AMD64/ARM64, IPv4/IPv6 | Full probe on `ubuntu-24.04` and `ubuntu-24.04-arm` | ARM64 PASS; **IPv6 NOT RUN** |

## 8. Alternatives considered

- **Loopback-published app port for an operator proxy (r1).** Withdrawn: it needs a non-internal network (app egress) and cannot authenticate the peer.
- **Attaching the operator proxy container to `edge`.** Couples the stacks and works only for a containerised proxy; relay mode covers host and container proxies.
- **Trusting `X-Forwarded-*` from a configured proxy IP range.** IP-based trust on a Docker bridge is fragile; certificate identity is checked in the handshake.
- **PGDG `libpq5` 18.** Matches the server major, but adds an APT source. Not needed for AEGIS features.
- **`psycopg[c]`.** Faster, needs a compiler in the build stage. Deferred until profiling justifies it.
- **Readiness that compares schema fingerprints at runtime.** Possible later; the gate already runs before any previous-release restart.
- r1 alternatives (six services up front, migrate on start-up, socket-driven updaters, proxy as root) remain rejected for the same reasons.

## 9. Evidence gaps (explicit)

- **IPv6:** no dual-stack network test.
- **Public ACME, DNS-01, rate limits:** excluded by PO-008.
- **Client address propagation in relay mode:** not implemented (section 3.1).
- **Proxy egress restriction:** host firewall, not tested.
- **Rootless Docker and Podman; resource sizing; PostgreSQL tuning:** not tested.
- **Backup scope:** database only; files and keys are WP-009.
- **Releases:** simulated inside one probe image (`PROBE_RELEASE`), not separate images.

## 10. When to reverse a choice

- Move to PGDG libpq 18 if a needed libpq feature or fix is not in Debian's libpq 17.
- Move to `psycopg[c]` if profiling shows driver overhead matters.
- Revisit relay mode if operators cannot configure client certificates in their proxy; the fallback would be attaching their proxy container to `edge`, with the coupling noted above.
- Revisit the internal-only networks when WP-007 adds the assessment egress path.

## 11. Proposed risks (for the PO to register)

| Risk | Note |
|---|---|
| Debian `wont-fix` / `not-fixed` High findings in the base image and libpq closure | 64 High, 0 fixable; tracked per gate policy |
| Pinned `libpq5` version superseded by a security update | Build fails closed; release checklist bumps the pin |
| Release manifest misdeclares a migration as expand-safe | Gate trusts the manifest; migration review must check it; shape and data fingerprints catch changes to existing tables |
| Update record or its digest lost or altered | Gate stops (`STOP_UNVERIFIED`); recovery then needs a manual, investigated restore. The installer must store the digest outside the reach of the containers |
| Full-table data fingerprint is slow on large tables | Lengthens the maintenance window; revisit at WP-005 |
| Update run without the maintenance window | The gate refuses records captured with runtime sessions or without writers stopped; the installer must also refuse to capture them |
| Operator loses the relay client key | Relay rejects their proxy; installer documents re-issuing |
| Naive `compose up` update | Still causes 502 on a failed migration; installer encodes migrate-first |

## 12. Main-target integration proposal for the accepted WP-001 tree

Unchanged from r1 and still pending an authorised branch and merge authorisation:

- `origin/main` (`666fb81a58cf`) is an ancestor of the accepted branch; a fast-forward would carry the deliberate red commit `7cef646` and its revert.
- Proposed candidate: one squash commit on `origin/main` whose tree equals PO commit `9c26584` (tree `5cdd08415821b4065f7345f22a3b7bf97463c56f87c11002fef6b1175eff6d59`; 99 files, +14,829/−119; no `test_ci_failure_path.py`). Built locally only.
- Once authorised: push to a branch the PO names, open a PR into `main`, confirm `git diff 9c26584 <candidate>` is empty, require green CI, merge keeping the single commit. PR #2 and PR #3 then close as superseded records.

## 13. Implementation (COORD-20261214-PO-011)

PO-011 approved this design (r3) at design level and made WP-002 Ready. The implementation
lives in product paths; the discovery probe under `wp-002-evidence/` stays as the historical
design record and is no longer run in CI.

| Design element | Implementation |
|---|---|
| Image, pure psycopg with Debian `libpq5` (section 6) | `deploy/image/`, `deploy/release/build-image.sh` |
| Topology, proxy modes, certificate sources (section 3) | `deploy/bundle/compose.yaml`, `compose.ipv6.yaml`, `caddy/` |
| Database principals (section 4) | `deploy/bundle/db-init/10-aegis-roles.sh`, `backend/src/aegis/settings.py`, `role_check` |
| Migration lock, integrity hashes, readiness (5.1, 5.2) | `backend/src/aegis/ops/` (`migrate_locked`, `readiness`, `serve_check`) |
| Update record, gate, recovery gate (5.3–5.5) | `backend/src/aegis/ops/gate.py`, `state.py`, `release_gate`, `schema_state`; installer `deploy/bundle/aegisctl` |
| Signed releases (ADR-033 decision 9) | `deploy/release/build-release.sh`, `aegisctl release-add` |
| Regression evidence | `deploy/tests/run-deployment-tests.sh` in `.github/workflows/deploy.yml` (amd64, arm64) |
| Scan gate (6.3) | `deploy/security/check-scan.py`, `vulnerability-dispositions.json` |

Main-target candidate and the discovery workflow: `.github/workflows/wp002-deployment-probe.yml`
is deleted in the implementation revision and replaced by the product workflow `deploy.yml`, so
any main-target candidate built from this branch does not contain the discovery workflow.

Implementation-level departures from the probe, for PO review: the update record's digest is
kept by the installer (`evidence/<id>/record.sha256`) and in the open update marker, and the
gate checks the record against both before any decision; the marker table allows only one open update
(unique partial index); `aegisctl` resolves image identity from the signed archive's own
digests, so both the classic and the containerd image store are supported; recovery creates a
new database and leaves the failed one in place.

Operator documentation: `docs/installation/deployment.md`,
`docs/administration/updates-and-recovery.md`, `docs/security/deployment-controls.md`;
inventory `deploy/INVENTORY.md`.

### 13.1 Corrections for PO-012 (DEV-011)

- **F-015.** Finalization is a journaled, idempotent sequence (marker → selection → service
  start → journal close) recorded in the journal before it acts; `resolve` reconciles every
  journal step and `recover` refuses once the selection has moved away from the update's
  previous release/database. Each recovery attempt uses a new database name. Interruption
  tests: suite sections 50, 55 and 65.
- **F-016.** `release-add` verifies root-only staged copies and loads/extracts only those
  bytes; manifests carry the signed image ids. `update`, `resolve`, `recover` and the gate
  (`--selected`) bind both roles to the artifacts recorded for the update. Tests: sections 15,
  25, 40 and 65 (staged tamper, registered-file tamper, same-name twin releases).
- **F-017.** Section 90 produces an SBOM and scan per image digest and architecture for the
  app, PostgreSQL, Caddy and BusyBox images; dispositions are scoped to package version,
  artifact and platform. Fixable findings in the current upstream PostgreSQL and Caddy images
  fail the gate and are escalated in DEV-011 rather than excepted.

### 13.2 Corrections for PO-013 (DEV-012)

- **F-015.** `aegisctl quiesce` runs before every classification, restore, selection and start.
  It stops leftover writers, lists the running containers again rather than trusting stop exit
  codes, and terminates leftover writer sessions. If a writer that keeps reconnecting, or a check
  that cannot be made, leaves quiescence uncertain, it stops with the journal unchanged.
  Finalization starts the database with the bundle of the release it selects; `resolve` no longer
  starts the database with the previous release first. Tests: suite sections 40 (foreign writer)
  and 68 (two database image pins).
- **F-017.** App-image dispositions are scoped to a layer: the pinned base, checked against the
  base image's SBOM, or the pinned libpq5 layer.
- **F-018.** No patched official image exists. A disposable study (removed in DEV-013; evidence at
  70f0b2f, run 49407100088) built minimal derived images, which resolve all fixable findings in
  the comparison. Adopting them needs a separate decision; the bundle is unchanged.

### 13.3 Image remediation candidate for PO-014 (DEV-013)

DEC-054 approved option B for candidate engineering only. The candidates, their evidence and the
adoption questions are in
[WP-002-image-remediation-proposal.md](WP-002-image-remediation-proposal.md). In summary:

- `deploy/candidates/image-remediation/` holds the PostgreSQL and Caddy candidates and their pinned
  inputs. `build-candidates.sh` builds them and writes the provenance.
- `AEGIS_TEST_IMAGE_CANDIDATE=1` runs the whole suite with the candidates (workflow
  `image-candidate.yml`, amd64 and arm64):
  - the product release is installed on the official images;
  - fixture releases pin the candidates;
  - `fdbpin` pins the official PostgreSQL image again (rollback).
- New checks in every mode:
  - storage checks: checksums, collation versions, amcheck;
  - running-image checks for db and proxy;
  - a per-section `summary.txt`.
- The product bundle and the `deploy` workflow are unchanged. `deploy` stays red on the two
  official-image gates until an adoption decision or an upstream fix.
### 13.4 Corrections for PO-001 and DEC-055/DEC-056 (DEV-014)

Details and evidence are in
[WP-002-image-remediation-proposal.md](WP-002-image-remediation-proposal.md) (sections 1.1, 3, 4,
5 and 6). In summary:

- **Release format `aegis-release/2` (DEC-055).** `build-release.sh --service` packs the db,
  proxy and proxy-init images as signed archives. The bundle's three services take
  `${AEGIS_DB_IMAGE}`, `${AEGIS_PROXY_IMAGE}` and `${AEGIS_PROXY_INIT_IMAGE}`, which `aegisctl`
  sets to verified local IDs. `aegisctl` verifies every archive before loading any. Format 1 is
  unchanged for the product, except that a format-1 bundle must now pin all three service
  images by digest.
- **Fixtures.** In candidate mode the fixture releases are format 2 and carry the candidates.
  `fdbpin` is format 2 in both modes. A format-1 bundle cannot use a local image ID, and this
  also tests updates between the formats in both directions.
- **New suite sections.** 66: official-origin restore under the replacement image (F-019). 95:
  offline host with no images and no registry, plus nine pre-load refusals (DEC-055).
- **New checks.** 10: Caddy default behaviour and embedded zone data, and the source
  inventory. 30: libxml2 reachability guard. 80: no `acme_server` in any shipped mode. 90: the
  exact signed candidate archive is scanned.
- **Fix.** `expect_in_log` no longer matches its own command line.
- **Caddy candidate (F-020).** Built from upstream's verbatim entry point with upstream's build
  settings, latest x/net and compress. Its build information is compared with the official
  binary. Its corresponding source is rebuilt offline and byte-compared.
- **Provenance.** `provenance.json` holds digest-joined identities and fails closed.
- **DEC-056.** BusyBox re-pinned to the newest 1.37 build. PostgreSQL 19 is recorded as the
  latest stable release; keeping 18 for now awaits a PO decision.

### 13.5 Official runtime images through Compose (DEC-057, COORD-20261216-PO-001, DEV-015)

DEC-057 supersedes the bundled-image design of DEC-055 and the derived-image candidates of
DEC-054. Sections 13.3 and 13.4 describe superseded work; the code was removed (history keeps it).

- **Release format.** Only `aegis-release/1`: the signed manifest, its signature, the AEGIS app
  image archive and the bundle. `aegisctl` refuses another format and any manifest with service
  entries. `build-release.sh --service` is removed.
- **Runtime pins.** `compose.yaml` pins `docker.io/library/postgres`, `caddy` and `busybox` as
  `<repository>:<tag>@sha256:<index digest>`, each with `pull_policy: never`. `aegisctl` checks
  every image line of every compose file in the bundle: only the app variable and these three
  pins are allowed, each pin must be in its role's official repository with a digest.
- **Pull and fail-closed behaviour (F-021, COORD-20261216-PO-002).** `release-add`, `install`,
  `start`, `update`, `resolve` and `recover` first make sure each pinned image is present for the
  host platform. Missing pins are retrieved by Compose itself from the verified bundle:
  `docker compose -p <project> -f <bundle>/compose.yaml pull --quiet --policy missing <services>`
  for exactly the runtime services whose image is absent. `--policy missing` overrides
  `pull_policy: never` for that pull only, so `up` and `run` during activation never pull. The
  app image stays the verified local image and is never pulled. aegisctl has no standalone
  `docker pull`. This preflight runs before the caller stops, starts, journals or registers
  anything: `update` checks the previous and target releases before its journal exists and
  `recover` before any restore. `resolve` (F-022, COORD-20261216-PO-003) checks the releases its
  journal phase needs before quiescence or any database service change: the previous release for
  `stopping-writers`, `capturing`, `restoring` and `recovery-gate`; both releases, bound to the
  update record, for `captured`, `migrating` and `gate`; finalization checks the release it
  selects before it quiesces. If the pull fails (registry unreachable, wrong or unknown digest)
  or the image is for another platform, the command is refused with exit 5 and the selected
  release, containers and database are unchanged. Docker
  verifies pulled content against the digest. Present images are reused, so a restart needs no
  registry. Pre-staging images on hosts without registry access stays with ADM-017/WP-068,
  outside the AEGIS package.
- **Online prerequisites.** The host must reach `registry-1.docker.io`, `auth.docker.io` and
  Docker Hub's blob storage when a release is added or an image is missing. Docker Hub's
  anonymous pull limits apply; an operator can log in to Docker Hub or use a registry mirror
  configured in Docker itself. A mirror is transparent to the digest check.
- **Tests.** Every docker call of the commands under test is recorded through a PATH shim
  (`traced`), so the logs show that pins were pulled by `docker compose ... pull --policy missing`
  and by nothing else. Section 15: the product release contains exactly the four files, one image
  and configuration; nine validly re-signed copies are refused with no pull attempted (unpinned,
  short name, other registry, other repository, local image ID, extra image, missing
  `pull_policy`, format 2, service entries); an official reference with a digest the registry
  does not have and a wrong digest (Caddy's under the PostgreSQL repository) are refused after
  the Compose pull fails. Section 65: with a pinned image removed and Docker Hub unreachable,
  `recover` is refused before any restore with the journal and selection unchanged. Section 69: an update interrupted at `migrating`
  (before the migration job) with Docker Hub unreachable: `resolve` is refused when only the
  target's PostgreSQL pin is missing and again when the BusyBox pin both releases need is missing;
  each time the journal, selection, database and container list are unchanged and the traced calls
  are inspections and the Compose pull only; once reachable, `resolve` pulls both through Compose
  and finalizes. Section 95:
  on a host with no images, `release-add` has Compose pull the three pins, `install` and the
  cache-only restart pull nothing; with Docker Hub unreachable, `update` to a release whose
  PostgreSQL pin is absent is refused with the same containers, installation and databases and
  no journal, and `start` with a removed pin is refused with no container created; once
  reachable again, `start` has Compose pull it and the data is kept. Each tested pin's index
  digest and this platform's manifest digest are recorded. Section 90 checks the shipping app
  image for the SQLite shell (CVE-2026-119586 applicability).
  Section 68 updates between two official PostgreSQL 18 digests (`fdbpin`) and back.
- **Image selection.** `deploy/security/survey-official-images.sh` (workflow `official-images`)
  resolves the listed official tags to their current digests on both architectures and records
  SBOM, raw scan and gate result per image. Results are in `deploy/INVENTORY.md`.
- **PostgreSQL 19 comparison.** Workflow `postgres-major-comparison` runs suite sections 00-35
  with the database pin replaced by `postgres:19-trixie` in the runner's checkout only.
- **App image security update.** The Grype database of 2026-12-16 reports CVE-2026-150246 (shadow,
  fixable High) in the pinned Python base, which is still the current `python:3.14-slim-trixie`
  digest. Release builds install `login.defs` and `passwd` 1:4.17.5-0+deb13u1 from the base's
  signed Debian archive at exact versions and hold them (`deploy/image/debian-updates.txt`). The
  gate attributes them, like libpq5's closure, to the layer above the base.

