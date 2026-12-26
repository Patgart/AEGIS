<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-105: changed application scan evidence (COORD-20261226-PO-003, DEC-084)

DEV, 2026-12-26 (DEV-102). DEC-084 authorised a reviewable DEV proposal for exactly five
application rows per report and platform, under the existing disposition mechanism, only with
version-specific proof. This page is that proposal and its evidence. It is not a risk acceptance;
the PO decides. Strict release checks stay as they are.

## 1. What changed and where

Raw reports of [run 51923109814](https://github.com/Patgart/AEGIS/actions/runs/51923109814) (Grype
database built 2026-12-26T06:18:44Z, the same on both architectures), read from the archived job
logs of both scan jobs:

| Report (both architectures) | All matches | Critical/High | Rows of the two CVEs (raw match points) |
|---|---|---|---|
| app-image, app-candidate, app-k1 controls | 288 | 89 (84 before) | 5: one match per package, each with 3 file locations |
| image-db (pinned PostgreSQL) | 371 | 163 (157 before) | the same 5 plus `libicu76` 76.1-4 CVE-2026-137326 (carried under F-018, no disposition here) |
| image-proxy-init (pinned Caddy) | 87 | 58 | none |

The five application rows, each `fix=not-fixed`:

| Vulnerability | Package and version | Image layer (check-scan scope) |
|---|---|---|
| CVE-2026-159452 (SQLite FTS5, `fts5PoslistFilterCallback`) | `libsqlite3-0` 3.46.1-7+deb13u2 | pinned Python base: `aegis-app/base=python:3.14-slim-trixie@sha256:03d49e06…` |
| CVE-2026-144715 (MIT krb5 KDB, KDC or kadmind) | `libgssapi-krb5-2`, `libk5crypto3`, `libkrb5-3`, `libkrb5support0` 1.21.3-5+deb13u2 | the pinned libpq5 closure: `aegis-app/libpq5=17.12-0+deb13u1` |

**Upstream status** (Debian security tracker, read 2026-12-26): CVE-2026-159452 vulnerable in
trixie 3.46.1-7+deb13u2, fixed only in forky/sid 3.55.0-1; CVE-2026-144715 vulnerable in trixie
and trixie-security 1.21.3-5+deb13u2 and unfixed in sid (bug 1157658, upstream fix in krb5
1.22.4). No fixed package exists for the pinned release, so no remediation by upgrade is
available; the gate blocks again as soon as Grype reports a fix.

## 2. Applicability proof in the actual images

`deploy/security/applicability-probe.py` runs inside a container of the exact image (standard
library only, every expectation printed, exit 1 on any failure). The versions it checks are read
from the disposition rows themselves, so a version change breaks the proof and the disposition
together.

- **Kerberos KDB (`kdb`).** For each of the four packages: the installed version is exactly the
  disposed one; its dpkg file list has no KDB, KDC or kadmin path; no shared object it ships
  exports a KDB or kadm5 symbol (ELF dynamic symbol table, defined symbols, prefixes `krb5_db_`,
  `krb5_dbe_`, `kdb_`, `ulog_`, `kadm5_`, `krb5_ldap_`). No `libkdb5`, `krb5kdc`, `kadmind`,
  `kdb5_util`, `kadmin.local`, `kprop` or KDB plugin directory exists anywhere in the image; no
  `krb5.conf`, keytab or `KRB5*` variable. Positive controls: the same reader finds the client
  entry points (`krb5_init_context`, `gss_init_sec_context`, `krb5_c_encrypt`,
  `krb5int_mutex_alloc`) and the same walk finds `libkrb5.so.3`.
- **SQLite FTS5 (`sqlite`).** The installed `libsqlite3-0` is exactly the disposed version; no
  gunicorn process (at least three: master and workers) maps `libsqlite3` or `_sqlite3` or holds an
  SQLite file open, after the app has served requests. Positive control: the probe's own process
  maps the library after `import sqlite3`, and the library reports version 3.46.1 with
  `ENABLE_FTS5`, so the affected code exists on disk and the check can see it.

Where it runs (system variant, both architectures):

| Section (group) | Image | Probes |
|---|---|---|
| 38 (core) | the exact product app image (bound by image id) | `sqlite` and `kdb` in the running app |
| 90 (scan) | the scanned product app image | `kdb`, read-only, no network |
| 88 U (identity) | the exact candidate image installation U ran | `sqlite` and `kdb` in the running app after the browser phases |

The existing `sqlite_maps` checks (sections 35 and 38) are kept. Local development check: the
probe passed (`kdb` and `sqlite`, all positive controls) in a test image made of the pinned base and
the krb5 libraries and dpkg records copied from the pinned PostgreSQL image (same versions); the
binary variant of this container has no Debian libpq5 closure, so the authoritative results are
the CI runs.

## 3. The exact candidate image (section 88 U9)

Section 90's `app-candidate` report is the product app SBOM merged with the frontend inventory: it
does not identify the candidate image of section 88. U9 now saves the image installation U ran
(by the container's image id), builds its own SBOM with the pinned Syft and the pinned base
image's SBOM, scans it with the pinned Grype and gates it with `check-scan.py` against
`aegis-app/base=…;libpq5=…;image=<candidate id>`. The SBOM, Syft table and raw report are kept in
the job's logs with their SHA-256. Expected and asserted: the gate fails (exit 1) only on the three
F-076 OpenSSL rows (CVE-2026-120664 on `libssl3t64`, `openssl`, `openssl-provider-legacy`,
WP-010), and each of the five F-105 rows is covered (`disposition=not-applicable`). Any other
missing row fails the step.

## 4. Proposal

1. Five disposition rows in `deploy/security/vulnerability-dispositions.json`, `not-applicable`,
   each scoped to exactly that vulnerability, package, version, layer scope and both platforms,
   with the proof above in `applicability` and `review`. Nothing else in that file changes.
2. The matching DEC-081 development fingerprint diff (`.github/ci/development_scan.json`) from the
   first complete run with these rows: app-image and app-candidate still fail only on the F-076
   rows (count 89, `without in-scope disposition: 3`), image-db shows the six F-018 deltas at the
   unchanged digest. Negative replays for changed, missing and additional evidence against the
   archived logs are in [dev-102.md](../../deploy-accounting/dev-102.md). PO verifies before any
   integration; no automatic refresh.
3. F-105 stays High until the PO decides.
