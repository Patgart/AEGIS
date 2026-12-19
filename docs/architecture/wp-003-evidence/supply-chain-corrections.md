<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-003 candidate supply-chain corrections (COORD-20261219-PO-004: F-037, F-038)

Status: submitted for PO review as COORD-20261219-DEV-033. Branch-local development candidate
(`claude/project-thread-phgq1p`); nothing merged, released, published or deployed outside
disposable local and CI hosts. Tested revision
`bccdce8f1adb506abdd1429b3ce3c9c0b36d3b903c53f0ba5832cf39b688d147`; later commits add
documentation, coordination and logs only. The route and UI behaviour is unchanged from DEV-032
(`default-route-candidate.md`); this file covers the corrections and the refreshed evidence.
Contract unchanged: `1.0.0-proposal.5`, SHA-256
`9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba`.

## F-037: bundled npm components in the candidate SBOM

**Fragment.** `deploy/release/frontend-sbom.py generate` writes a CycloneDX 1.6 fragment with
exactly the packages the production build put into the JavaScript bundle. The source of truth is
the build's `third-party-inventory.json`, which the Vite plugin writes from Rollup's module graph.
Each component is reconciled before it is written, and every failure is reported:

- an exact version, present in `frontend/package-lock.json` at that version with one SHA-512
  integrity (written into the component as a hash);
- a `https://registry.npmjs.org/` tarball (recorded as the distribution reference);
- not marked development-only in the lock;
- the same licence as the lock, and a `name version (licence)` heading in the bundle's
  `THIRD-PARTY-NOTICES.txt`.

So build-only tooling (Vite, TypeScript, ESLint, test libraries) cannot appear: it is not in the
bundle, and a `dev` lock entry is refused. Package URLs are `pkg:npm/<name>@<version>`, with scoped
names encoded as `pkg:npm/%40scope/name@…`. The bundle itself is the metadata component
(AGPL-3.0-only). It carries the SHA-256 of the lock file and of the shipped bundle's file manifest.
The serial number is derived from the content, so the fragment is reproducible: the same bytes
came from the local and both CI builds.

| Component (purl) | Licence | Lock SHA-512 (prefix) |
|---|---|---|
| `pkg:npm/i18next@27.2.13` | MIT | `d01d61bd6964…` |
| `pkg:npm/react@19.3.1` | MIT | `40d85676dee7…` |
| `pkg:npm/react-dom@19.3.1` | MIT | `6346c0473e77…` |
| `pkg:npm/react-i18next@18.0.3` | MIT | `4bce2bb55b9a…` |
| `pkg:npm/scheduler@0.28.0` | MIT | `8eea2b7c2988…` |

**Identity recorded with the image results (10-build and 90, both architectures):**

| Item | SHA-256 |
|---|---|
| `frontend/package-lock.json` | `549c4f5de4860792105e91afb01f830d77e78c4b960b78294ac55d8f65e7a31a` |
| Staged bundle manifest (`/app/frontend`, build output without `.vite/`) | `72c642019bd39472c0995f9224e348a593364cc00a9f52aa310879014db036c8` |
| Fragment `/app/frontend.cdx.json` | `a9fffb6d1581faf77ecb0cc8ac4725b4d29b70bafa8fb54aa35fb315e98382e5` |

**Shipping.** `build-image.sh` generates the fragment from the staged bundle and the lock, and
the build fails if reconciliation fails. The Dockerfile ships it root-owned, mode 0444, as
`/app/frontend.cdx.json`, outside the served directory. Section 38 checks that `/app` holds exactly
the code, entry point, notices, frontend and this record.

**Suite section 90, per architecture:**

1. Copies the fragment and `/app/frontend` out of the built image.
2. `verify`: the fragment equals what the image's own bundle, inventory and notices and the
   reviewed lock require (PASS, 5 components).
3. Strict CycloneDX 1.6 JSON-schema validation (cyclonedx-python-lib from the backend dev lock):
   PASS.
