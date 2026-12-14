<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-002 deployment and controlled-migration design (r1)

| Field | Value |
|---|---|
| Status | **Proposed**, for PO review under COORD-20261214-PO-007. Nothing here is approved or implemented. |
| Work package | WP-002 / v0.1 (ADM-012, ADM-016; NFR-001/009/010/013, SEC-009) |
| Base | WP-001 accepted at `75b44e1dd490` (PO-007). Probe inputs committed at `41f78761a38f` |
| Decisions requested | DEC-027 D-04 (driver packaging), D-05 (PostgreSQL), D-07 (proxy); WP-002 portion of DEC-028 (migration ownership); [ADR-005](../adr/ADR-005-postgresql-authoritative-database.md); [ADR-033](../adr/ADR-033-staged-compose-deployment-and-controlled-migrations.md) |
| Evidence | [wp-002-evidence/](wp-002-evidence/README.md): runner, inputs and raw logs of a clean-checkout run on 2026-12-14 |

## 1. Recommendation in one paragraph

Ship the first deployable slice as **four Compose services on one host**:

- `db`: PostgreSQL 18;
- `migrate`: a one-shot migration job from the app image;
- `app`: Django under gunicorn;
- `proxy`: Caddy, behind an opt-in `caddy` profile, with a tiny `proxy-init` one-shot that fixes volume ownership.

Every service runs non-root, except the one-shot `proxy-init`, which keeps only `CAP_CHOWN` and has no network. All services use a read-only root filesystem, `cap_drop: ALL` and `no-new-privileges`. The database and app publish no ports. In integrated mode, app, migration job and database sit only on internal networks.

Operators either use the integrated Caddy, with TLS from an operator-supplied certificate, Caddy's internal CA or optional ACME, or drop the profile and put their existing reverse proxy in front of a loopback-only app port.

Updates are administrator-initiated on the host in this order:

1. back up;
2. pull the pinned images;
3. run the new release's migration job, which takes an advisory lock;
4. replace the app only if the migration succeeded.

This keeps the old release serving when a migration fails. The probe showed that the naive single `docker compose up` causes an outage in that case.

## 2. Candidate versions, digests and obligations

All digests were observed on 2026-12-14 (`docker image inspect`, `docker buildx imagetools inspect`). The release pipeline must re-pin them.

