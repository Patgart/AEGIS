# WP-003 F-039: frontend SBOM component-set verification by identity

Correction under [COORD-20261220-PO-001](../../../project/AGENT_COORDINATION.md#coord-20261220-po-001--wp-003-frontend-sbom-regression-correction).
Tested revision `5a9900705c4dcef29a39874d8e85a8935eddaca468b079e3ebfeab92dee1048d` (branch
`claude/project-thread-phgq1p`). Development candidate on disposable CI and DEV hosts only. This
change touches deployment verification only: no runtime code, routes, contract, Compose policy or
image recipe changed.

## Defect

At `bccdce8`, section 90 of `deploy/tests/run-deployment-tests.sh` ended its candidate-SBOM summary
with `assert len(npm) == 5`. That had two problems:

- A legitimate change in the number of bundled dependencies would fail deployment verification.
- The assertion checked only the count. A substituted component would still pass, as long as the
  fragment verifier had not already caught it.

## Change

- `deploy/release/frontend-sbom.py included <merged.cdx.json> <fragment.cdx.json>` (new; standard
  library only). It reuses the fragment's shape check (`structure`), then requires:
  - every fragment component to be present in the merged SBOM, with the full record unchanged
    (name, version, purl, bom-ref, SHA-512 hash, licence, distribution reference, properties);
  - no `pkg:npm/` component in the merged SBOM that is not in the fragment, and no duplicates;
  - the `aegis-frontend-bundle` component to be present and unchanged;
  - the merged SBOM to record the SHA-256 of this exact fragment file.
- The fragment itself is still proved equal to the image's bundle inventory, notices and the
  reviewed lock by the existing `verify` step, which runs first. So "exact identities" means the
  identities that `verify` derived from the build. No number is fixed anywhere.
- Section 90 changes:
  - The npm summary is now informational only; the `assert` was removed.
  - `included` runs on the real candidate SBOM.
  - New negative controls on the real merged SBOM: one fragment component removed, and one
    substituted (version and purl changed, so the count stays the same). Both must exit 1.
  - `included` runs against the lodash positive-control SBOM and must exit 1 (extra component).
  - The existing scan-policy control (Grype matches plus `check-scan.py` gate failure) is
    unchanged and still runs.
- `deploy/tests/frontend-sbom-test.py` gains 9 cases (28 in all, plus the strict schema case).
  These run in CI with `--validate`:
  - valid sets of **1, 3 and 6** bundled components pass;
  - each of these fails: missing component, same-count substitution, extra npm component, altered
    hash, duplicate, and a fragment digest that was not recorded.

## Results

| Check | amd64 | arm64 |
|---|---|---|
| deploy run [50596281232](https://github.com/Patgart/AEGIS/actions/runs/50596281232) job | 156120939419 | 156120939199 |
| Suite totals | 749 ok, 2 mismatches (`image-db.grype`, `image-proxy.grype`, F-018) | 749 ok, 2 mismatches (same) |
| 90-sbom-and-scan | 67 ok / 2 (F-018) | 67 ok / 2 (F-018) |
| `included` on the candidate SBOM | PASS, 5 components (i18next 27.2.13, react 19.3.1, react-dom 19.3.1, react-i18next 18.0.3, scheduler 0.28.0) | PASS, same 5 |
| Missing / substituted / lodash-extra controls | exit 1, exit 1, exit 1 (expected) | exit 1, exit 1, exit 1 (expected) |
| Lodash scan-policy control | 5 lodash matches, gate exit 1 (expected) | 5 lodash matches, gate exit 1 (expected) |
| Fragment `verify`, strict schema (fragment and merged) | PASS | PASS |
| 38 packaged preview / browser | 100 ok / 43 of 43 | 100 ok / 43 of 43 |
| App image | `sha256:abe2a0b87f250976af72e0ce59a45c45b2a90484360f33e1e9e497db27bb70ae` | `sha256:1ad9c44717420f94d9f89fd6b10b18637d9a0eb00b02630f13fc377fef5f4521` |
| Scanner | Grype 0.122.1, DB built 2026-12-20T06:18:31Z | same |

Other CI runs:

- ci [50596281224](https://github.com/Patgart/AEGIS/actions/runs/50596281224): green. Frontend SBOM
  fixtures 28/28 plus the strict schema case.
- postgres-major-comparison [50596281271](https://github.com/Patgart/AEGIS/actions/runs/50596281271):
  green.
- The pull-request-triggered duplicates of these workflows ran on the same SHA.

Locally in the DEV container:

- Fixtures pass 29/29 with `--validate`.
- ruff and format checks are clean.
- ShellCheck at `-S warning` shows the same 9 pre-existing warnings as at `bccdce8`, none new.
- The section 90 F-039 steps were also replayed by hand against a fragment generated from the
  locally built bundle, with the same results as CI.

## Image digests and applicability

**Why the digests changed.** The app image digests differ from the ones the PO reviewed
(`0657c496…957f`, `4c4784d4…0ecf`) for two reasons:

- the `org.opencontainers.image.revision` label carries the tested commit;
- file timestamps in the copied layers changed.

The image recipe, the Debian updates list and every input file are unchanged.

**What stayed the same.** Comparing the extracted logs of this run with those of `bccdce8`:

- the Syft package table is identical on both architectures;
- the raw app match list is identical (253 matches; 2 Critical, 79 High);
- the candidate report also has 253 matches, and there are no npm matches.

One thing differs: the new Grype database now gives the fix state of the libsqlite3-0 findings as
`wont-fix` instead of `not-fixed`.

**Size.** The reported image size is unchanged on arm64. On amd64 it is 849,051 bytes larger
(184,458,401 bytes against 183,609,350), with the identical package inventory. DEV has not
established the cause.

**Runtime applicability.** The checks were rerun in this same run, and the finding map is in
`90-sbom-and-scan.finding-map.excerpt.log`:

- the Perl `Module::Load` module is absent;
- there is no `sqlite3` shell;
- the running app does not map libsqlite3 (section 35).

**Request.** The PO renewed the five determinations only for the previous digests. DEV therefore
asks the PO to renew them, under SEC-009, for the two digests above. No disposition file changed.

## Logs

`logs/run-5a99007-{amd64,arm64}/`: sections 10, 20, 25, 35, 37, 38 and 65, the suite summary, the
90 app-image excerpt (which includes the F-039 steps and the full Syft table) and the 90
finding-map excerpt. The only credentials in the logs are synthetic test values.

## Not run or skipped

- Production deployment, publishing and merge (all excluded).
- Windows and macOS hosts.
- A local Grype scan: the scanner database host is blocked in the DEV container, so CI ran it.