4. Negative controls, each expected to fail and failing:
   - a fragment missing a bundled component;
   - a fragment with a changed version;
   - a fragment that adds a build-only tool (`vite@8.4.4`);
   - the shipped fragment against a bundle whose inventory lost a component.
5. `merge` adds the bundle and its five components to the Syft image SBOM (`app-candidate`;
   2804 + 6 components on amd64, 2803 + 6 on arm64). The merged SBOM passes the strict schema.
6. Grype scans the merged SBOM with the same scanner image, database and `check-scan.py` gate.
   The npm components are present, with **0 npm matches**. The gate shows 0 fixable
   Critical/High and 0 without disposition.
7. Positive control: the same SBOM plus the synthetic `pkg:npm/lodash@4.17.15` yields 5 lodash
   matches (GHSA advisories, 3 fixable High). The same gate fails (exit 1, expected), so the
   frontend scope really is scanned and gated.
8. Syft's own catalogue still lists no JavaScript component for the bundle (informational;
   the bundle has no package manifest). That gap is what the fragment closes.

**Fixtures** (`deploy/tests/frontend-sbom-test.py`, in CI `backend checks`): 19 cases plus the
strict schema check, all passing. Covered:

- the routine case, including scoped-name encoding and no build tool in the output;
- missing, extra (build tool), re-versioned and renamed components;
- a purl that disagrees with the name and version;
- a changed hash or licence;
- a bundle file or lock integrity changed after generation;
- a package not in the lock or at another version;
- a development-only package, a missing notice, a version range, a duplicate entry and a
  non-registry tarball;
- merge, and a merge clash.

## F-038: exact images, scan metadata and per-finding mapping

| | amd64 | arm64 |
|---|---|---|
| App image (local ID = OCI index digest) | `sha256:0657c4963073611b416b7f53feb6db883e30aaffe205956f2313ceb80f6f957f` | `sha256:4c4784d4de9eedc6970d9a1fd59e48ae8ff7a7a46a7fa02ab488bed0c38c0ecf` |
| Pinned base | `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` (SBOM 2749 components) | same (2748 components) |
| libpq5 layer | `17.12-0+deb13u1` | same |
| Scanner | Grype 0.122.1 (pinned image in `deploy/security/scanners.env`), database built 2026-12-19T06:18:18Z, schema v6.1.11 | same |
| `app-image.cdx.json` / `.grype.json` SHA-256 | `655883d6a5cb…` / `5207ec49479b…` | `da9fe1e0ba8d…` / `bff9d758ee1d…` |
| `app-candidate.cdx.json` / `.grype.json` SHA-256 | `7c1704cc0596…` / `67d2fcce73d8…` | `537e66692844…` / `6037830dcfe5…` |
| Raw app matches | 253 (Critical 2, High 79, Medium 86, Low 13, Negligible 73) | same |
| Deploy job | 155894034403 | 155894034551 |

The full SBOM and scan JSON files are in the run's `deploy-logs-<runner>` artifact, which the
checksums above identify. The committed excerpts hold the full component table (Syft), every raw
match with its disposition, and the gate output:
`logs/run-bccdce8-{amd64,arm64}/90-sbom-and-scan.app-image.excerpt.log`. The per-finding map is
in `…finding-map.excerpt.log`.

**Per-finding mapping** (`deploy/tests/finding-map.py`, every report of the run):

