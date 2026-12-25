# SEC-009 record for the exact app image IDs (COORD-20261220-PO-006)

The PO asked for a compact record, per platform, covering the app image IDs whose SEC-009 renewal is
pending, plus later builds listed separately. No previous approval is carried forward. The PO
decides the renewal. This file and the records only report what the CI logs show.

Each `sec009-record.txt` below was extracted from the full CI job log by
[`sec009-record.py`](sec009-record.py) (`python3 -I sec009-record.py <job-log> <job> <run>
<revision>`). Re-running it on the same log reproduces the file byte for byte. Each record holds the
following, quoted verbatim:

- image identities, with the base pin and base ID;
- the pinned Syft and Grype images, the scanner version and the database build;
- the gate result for every report, with official-image results kept separate;
- every Critical/High finding in the app image with its disposition;
- the Perl `Module::Load` check (section 90);
- the SQLite CLI check (section 90);
- the SQLite library-map check (section 35 and, from `7ff5ac1`, section 38);
- the F-038 finding map for the Perl and SQLite findings in every report.

## Requested digests (tested revision `a1ff461`, push run 50637615877)

| Platform | Job | App image ID | Record |
|---|---|---|---|
| linux/amd64 | 156250341107 | `sha256:9f4504abf4e39763be208768eaff475b1a2d38f05640fb30e2c6b1e451398c86` | [`logs/run-a1ff461-amd64/sec009-record.txt`](logs/run-a1ff461-amd64/sec009-record.txt) |
| linux/arm64 | 156250340930 | `sha256:ae28b2096a0394f29821466559f9a5e909e878cafefcc5d9dc56a2f626a98aa7` | [`logs/run-a1ff461-arm64/sec009-record.txt`](logs/run-a1ff461-arm64/sec009-record.txt) |

Common to both platforms:

- **Build inputs:**
  - base `python:3.14-slim-trixie@sha256:03d49e06b761…ae2e` (image ID amd64 `4b302a36…cb4f`,
    arm64 `a4aa1044…6803`);
  - `libpq5` 17.12-0+deb13u1;
  - Syft `anchore/syft@sha256:e97e20b6…4b2a` and Grype `anchore/grype@sha256:66158370…a1c`;
  - Grype 0.122.1, database built 2026-12-20T06:18:31Z, schema v6.1.11.
- **App gate:** `app-image` and `app-candidate` (with the merged frontend fragment) each have 253
  raw matches (Critical 2, High 79, Medium 86, Low 13, Negligible 73). The result line reads:
  fixable Critical/High 0, without in-scope disposition 0, out of scope 0, stale 0, layer scope
  mismatch 0 (`exit=0`, ok). Both negative controls of the gate fail as required:
  - the lodash control fails on fixable Critical/High 3;
  - the layer-scope control of the production dispositions fails on 6 without in-scope disposition (6 layer scope mismatches).
- **Perl (CVE-2026-151128/151129):**
  - `perl-base` 5.40.1-6+deb13u1 is the only Perl package;
  - no package ships `Module/Load.pm`;
  - it is absent from every `@INC` directory and from the whole file system;
  - `use Module::Load` fails;
  - there are 2 raw match points, both dispositioned `not-applicable`.

  These checks were made on this exact image ID.
- **SQLite CLI (CVE-2026-119586):** the only SQLite package is `libsqlite3-0` 3.46.1-7+deb13u2.
  There is no `sqlite3` shell package and no executable `sqlite3*`. This check was made on this
  exact image ID.
- **SQLite library maps (FTS5 CVE-2026-154739/154740):** no gunicorn process had `libsqlite3` or
  `_sqlite3` mapped (3 processes checked), and the positive control saw the library. **Correction:**
  in these runs the check ran in section 35 against the main installation. At that point the
  installation runs **fixture release f2**: the product image plus a fixture package and settings
  (`deploy/tests/fixtures/app/Dockerfile`). So the runtime observation is on an image derived from
  the requested image, not on the requested image ID itself. Earlier DEV entries called it "the
  running product app", which was inaccurate. Section 38 of the same runs bound a product
  installation to the requested ID (`svc_image app sha256:9f4504ab…` and `…ae28b209…`, running), but
  did not run the map check there.
- **Official images (F-018), reported separately:** the same results on both platforms.

  | Image | Raw matches | Fixable Critical/High | Without in-scope disposition | Out of scope | Gate |
  |---|---|---|---|---|---|
  | PostgreSQL `768da55b…b2a1` | 457 | 40 | 114 | 172 | fails |
  | Caddy `ba5419d5…4ab7` | 69 | 42 | — | — | fails |
  | BusyBox `5b0da975…1028` | 3 | 0 | — | — | passes |

- **Other builds of `a1ff461`** (PR duplicates, not requested): amd64 `db01a253…9f28` and
  `33ca795d…1300`, arm64 `ac7018ea…33ad` and `ee08b51f…20a6`. Their gate results were the same; no
  record is included for them.

## Later builds (tested revision `7ff5ac1`, push run 50646013247): new identities, not the requested digests

The `7ff5ac1` change is test tooling only. The image recipe and inputs are unchanged, but every
build has a new image ID (revision label, timestamps). These IDs need their own determination if
the PO selects them.

| Platform | Job | App image ID | Record |
|---|---|---|---|
| linux/amd64 | 156276659928 | `sha256:2e84b65762d3cc72d95fde552cf1a7219aef19ba4c8a9a04ac48f9ad326b594e` | [`logs/run-7ff5ac1-amd64/sec009-record.txt`](logs/run-7ff5ac1-amd64/sec009-record.txt) |
| linux/arm64 | 156276659616 | `sha256:9bd38dfb0256699b320a56b4ca9537588e25bf5a8d4548eadf59cb55fc814312` | [`logs/run-7ff5ac1-arm64/sec009-record.txt`](logs/run-7ff5ac1-arm64/sec009-record.txt) |

- **Same results as `a1ff461`:**
  - the scanner and database;
  - the 253-match app reports and the app gate (0/0/0/0/0);
  - the Perl and SQLite CLI checks on the exact ID;
  - the finding map;
  - the official-image results.
- **New in this revision:** section 38 binds the product installation to the exact app image ID
  (`svc_image`). It then runs the same SQLite library-map check on that container (`sqlite_maps`,
  labels `fixture=` empty, `version=0.1.0.dev0`), after the container has served the shell,
  metadata and 404 problems: 3 gunicorn processes, none with `libsqlite3` mapped, PASS. Section 35
  now logs the image and `fixture=true version=f2` of its container, so the derived-image scope is
  visible.
- **PR duplicates (not selected):** amd64 `0a9f3a73…7775` and `b736a1f1…d9d8`; arm64
  `2d950744…beba` and `63908d63…c211`. Same results, including the section 38 map check.

## Not verified

- No runtime library-map observation exists for the exact requested IDs `9f4504ab…` and
  `ae28b209…`. Their runtime observation is on the fixture f2 image derived from them; their static
  checks are on the exact ID. An exact-ID runtime observation exists only for the `7ff5ac1` builds.
- The image is not bit-reproducible, so a later build cannot reproduce the requested IDs.
