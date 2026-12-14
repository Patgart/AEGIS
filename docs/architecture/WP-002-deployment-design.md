<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-002 deployment and controlled-migration design (r2)

| Field | Value |
|---|---|
| Status | **Proposed**, resubmitted for PO review under COORD-20261214-PO-008. Nothing here is approved or implemented. Gunicorn is approved (DEC-053). |
| Work package | WP-002 / v0.1 (ADM-012, ADM-016; NFR-001/005/009/010/013, SEC-005/007/009/010) |
| Base | WP-001 accepted at `75b44e1dd490` (PO-007). r1 reviewed at `0ac011c1d401` (PO-008) |
| Findings addressed | F-010 database principals (section 4), F-011 partial and non-atomic releases (section 5), F-012 existing-proxy trust and egress (section 3), F-013 driver, image and scan evidence (section 6) |
| Decisions requested | ADR-005 (D-04 driver, D-05 database and principals); ADR-033 (D-07 proxy modes, WP-002 portion of DEC-028); the scan gate policy in section 6.3 |
| Evidence | [wp-002-evidence/](wp-002-evidence/README.md): runner, inputs and raw logs of the recorded runs on GitHub-hosted amd64 and arm64 runners |

Changes from r1: the existing-proxy overlay with a loopback app port is withdrawn and replaced by a relay mode (section 3.1). The database now has three principals (section 4). Failed updates are classified by a release gate against a recorded known state (section 5). The driver is pure `psycopg` with Debian `libpq5`; the image has an explicit file list; SBOM and scan ran (section 6).

## 1. Recommendation in one paragraph

Ship the first deployable slice as Compose services on one host: `db` (PostgreSQL 18), a one-shot `migrate` job, `app` (Django under gunicorn) and `proxy` (Caddy 2) with a `proxy-init` one-shot that only fixes Caddy volume ownership. Caddy is always the only path to the app, in both proxy modes:

- **Integrated mode:** Caddy terminates public TLS (operator certificate, Caddy internal CA, or ACME with an explicitly named directory).
- **Relay mode:** the operator's existing reverse proxy terminates public TLS and connects to Caddy with a client certificate issued by an installer-generated CA. Caddy rejects every other client in the TLS handshake.

The app, the migration job and the database sit only on internal Docker networks in every mode, so they have no route off the host. Three database principals separate bootstrap, schema changes and runtime work. Updates run the new release's migration job first. If it fails, a release gate compares the database with the recorded known state of the last good release and decides whether the old release may keep running, whether a corrected release may resume, or whether the verified pre-update dump must be restored into a new database.

## 2. Candidate versions, digests and obligations

All digests were observed on 2026-12-14 and are multi-architecture indexes containing amd64 and arm64. The release pipeline must re-pin them.