| Component | Candidate | Platforms in index | Licence | Upstream support / patch owner |
|---|---|---|---|---|
| PostgreSQL | 18.7 (Debian 18.7-1.pgdg13+5), `postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328` | amd64, arm64/v8 (+others) | PostgreSQL Licence | PGDG, minor releases quarterly; major 18 EOL 2030-11 (WP-001 proposal). Image: Docker Official Images |
| App base | Python 3.14.11 on Debian 13.8, `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` | amd64, arm64/v8 | PSF-2.0; Debian packages under their own licences | CPython security releases; Debian security for OS packages (OpenSSL 3.5.10-1~deb13u1 seen in SBOM) |
| Proxy | Caddy v2.11.9, `caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | amd64, arm64/v8 | Apache-2.0 | Caddy project; image: Docker Official Images |
| Volume init | BusyBox 1.37, `busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec` | (not checked) | GPL-2.0 (BusyBox) | Only `chown` is used, as a separate unmodified image. Redistribution of the image needs the GPL source offer |
| Django | 6.1.4 | wheel (pure) | BSD-3-Clause | Django; 6.1 security support per WP-001 proposal 6.1 |
| psycopg | 3.3.10 (+ `psycopg-binary` 3.3.10 in the probe) | binary wheels for both | LGPL-3.0-only; binary wheel bundles 14 libraries (section 5) | psycopg project; bundled libraries patched only when psycopg re-releases |
| gunicorn | 27.0.1 (**new production dependency**) | wheel (pure) | MIT | Benoit Chesneau / gunicorn project |
| asgiref, sqlparse | 3.13.0, 0.6.1 | wheels (pure) | BSD-3-Clause | Django project |

The ARM64 entries are listed in the multi-arch indexes, but nothing was run on ARM64 (see section 9).

**Source and notice obligations for an image release:**

- Ship the AGPL source of AEGIS itself.
- Ship notices and licence texts for every Python package and Debian package in the image. The SBOM is the inventory; the OS packages carry their own `/usr/share/doc/*/copyright`.
- For LGPL psycopg, the user's right to replace the library is met because it is an unmodified, dynamically imported Python package in a documented venv.
- For BusyBox (GPL-2.0), provide a source offer or a link to the exact upstream source if the project redistributes that image rather than referencing the official one.
- Caddy (Apache-2.0) and PostgreSQL need their NOTICE/licence files when redistributed.

The recommendation is to **reference** the official images by digest and not mirror them. Only the AEGIS app image is then an AEGIS distribution. The PO and human owner confirm this at WP-010/068 (DEC-050).

## 3. Topology

```
                  host 127.0.0.1:8443 (or :443 via host firewall/NAT, operator choice)
                              │
      ingress (bridge) ── proxy (Caddy, uid 10002) ── edge (internal) ── app (gunicorn, uid 10001)
                                                                          │
                              backend (internal) ── migrate (one-shot, uid 10001)
                                                 └── db (PostgreSQL, uid 999, no published port)
```

| Service | User | Root FS | Capabilities | Networks | Published |
|---|---|---|---|---|---|
| db | 999:999 | read-only, tmpfs `/var/run/postgresql`, `/tmp` | none | backend | none |
| migrate | 10001:10001 | read-only | none | backend | none |
| app | 10001:10001 | read-only, tmpfs `/tmp` | none | backend, edge | none (integrated mode) |
| proxy-init | 0:0, exits immediately | read-only | `CHOWN` only | none | none |
| proxy | 10002:10002 | read-only, volumes `/data`, `/config` | none (listens on 8443) | edge, ingress | `127.0.0.1:8443` |

All of this was observed by `docker inspect` in the probe ([40 log](wp-002-evidence/logs/run-41f7876/40-privilege-and-network.log)). There is no Docker socket, and no container is privileged.

- **Egress.** In integrated mode the app has no default route and cannot resolve external names. Only the proxy has a route off the host, which it needs for ACME. Application egress for assessments is a WP-007 decision (DEC-032).
- **Ports.** The proxy listens on 8443 inside the container, so it needs no `NET_BIND_SERVICE`. Exposing 443 is a host decision: a host firewall redirect, or publishing `443:8443` if the operator accepts it.
- **Secrets.** Compose `file:` secrets are bind mounts that keep host ownership and mode. Compose ignores `uid`/`mode` for them outside Swarm. The installer therefore writes one copy per consumer, owned by that consumer's UID with mode 0400: `db_password` for 10001 and `db_password_db` for 999. There are no default passwords: the installer generates random values (NFR-001).

### 3.1 Proxy modes (ADM-016)

| | Integrated Caddy (`--profile caddy`) | Existing operator proxy (`compose.external-proxy.yaml`) |
|---|---|---|
| TLS termination | Caddy | Operator proxy |
| App exposure | Only on internal `edge` | `127.0.0.1:18000` on the host |
| App egress | None (no default route, probe-verified) | **Has a default route**, because publishing a port needs a non-internal network (probe-verified). Mitigated by host firewall until WP-007 |
| Trust of `X-Forwarded-Proto` | Caddy overwrites it (`header_up`) | Operator proxy **must overwrite** it. App trusts it only because the port is loopback-only |
| Probe result | HTTPS 200 with custom CA, `secure_request: true`; HTTP 502 → 200 lifecycle | HTTP 200 with header (`secure_request: true`), without header `false`, foreign Host 400 |

The alternative for an operator proxy running in a container is to attach it to the `edge` network as an external network. This avoids the published port and the app egress, but it couples the stacks. It is documented as an option and was not probed.

### 3.2 Certificates and trust flows

The Caddyfile takes `AEGIS_TLS`, which Caddy substitutes before parsing:

- **Custom certificate** (`/certs/cert.pem /certs/key.pem`). PASS with a synthetic CA (P-256, SAN `aegis.test`). Clients trust the operator's CA; the negative check without the CA gave curl exit 60. The key is owned by 10002 with mode 0400 on a read-only mount.
- **Internal CA** (`internal`). PASS. The root is extracted from `/data/caddy/pki/authorities/local/root.crt` and distributed to clients by the administrator.
- **ACME** (an email address). This mode is **configuration-only**: no public ACME call was made and Pebble was not available. The offline `caddy adapt` shows two issuers, Let's Encrypt and then **ZeroSSL** (`https://acme.zerossl.com/v2/DV90`), with the given email.
  - The product should make the issuer explicit (`acme_ca`), so certificate requests and the account email go only to a CA the operator chose.
  - ACME also needs inbound 80/443 or DNS-01, which is an operator choice and must be documented.

## 4. Controlled migrations (ADM-012, NFR-013; DEC-028 WP-002 portion)

- **Ownership.** Only the `migrate` job applies schema changes. The app process never migrates at start-up. Product migrations stay owned by the Django app that defines the models (DEC-028; ADR-001 modules as apps).
- **Serialisation.** `migrate_locked` holds a PostgreSQL session advisory lock for the whole run. In the probe, two jobs started together: the second logged `waiting` five times and then found nothing to do, and no migration row was duplicated ([50 log](wp-002-evidence/logs/run-41f7876/50-serialised-migrations.log)).
- **Atomicity.** On PostgreSQL each Django migration runs in one transaction. The probe's failing migration created a table, rewrote all rows and then divided by zero. Afterwards there was no partial table, no mutated row and no `django_migrations` record.
  - Non-transactional operations (`CREATE INDEX CONCURRENTLY`, `atomic = False`) lose this property. They need a review rule and their own recovery notes.
- **Readiness.** `/readyz` returns 503 while any migration is pending, and the Compose health check uses it. A process of a release whose migration failed reported `503 {"pending_migrations": ["probefail.0001_initial"]}` instead of serving.
- **Update procedure (host-side, administrator-initiated; ADR-029):**
  1. `pg_dump -Fc` backup, verified by checksum;
  2. pull the pinned digests and verify signatures (WP-010);
  3. `docker compose run --rm migrate` with the new image;
  4. only if step 3 succeeds, `docker compose up -d --wait`;
  5. check `/readyz`.
  - **Probe finding.** A plain `docker compose up -d` with a failing release recreated the app container before the migration result was known. The app stayed `created`, and the site returned **502** until the previous release was brought back.
  - Running the migration first left the old app serving (200). The installer and runbook must therefore encode this order. It is not optional advice.
- **Compatibility rule.** Releases use expand/contract migrations, so release N−1 code runs against the release N schema. A release that breaks this must say so and require downtime.
- **Recovery boundary:**
  - A migration that **failed** needs no schema repair: return to the previous image (probe: 200 after recovery).
  - A migration that **succeeded but is wrong** is not undone by an image rollback. Recovery is a restore of the pre-update dump into a fresh database. The probe restored the release-1 dump into a scratch database and found the release-1 rows and no release-2 table. The full procedure, with key material and files, is WP-009 (DEC-034).
  - Reverse migrations are not a supported recovery path.

## 5. Database and driver (D-04, D-05)

- **D-05: PostgreSQL 18.7, official image, pinned by digest.** It runs hardened as UID 999 with a read-only root filesystem, no capabilities and no published port, with SCRAM authentication and data checksums enabled at initdb. All of this was observed in the probe, which closes the WP-001 "database unhardened" deviation for this topology.
  - Limits: `shm_size: 128m` was used; tuning, connection limits and `pg_hba` restrictions beyond SCRAM are not yet evidenced.
- **D-04: driver packaging.** Two options:
  - **A. `psycopg[binary]`.** Probe-proven (bundled libpq reports version 180007, that is 18.7), offline-buildable and identical on amd64 and arm64 wheels. But the wheel bundles 14 libraries (`libpq`, `libssl`, `libcrypto`, krb5, LDAP, SASL and others). Syft listed them only as files, **not as packages**, so the image SBOM and scanners cannot see them, and their patch latency follows psycopg releases.
  - **B. `psycopg` (pure) or `psycopg[c]` against Debian trixie `libpq5`.** OpenSSL and libpq become Debian packages that appear in the SBOM and get Debian security updates. It needs `apt` during the image build. **Not probed:** `deb.debian.org` is not reachable from this environment.
  - **Recommendation: B for released images,** because it gives visible, Debian-patched libraries. A stays the documented fallback and the development default until B is evidenced on both architectures in CI.

## 6. Image, SBOM and scanning (SEC-009)

- **Build.**
  - Multi-stage on the pinned base. Wheels are fetched on the host with `--require-hashes` and installed with `pip --no-index --require-hashes` in a `docker build --network none`.
  - `pip` is removed from the runtime venv, and the image runs as `USER 10001:10001`.
  - Probe image: 305 MB. Buildx multi-arch for amd64 and arm64 (ADR-027) is planned, not run.
- **SBOM.** Syft (pinned digest) produced CycloneDX from `docker save` output without any Docker socket. It found 2,777 components: 87 Debian packages, 7 Python packages and the file inventory.
  - The raw CycloneDX file (956 KB, SHA-256 `6fe8bbd245992f71a44e75715a98e19b9f803bbe0e78acf17d6c12d8e900a5b1`) was not committed; the Syft table is in the evidence folder.
  - The bundled-library gap in section 5 means a package-level SBOM is incomplete under option A.
- **Vulnerability scan: BLOCKED here.** Grype could not download its database (`grype.anchore.io` refused by this environment's proxy). The plan is a CI job on GitHub-hosted runners: Grype or Trivy, pinned by digest, scanning the built image and failing on fixable Critical/High findings. Exceptions are recorded in the risk register, never silenced. The job runs at WP-002 implementation, when the first image exists.
- **Signing and verification before update** stay at WP-010 (DEC-050).

## 7. Verification plan (maps to acceptance)

| Criterion | Test (implementation phase) | Probe status today |
|---|---|---|
| AC-NFR-001 clean install, no default password | CI job: fresh host, installer generates secrets, `up --wait`, `/readyz` 200 through each proxy mode | PASS in probe (custom-cert and internal-CA integrated modes, existing-proxy mode) |
| AC-ADM-016 both proxy modes, custom certs, optional ACME | Integrated: custom cert + internal CA + negative trust; existing proxy: header/host tests; ACME against Pebble in CI | PASS except ACME: **NOT RUN** (configuration only) |
| AC-NFR-010 least privilege, private ports, no socket | `docker inspect` assertions (user, read-only, caps, no-new-privileges, ports loopback-only, no socket), internal-network and route checks | PASS (5/5 services) |
| AC-ADM-012 / AC-NFR-013 controlled migration, upgrade, failed-migration recovery | Release N→N+1 upgrade, concurrent migrate, failing migration with rollback assertions, migrate-first ordering, restore of pre-update dump into fresh DB | PASS (synthetic releases in one probe image) |
| AC-SEC-009 pinning, scan, SBOM | Digest pins, hashed wheels, image SBOM artifact, scanner gate | Pins and SBOM PASS; scan **BLOCKED** (DB download) |
| AC-NFR-009 AMD64/ARM64, IPv4/IPv6 | Buildx matrix + arm64 runner; dual-stack Compose network test | **NOT RUN** (amd64/IPv4 only) |

Exact probe commands, the platform and the revision are in [wp-002-evidence/README.md](wp-002-evidence/README.md).

## 8. Alternatives considered

- **Six services up front** (worker, broker, scheduler). Rejected for WP-002 under DEC-027 D-13 (staged). Those services arrive at WP-008.
- **Migrate on app start-up.** Rejected: it races between replicas, blocks readiness opaquely and hides failures in app logs.
- **Init container via `depends_on` only.** Kept for first install. The probe showed it is unsafe as the update procedure (502), hence the migrate-first runbook.
- **Traefik or nginx as the integrated proxy.** Caddy gives automatic internal/ACME TLS with less configuration (D-07), and the existing-proxy mode covers operators who prefer others.
- **Docker socket-driven updater** (for example Watchtower). Excluded by ADR-019 and ADM-012.
- **Proxy as root with `NET_BIND_SERVICE`.** Avoided by listening on 8443.

## 9. Evidence gaps (explicit)

- **ARM64:** no run.
- **IPv6:** no dual-stack network.
- **ACME:** no issuance; Pebble unavailable here.
- **Vulnerability scan:** blocked.
- **Option B driver:** not built.
- **Operator proxy:** probed only as host-side curl, not a real nginx/Traefik.
- **Rootless Docker and Podman:** not tested.
- **Resource and memory sizing, PostgreSQL tuning:** not tested.
- **Backup:** covered only `pg_dump`/`pg_restore` mechanics on synthetic data; consistency with files and keys is WP-009.

## 10. When to reverse a choice

- Adopt option A for releases if Debian `libpq5` lags a needed libpq feature or fix by more than one psycopg release.
- Move from Caddy to another proxy if the proxy needs a plugin Caddy cannot provide without a custom build.
- Revisit the internal-only app networks when WP-007 introduces the egress path. The app will then need a controlled route.
- Revisit gunicorn if WP-003 adopts ASGI features. uvicorn workers would be a new dependency decision.

## 11. Proposed risks (for the PO to register)

| Risk | Note |
|---|---|
| Naive `compose up` update causes outage on failed migration | Mitigated by migrate-first runbook; installer must enforce it |
| Bundled libraries invisible to SBOM (option A) | Mitigated by option B |
| Existing-proxy mode gives the app egress | Host firewall now; WP-007 control |
| ACME issuer fallback to a second CA | Make `acme_ca` explicit |
| Compose file secrets ignore uid/mode | Installer writes per-consumer 0400 files |

## 12. Main-target integration proposal for the accepted WP-001 tree

PO-007 asks for a `main` candidate that excludes the deliberate red commit from mainline history.

- `origin/main` (`666fb81a58cf`) is an ancestor of the accepted branch. A fast-forward would therefore carry `7cef646` (the deliberate failure) and its revert into `main`.
- **Proposed candidate:** one squash commit on top of `origin/main` whose tree equals PO commit `9c26584` (the accepted `75b44e1dd490` tree plus the PO acceptance records):
  - Tree `5cdd08415821b4065f7345f22a3b7bf97463c56f87c11002fef6b1175eff6d59`.
  - Diff against `main`: 99 files, +14,829/−119.
  - `test_ci_failure_path.py` is absent from the tree.
  - Code, lock and workflow are identical to the accepted revision. The only paths that differ from it are six PO-owned governance files.
- **Reproduction** (local, not pushed):
  `GIT_AUTHOR_NAME=… GIT_COMMITTER_DATE=2026-12-14T15:00:00Z git commit-tree 5cdd0841… -p 666fb81a… -m "WP-001: repository bootstrap (accepted at 75b44e1dd490, PO-007)"` gave `6ed25f64eae4…` in this session; the SHA depends on author, committer and dates.
- **Steps once a merge is authorised:**
  1. push the candidate to a branch the PO names. DEV may push only `claude/project-thread-phgq1p`, so this needs explicit permission or a PO-created branch;
  2. open a PR into `main`;
  3. confirm `git diff 9c26584 <candidate>` is empty;
  4. require green CI on the candidate head;
  5. merge with a merge method that keeps the single commit.
- PR #2 and PR #3 then close as superseded records, not merged.