| Finding | App image and candidate SBOM | Official PostgreSQL pin (image-db) | Caddy / BusyBox | Runtime applicability evidence in the same run |
|---|---|---|---|---|
| CVE-2026-151128 (Critical, Perl Module::Load) | `perl-base 5.40.1-6+deb13u1`, not-fixed; DEV disposition `not-applicable`, base scope | `libperl5.40`, `perl`, `perl-base`, `perl-modules-5.40`: no disposition (F-018 gate, red) | not reported | 90: no package ships `Module/Load.pm`, absent from every `@INC` directory and the file system |
| CVE-2026-151129 (Critical, Perl Module::Load) | same | same | not reported | same |
| CVE-2026-119586 (High, sqlite3 shell `.recover`) | `libsqlite3-0 3.46.1-7+deb13u2`, wont-fix; `not-applicable`, base scope | `libsqlite3-0`: no disposition (red) | not reported | 90: no `sqlite3`/`sqlite3-tools` package and no `sqlite3*` executable in the image |
| CVE-2026-154739 (High, SQLite FTS5) | `libsqlite3-0 3.46.1-7+deb13u2`, not-fixed; `not-applicable`, base scope | `libsqlite3-0`: no disposition (red) | not reported | 35: no gunicorn master or worker of the running product app maps `libsqlite3`/`_sqlite3`; positive control maps it after `import sqlite3` |
| CVE-2026-154740 (High, SQLite FTS5) | same | same | not reported | same |

**What changed since the PO-approved `a1ba543` digests.** The app images gained `/app/frontend`
(DEV-032) and `/app/frontend.cdx.json` (this change). The base pin, libpq5 layer, Debian updates
and Python lock are unchanged. With the same Grype database, the raw app-image match list is
identical, line for line and on both architectures, at `a1ba543`, `d584e91` and `bccdce8`
(compared from the committed excerpts). The merged candidate SBOM adds no match. The dispositions
file is unchanged since `a1ba543`; the gate's pass is policy evidence, not PO approval (PO-004).

**Red gates (unchanged, reported):** `image-db.grype` (official PostgreSQL 18 pin: 40 fixable
Critical/High, 114 without in-scope disposition, 172 out of scope on amd64) and
`image-proxy.grype` (official Caddy pin: 42 fixable Critical/High) fail on both architectures.
This is F-018 in WP-075, a v1.0 gate (DEC-059). There was no bypass, repin or new disposition.

## Refreshed regression evidence at the tested revision

| Run | Result |
|---|---|
| ci [50523520717](https://github.com/Patgart/AEGIS/actions/runs/50523520717) | green: backend (pytest 599 + 1 skipped, fixtures incl. F-037 20/20, runtime smoke, parity), PostgreSQL 36, frontend |
| postgres-major-comparison [50523520599](https://github.com/Patgart/AEGIS/actions/runs/50523520599) | green, both architectures |
| deploy [50523520721](https://github.com/Patgart/AEGIS/actions/runs/50523520721) | 745 ok and 2 mismatches per architecture, only the F-018 gates. 10 17/0, 20 18/0 (install + shell/meta), 25 20/0 (upgrade), 37 67/0, 38 100/0 (browser 43/43; integrated and relay), 65 56/0 (restore), 70 18/0, 95 40/0, 90 63/2 |
| Local, working tree = `bccdce8` (binary variant, 00–38) | 366 ok, 0 mismatches (`logs/local-bccdce8/`) |

## Commands

```sh
python3 deploy/release/frontend-sbom.py generate <frontend-dir> frontend/package-lock.json out.cdx.json
python3 deploy/release/frontend-sbom.py verify out.cdx.json <frontend-dir> frontend/package-lock.json
(cd backend && uv run python -I ../deploy/tests/frontend-sbom-test.py --validate)
AEGIS_TEST_DISPOSABLE=1 AEGIS_TEST_FRONTEND_DIST=$PWD/frontend/dist \
  AEGIS_TEST_BROWSER_ROOT=/opt/aegis-test-browser AEGIS_TEST_BROWSER_USER=aegis-browser \
  bash deploy/tests/run-deployment-tests.sh <new-work-dir> <new-log-dir>
```

## Limits

- The full SBOM and scan JSON files are in the CI artifact, identified by the SHA-256 values
  above. The repository holds the extracted tables, not the multi-megabyte JSON files.
- Grype found no advisory for the five bundled packages in this database. The positive control
  proves the matcher and the gate cover npm components; it says nothing about future advisories.
- Not run: Windows or macOS hosts, accessibility beyond the browser smoke, and production
  registration or deployment (excluded).