| Component | Candidate | Licence | Upstream support / patch owner |
|---|---|---|---|
| PostgreSQL | 18.7, `postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328` | PostgreSQL Licence | PGDG; major 18 EOL 2030-11. Docker Official Image |
| App base | Python 3.14.11 on Debian 13.8, `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` | PSF-2.0; Debian packages under their own licences | CPython security releases; Debian security |
| libpq | Debian `libpq5` **17.12-0+deb13u1** (source `postgresql-17`), from the base image's Debian archive; `.deb` SHA-256 amd64 `b93ae6e0…53ec98`, arm64 `bd9032e8…c1c3bb` (from the APT-verified `Packages` index) | PostgreSQL Licence (`/usr/share/doc/libpq5/copyright`) | Debian security team, `trixie-security` |
| Driver | `psycopg` **3.3.10, pure Python** (`pq.__impl__ = python`), loads `libpq.so.5` | LGPL-3.0-only | psycopg project |
| Proxy | Caddy v2.11.9, `caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | Apache-2.0 | Caddy project; Docker Official Image |
| Volume init | BusyBox 1.37, `busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec` | GPL-2.0 | Only `chown`, as an unmodified separate image |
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
- **Restore keeps the model.** `pg_dump -Fc` carries schema ownership, table ACLs and default privileges. The restore procedure creates the new database with the same database-level ACL before `pg_restore` (section 5.4).

**Probe results (both architectures).** The runtime role passed a 24-item privilege matrix:

- Allowed: `SELECT`, `INSERT`, `UPDATE`, `DELETE` on business tables, reading `django_migrations`, `SET ROLE` to itself.
- Denied with SQLSTATE 42501: writing `django_migrations`, `TRUNCATE`, `CREATE TABLE` in `aegis` and `public`, `ALTER TABLE`, `CREATE INDEX`, `DROP TABLE`, `CREATE SCHEMA`, temporary tables, `CREATE ROLE`, `SET ROLE` to the migrator, the bootstrap superuser or `pg_read_server_files`, `pg_read_file`, `COPY … TO PROGRAM`, `CREATE EXTENSION dblink`, `ALTER SYSTEM` and `CREATE DATABASE`.
- Role attributes all false, zero memberships.

The migrator passed its own matrix: schema changes in `aegis` allowed; everything outside its schema and every elevation path denied as above. The runtime role running `manage.py migrate` for release 2 failed with `permission denied for schema aegis`, and no migration was recorded. A TCP login as `aegis_bootstrap` with the correct password was refused by `pg_hba`. Each container's `/run/secrets` held only its own credential.

## 5. Controlled migrations and failed updates (F-011)

### 5.1 Ownership, serialisation and readiness (unchanged from r1, re-run)

Only the `migrate` job applies migrations, under a PostgreSQL session advisory lock (two concurrent jobs serialised, no duplicate rows). `/readyz` returns 503 while any migration of the running release is pending.

### 5.2 Release manifest and known-state record

- **Release manifest.** Every release ships the full list of migrations it knows, the subset of its new migrations that are **expand-safe** (the previous release keeps working when they are applied), and the subset that is **non-atomic** (`atomic = False`, `CREATE INDEX CONCURRENTLY`, or any operation that commits on its own). The gate refuses to run if the manifest differs from the release's migration graph.
- **Known-state record.** Before each update, the installer records the live state with the runtime role: applied migrations and a SHA-256 shape fingerprint per table (columns with types and nullability, constraints, indexes). It takes `pg_dump -Fc`, its SHA-256 and row counts at the same time.

### 5.3 Release gate

After a failed migration job, the installer runs `release_gate --after-failure` from the image of the release that failed, with the record on standard input. It needs only the runtime role.

| Condition found | Decision | Allowed next step |
|---|---|---|
| Nothing applied since the record, all recorded table shapes unchanged, no non-atomic migration attempted | `PREVIOUS_EXACT` (exit 0) | Keep or restart the previous release. Retry later with a corrected release |
| Only migrations listed as expand-safe were applied, shapes unchanged | `PREVIOUS_COMPATIBLE` (exit 0) | Keep or restart the previous release. Resume with a corrected release that keeps the applied migrations unchanged, or restore |
| A recorded migration missing, an unknown migration applied, a recorded table changed shape, a non-expand-safe migration applied, or a non-atomic migration attempted | `RESTORE_REQUIRED` (exit 3) | Stop the previous release. Restore the verified pre-update dump into a new database and switch to it |

**Maintenance rule.** A release whose manifest lists any non-atomic migration, or any new migration that is not expand-safe, must be installed with the app stopped. Migrate-first alone cannot protect the running previous release from such a migration.

### 5.4 Recovery procedures

- **Resume.** A corrected release keeps the names and content of migrations that were already applied and fixes the failed one. Its migration job applies only what is pending.
- **Fresh restore.** The failed database is kept for analysis and not overwritten:
  1. verify the dump SHA-256 against the record and read its catalogue (`pg_restore -l`);
  2. `CREATE DATABASE <new>`, revoke `PUBLIC`, grant `CONNECT` to the two service roles, revoke `PUBLIC` on schema `public`;
  3. `pg_restore --exit-on-error` as `aegis_bootstrap`, keeping owners and ACLs;
  4. verify the restored database against the record: same applied migrations, same table fingerprints, same row counts;
  5. switch `AEGIS_DB_NAME` and start the previous release; check `/readyz` and a real read path;
  6. run the gate against the restored database (expected `PREVIOUS_EXACT`).

Image rollback is never presented as schema rollback. The full recovery procedure including files and key material is WP-009 (DEC-034).

### 5.5 Probe results (both architectures)

| Scenario | Database after the failed job | Readiness | Gate | Recovery shown |
|---|---|---|---|---|
| Atomic failure (`fail`: create table, rewrite rows, divide by zero) | Nothing applied, no partial table, 0 mutated rows | Previous release 200; failed release 503 with `probefail.0001_initial` pending | `PREVIOUS_EXACT` | Previous release kept serving. A plain `compose up` of the failing release gave HTTP 502 until release 2 was restored |
| Partial release (`partial`: `0001` expand table committed, `0002` failed) | `probepartial.0001_event_table` recorded, table present, 0 backfilled rows | Previous release 200 on `/readyz` and `/items`; failed release 503 with `probepartial.0002_backfill` pending | `PREVIOUS_COMPATIBLE` | **Fresh restore** of the verified dump into `aegis_r1`: state matched the record (2 migrations, 3 items, 3 tags), switched, 200, gate `PREVIOUS_EXACT`. **Resume** on the retained database with the corrected release applied only `0002` (3 rows backfilled) and reached ready |
| Non-atomic release (`nonatomic`: rename column, then fail; app stopped first) | Rename committed, migration **not recorded** | Previous release `/readyz` **200**, but `/items` **500** (`ProgrammingError`) | `RESTORE_REQUIRED`: `probecore_item` changed shape; non-atomic migration may have left side effects | **Fresh restore** into `aegis_r2`: matched the record, switched, `/readyz` and `/items` 200, gate `PREVIOUS_EXACT` |

The non-atomic case shows why migration records alone are not a compatibility check: the previous release's readiness check passed on a schema it could not use.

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
| AC-ADM-012 / AC-NFR-013 controlled migration and recovery | Concurrent migrations, upgrade, atomic, partial and non-atomic failures, gate decisions, resume, verified fresh restore | PASS (synthetic releases in one probe image) |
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
| Release manifest misdeclares a migration as expand-safe | Gate trusts the manifest; migration review must check it; shape fingerprint catches shape changes to existing tables |
| Non-atomic migration installed without maintenance mode | Previous release can break while running; installer must enforce the rule from the manifest |
| Operator loses the relay client key | Relay rejects their proxy; installer documents re-issuing |
| Naive `compose up` update | Still causes 502 on a failed migration; installer encodes migrate-first |

## 12. Main-target integration proposal for the accepted WP-001 tree

Unchanged from r1 and still pending an authorised branch and merge authorisation:

- `origin/main` (`666fb81a58cf`) is an ancestor of the accepted branch; a fast-forward would carry the deliberate red commit `7cef646` and its revert.
- Proposed candidate: one squash commit on `origin/main` whose tree equals PO commit `9c26584` (tree `5cdd08415821b4065f7345f22a3b7bf97463c56f87c11002fef6b1175eff6d59`; 99 files, +14,829/−119; no `test_ci_failure_path.py`). Built locally only.
- Once authorised: push to a branch the PO names, open a PR into `main`, confirm `git diff 9c26584 <candidate>` is empty, require green CI, merge keeping the single commit. PR #2 and PR #3 then close as superseded records.
