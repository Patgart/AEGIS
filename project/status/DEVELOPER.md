# AEGIS — Developer Status

> Current-state snapshot, not an assignment, approval record or historical log. Maintained exclusively by the Developer (DEV). Reconcile against the actual repository and authoritative project records at the start of every session.

## Current state

| Field | Value |
|---|---|
| Role | Developer (DEV) |
| Team | One Product Owner (PO), one DEV, human project owner |
| Last updated (UTC) | 2026-12-19T19:01:09Z |
| Current milestone | v0.1 — Platform Foundation (planned) |
| Primary work package | WP-003 — Application shell, API and internationalisation (branch-local development candidate under COORD-20261219-PO-002 / DEC-059). WP-075 carries F-018 (gates v1.0 only). WP-001 Accepted at `75b44e1dd490` (PO-007). |
| Current state | PO-004 (2026-12-19, `feef3ad`) reviewed DEV-032: route/option C wiring consistent, Changes Requested for F-037 (bundled npm components missing from the scanned SBOM) and F-038 (exact-digest Perl/SQLite evidence). Submitted as COORD-20261219-DEV-033: CycloneDX fragment of the bundled packages shipped at `/app/frontend.cdx.json`, merged into the app SBOM and gated in section 90; per-finding map and digests. Evidence: `docs/architecture/wp-003-evidence/supply-chain-corrections.md`. |
| Authorised scope | PO-004 2026-12-19: WP-003 supply-chain corrections on the branch-local candidate (disposable local/CI hosts). Excluded: scan bypass, new mandatory service, risk exceptions, merge, publishing, production deployment, protected APIs and dependent work packages. |
| Repository branch / PR | Branch `claude/project-thread-phgq1p` (SHA-256 object format). Implementation [PR #3](https://github.com/Patgart/AEGIS/pull/3) (review vehicle, base `codex/wp-001-discovery-review` at `1b511aea84b4`). Discovery record [PR #2](https://github.com/Patgart/AEGIS/pull/2) stays open. |
| Working-tree status at session start | Branch at `5d1a021` (DEV-032); PO commit `feef3ad` (PO-004, branched from `f467d3a`) merged as `1157da3` (non-fast-forward, queue-row conflict only). `project/prompts/DEV_CONTINUATION.md` is still absent from every remote branch; DEV worked from AGENTS.md and PO-004. |
| Last implementation / tested revision | `bccdce8f1adb` (F-037/F-038). ci 50523520717 green; PG19 50523520599 green; deploy 50523520721: 745 ok per architecture (90 63/2, 38 100/0, browser 43/43), only the two F-018 gates fail. App images amd64 `sha256:0657c496…957f`, arm64 `sha256:4c4784d4…0ecf`. |
| Current objective | PO review of DEV-033 (F-037, F-038, SEC-009 for the new digests); WP-075 official-image recheck 2026-12-23 05:17 UTC |
| Review status | WP-001 Accepted. WP-002 Blocked (F-018). WP-003 In Progress; metadata slice accepted (PO-006); image corrections accepted (PO-009); pager accepted (PO-010); boundary corrections accepted (PO-011); packaged preview reviewed (PO-001); F-035 closed (PO-002, F-036 raised); preview accepted and F-036 closed (PO-001, 2026-12-19); F-018 moved to WP-075, v1.0 gate (PO-002/003); DEV-032 Changes Requested (PO-004: F-037, F-038); DEV-033 submitted, not reviewed. |
| Release readiness | Not assessed; no release accepted |

## Completed this session (with evidence)

- Earlier sessions: discovery (DEV-001/002), corrections (DEV-003). See COORD history.
- Acknowledged COORD-20261214-PO-004.
- **F-006.** Guarded `replay.sh` and added `replay-guard-test.sh`. The first test run caught a `//root` path defect, which was fixed; the second run passed all checks. Logs are in `docs/architecture/wp-001-evidence/logs/f006-guard-test/`.
- **Scaffold.** Non-deployable `backend/` scaffold: Python 3.14, Django 6.1.4, hashed `uv.lock`, fail-closed settings, 6 smoke tests, AGPL-3.0-only metadata and SPDX headers.
- **CI and docs.** CI with `contents: read` and the pinned SHA-256-capable checkout, covering lock checks, lint, types, tests, pip-audit, the CycloneDX SBOM artifact and gitleaks. Added Dependabot, `.gitattributes`, `.gitignore`, the README licence notice and `docs/development.md`.
- **CI runs.** Green on `faa1648`; deliberate red on `7cef646`, then reverted.
- **F-007.** Corrected the PR #2 summary.
- **Evidence.** `docs/architecture/wp-001-bootstrap-evidence/`.
- **F-008 (PO-005).** Acknowledged PO-005. `replay.sh` now refuses (exit 64) before any side effect if a prerequisite fails or any Docker inventory command fails. Every Compose call passes `-p "$PROJECT"`.
  - New `replay-preflight-test.sh` (Docker test double, no daemon): 8 of 8 cases PASS. The same test failed open against `1b219bb`.
  - Decoy guard test rerun: 15 of 15 checks PASS. shellcheck PASS.
  - Logs are in `docs/architecture/wp-001-evidence/logs/f008-preflight-test/`.
- **F-009 (PO-006).** Acknowledged PO-006. The runner now generates a non-reusable project name per run and cannot be given one: `AEGIS_PROBE_PROJECT` and `COMPOSE_PROJECT_NAME` are refused. The preflight checks moved to `replay-lib.sh`.
  - Test-double suite: 12 of 12 PASS. 10 invocations, 2 of them concurrent, got distinct namespaces.
  - Decoy guard test: 17 of 17 PASS. shellcheck PASS.
  - Against `9e70fc2`, two concurrent runs shared `aegisprobe-shared`, which demonstrates the defect.
  - Logs are in `logs/f009-namespace-test/`.

- **WP-002 design (PO-007).** Acknowledged PO-007. Built a disposable deployment probe (synthetic app image, PostgreSQL 18.7, locked migration job, Caddy custom/internal/ACME-config, existing-proxy mode) and ran it from a clean checkout at `41f7876`. All runnable sections PASS. Findings and gaps are recorded.
  - Wrote the WP-002 design, draft ADR-005 and ADR-033, the evidence README and the main-target integration proposal.
  - Submitted DEV-007.
- **WP-002 corrections (PO-008).** Acknowledged PO-008 and PO-009. Revised the probe and design (r2):
  - F-010: bootstrap, migrator and runtime principals; privilege matrices (24 items each) PASS; app `migrate` denied; bootstrap TCP login rejected.
  - F-011: release manifests, known-state record, release gate; partial and non-atomic failures with resume and verified fresh restore PASS.
  - F-012: relay mode with operator-proxy mTLS through a real nginx; header sanitisation and denial cases PASS; app egress denied in every mode; ACME issuance from a local ACME CA fixture PASS.
  - F-013: pure psycopg with Debian `libpq5` 17.12-0+deb13u1, explicit file list, Syft SBOM, Grype (0 Critical, 64 High, none fixable).
  - Added the discovery-only workflow `wp002-deployment-probe.yml`; recorded run 49335905447 on amd64 and arm64, all 174 checked steps matched.
  - Revised ADR-005 and ADR-033 (PO sections unchanged); submitted DEV-008.
- **F-014 recovery contract (PO-010).** Acknowledged PO-010. Revised the probe and design section 5 (r3):
  - Maintenance invariant; installer-owned `aegis_ops` schema; migration integrity hashes; update record bound to installation, database name and OID, update, artifacts, migration integrity and backup.
  - Gate validates the binding first (`STOP_UNVERIFIED`), then classifies; data changes now require restore; recovery gate on the restored database before cutover.
  - Recorded run 49346505621 at `71a811c`, amd64 and arm64: all 192 checked steps matched. Atomic, partial and non-atomic tests preserved; stale, foreign, wrong-database, tampered, wrong-artifact, unattested, modified-restore and corrupted-backup cases refused.
  - Revised ADR-033 decisions 8–11 (PO section unchanged); submitted DEV-009.
- **WP-002 implementation (PO-011).** Acknowledged PO-011. Implemented backend operations (readiness, locked migrations with integrity hashes, release gate, role checks), the system-libpq image, the Compose bundle with three database principals and both proxy modes, and the `aegisctl` installer (signed releases, serialized update, bound evidence, resolve, verified recovery). Added the deployment regression suite, `deploy.yml` (amd64, arm64), deploy lint, operator and security docs, inventory and scan dispositions; removed the discovery workflow. First CI run at `6a2ef1a` failed (lint path; IPv6 route check; dispositions missing); fixed at `bde1934`, all runs green. Submitted DEV-010.
- **WP-002 corrections (PO-012).** Acknowledged PO-012. F-015: journaled idempotent finalization, `resolve` reconciliation for every step, fresh recovery attempt databases, kill tests around each finalization step for all three outcomes. F-016: staged root-only release copies verified before load/extract, signed image ids, artifact binding for both roles in update/resolve/recover and the gate. F-017: SBOM and scan per image digest and architecture for all four images, dispositions scoped by version, artifact and platform, 92 new DEV dispositions. Fixable findings in `postgres:18-trixie` (70) and `caddy:2` (24) escalated. Submitted DEV-011.
- **WP-002 corrections (PO-013).** Acknowledged PO-013.
  - F-015: fail-closed writer quiescence (containers listed again, stale sessions terminated, reconnecting writers stop with the journal kept); finalization uses the database pin of the selected release. Tests: section 40 (foreign writer) and the new section 68 (`fdbpin`).
  - F-017: layer-scoped app dispositions, checked against the base SBOM.
  - F-018: no patched official image exists. A disposable derived-image study resolves 70 of 70 and 24 of 24 fixable findings. Submitted DEV-012.
- **WP-002 image remediation candidates (PO-014, DEC-054).** Acknowledged PO-014.
  - Pinned PostgreSQL candidate (snapshot-pinned glibc and OpenSSL updates, gosu removed) and Caddy candidate (locked Go module graph, pinned Alpine packages, licence notices, source archive), with per-architecture provenance.
  - Candidate suite mode: official-to-candidate upgrade, restore, rollback to the official image, storage, collation and amcheck checks, TLS modes with the candidate, gosu check, candidate scans and scope refusals. 92 candidate-scoped dispositions.
  - Adoption proposal `docs/architecture/WP-002-image-remediation-proposal.md`. Submitted DEV-013.
- **WP-002 signed multi-image candidate (PO-001, PO-002, DEC-055, DEC-056).** Acknowledged PO-001.
  - Release format `aegis-release/2` in `build-release.sh` and `aegisctl` (every archive verified before any load); format 1 unchanged for the product, now requiring digest pins.
  - Suite: official-origin restore under the candidate (66), offline install with nine pre-load refusals on an image-less runner without registry (95), libxml2 and go-jose reachability checks, Caddy default behaviour, scan of the exact signed archive; `expect_in_log` self-match defect fixed.
  - Caddy candidate from the verbatim upstream entry point, latest x/net and compress, build info compared with the official binary, source archive rebuilt offline and byte-compared; `provenance.json`; GPL/LGPL source inventory; BusyBox re-pinned; PostgreSQL 19 decision prepared. Submitted DEV-014.
- **WP-002 app-only release with official images by digest (PO-001 2026-12-16, DEC-057).** Acknowledged PO-001.
  - `aegis-release/1` only: the signed release carries the AEGIS app image archive and configuration; format 2, `deploy/candidates/` and `image-candidate.yml` removed.
  - Compose pins `docker.io/library/{postgres,caddy,busybox}:<tag>@sha256:<digest>` with `pull_policy: never`; `aegisctl` refuses unqualified, unpinned, extra or unknown image lines, inspects each pin by digest, pulls it if absent and refuses (exit 5) when the pull fails or the platform differs; the resolved pins are recorded in `local.json` per release.
  - Suite: app-only package checks (10), ten signed-bundle refusals including an absent digest (15), clean host with all images removed pulling the pins by digest plus refusal when Docker Hub is unreachable (95), scans of the three pins by full reference (90).
  - Official-image survey (`deploy/security/survey-official-images.sh`, `official-images.yml`) over 18-/19- trixie/bookworm/alpine, Caddy 2/2-alpine, BusyBox 1.37/1.38. Bounded PostgreSQL 19 comparison workflow.
  - App image takes the Debian shadow security update (`login.defs`, `passwd` 1:4.17.5-0+deb13u1); 13 new DEV dispositions (12 krb5 via libpq5, 1 sqlite) for the refreshed Grype DB. Submitted DEV-015.
- **WP-002 Compose pulls (PO-002 2026-12-16, F-021).** Acknowledged PO-002.
  - `aegisctl` retrieves missing official pins with `docker compose pull --quiet --policy missing <services>` from the verified bundle, as a preflight before any change; no standalone `docker pull`; `pull_policy: never` still governs activation.
  - Suite: every docker call traced; Compose-pull refusals for absent and wrong digests (15); recover refused before any restore with a pin missing and no registry (65); clean-host Compose pulls, cache-only restart without pulls, update refused with containers, installation, databases and selection unchanged, start refused with no container (95); index and platform manifest digests recorded; SQLite shell absence checked on the shipping app image (90).
  - F-018 survey refreshed: unchanged. Submitted DEV-016.
- **WP-002 resolve preflight (PO-003 2026-12-16, F-022).** Acknowledged PO-003.
  - `resolve` checks the releases its journal phase needs (previous only, or both bound to the record) before quiescence or any database service change.
  - Section 69: interrupted update at `migrating`; refusals for a missing target-only pin and a missing shared pin with only read-only calls and unchanged journal, selection and containers; resume after the registry returns.
  - Compact evidence logs for both architectures in `docs/architecture/wp-002-evidence/logs/run-124e3c8-*`; scanner database timestamp recorded. Submitted DEV-017.
- **WP-003 isolated slice (PO-005, DEC-058).** Acknowledged PO-004 and PO-005.
  - Built the `frontend/` shell: navigation, English-first i18next resources with pseudo-locale coverage tests, and system/light/dark appearance with local persistence and a CSP-safe pre-paint script. Synthetic fixture only.
  - Proposed the API v1 contract (`backend/contracts/openapi/aegis-api-v1.yaml`) with machine-checked conventions and mutation tests. No endpoint is served.
  - Wrote ADR-004 and ADR-014 (Proposed), the WP-003 design note and local browser evidence. Added the CI frontend job and Dependabot npm. Submitted DEV-018.
- **WP-003 contract revision 2 (PO-006).** Acknowledged PO-006. 401 challenge and strict Django CSRF origin rule (F-023); open responses, strict requests, `is_terminal`, cursor expiry and tie-breaker, cancellation and idempotency semantics (F-024); contract digest as lock candidate; DEC-029 reconciliation; disposable DRF/drf-spectacular probe on Django 6.1 (13/13, in CI). Submitted DEV-019.
- **WP-003 contract revision 3 (PO-001 2026-12-17).** Acknowledged PO-001. Authorisation before idempotency lookup with per-principal keys, target binding, 202-only storage, atomic reservation and ten scenarios (F-025); live keyset pagination semantics (F-026); executable reference models with 29 fixtures; follow-on slice proposal. Submitted DEV-020.
- **WP-003 contract revision 4 and API foundation (PO-002 2026-12-17).** Acknowledged PO-002. Bounded same-key and same-job contention with replay after commit, first use after rollback and retryable 409 with `Retry-After` (F-027); PostgreSQL reference and 29 two-connection tests in the CI job `backend-postgres` (official PostgreSQL 18.7 image); isolated API foundation on DRF with problem responses, strict query parsing, meta and schema parity (43 tests); DRF/drf-spectacular adoption proposal. Submitted DEV-021.
- **WP-003 contract revision 5 and F-028 (PO-003 2026-12-17).** Acknowledged PO-003. One deadline of 2 s for all waits with non-blocking advisory key lock and `SKIP LOCKED` job lock, polled at most 50 ms apart; other failures are errors, not contention (F-027); 7 new PostgreSQL tests, 36/36 on 18.7. Runtime closure Django + DRF only; schema declarations moved to `schema_tools/` and the `schema` group; runtime-only smoke in a separate environment; notices file; closures and audits recorded (F-028). Submitted DEV-022.
- **WP-003 public metadata slice (PO-004 2026-12-17).** Acknowledged PO-004. Moved the foundation into `backend/src/aegis/api/` on the production settings and middleware (request IDs on every response, `REST_FRAMEWORK`, per-client meta rate limit); DRF in the runtime lock, drf-spectacular in the dev group; `apidev/` development/CI URL configuration, schema declarations, runtime-only smoke with gunicorn, closures and notices; removed `backend/api_foundation/`. Submitted DEV-023.
- **WP-003 F-030 (PO-005 2026-12-17).** Acknowledged PO-005. Query error pointers escape the decoded name as one RFC 6901 token in URI fragment form; 32 parser and HTTP regression tests; ADR-014 records the best-effort throttle and the checks before default route registration. Submitted DEV-024.
- **WP-003 pre-registration evidence (PO-006 2026-12-17).** Acknowledged PO-006. Deployment-suite section `37-api-preview` with a test-only overlay, preview URL configuration and HTTPS client; measured `getApiMeta` identities, buckets, two-worker limits, `Retry-After`, health and TLS in integrated and relay mode, and the runtime-only smoke check inside the built image (amd64, arm64). Recorded packaged-integration prerequisites P1–P4 and throttle options A–D. Two DEV dispositions for new Critical perl-base findings in the app image (Module::Load not installed). Submitted DEV-025.
- **App-image corrections (PO-007 2026-12-17).** Acknowledged PO-007 and PO-008. F-031: `/app/THIRD-PARTY-NOTICES.txt` in the image, checked for path, mode, digest and licence match from the image's own copy. F-032: `--no-control-socket`; clean two-worker startup asserted. Built-image Perl Module::Load evidence in section 90. Submitted DEV-026.
- **Isolated API foundation (PO-009 2026-12-17).** Acknowledged PO-009. Signed live-keyset pager with `Link` and boundary components (401 challenge, CSRF/Origin/Referer + Fetch Metadata before permission, `no-store`), shipped unregistered; disposable fixtures under `/__test__/boundary/`; 218 new tests (reference pager as oracle, CSRF enforced). Submitted DEV-027.
- **Boundary corrections (PO-010 2026-12-17).** Acknowledged PO-010. F-033: `X-CSRFToken` is the only token source; non-empty non-JSON bodies are 415 after CSRF and before permission. F-034: CSRF rejections log only a fixed reason code and the request ID. 29 regressions. Submitted DEV-028.
- **Packaged preview (PO-011 2026-12-18).** Acknowledged PO-011. `aegis.web.shell` (strict CSP, immutable hashed assets, navigation fallback that leaves API, asset, health and fixture paths alone) and `aegis.api.meta_policy` (option C by `AEGIS_PROXY_MODE`; invalid refuses start-up), both unregistered. Disposable candidate = app image + `frontend/dist`; suite section 38 with exact image scope, notices and inventory, HTTP and browser checks through Caddy and the relay, mode matrix with 429. 112 new unit tests. Evidence `docs/architecture/wp-003-evidence/packaged-preview.md`. Submitted DEV-029.
- **F-035 browser isolation (PO-001 2026-12-18).** Acknowledged PO-001. Pinned Chrome Headless Shell 161.0.8219.4 by archive SHA-256 (`deploy/tests/browser/chromium.lock`, cross-checked against Playwright's CDN copy), staged root-owned and read-only by `stage-browser.sh` with a manifest; section 38 runs the browser script as `aegis-browser` via `setpriv` (no groups, capabilities or new privileges, no Docker access) with `chromiumSandbox: true` (AppArmor userns profile for that binary on Ubuntu runners); suite work/log directories 0700. Browser checks 43/43 on both architectures. Submitted DEV-030.
- **F-036 screenshot handoff (PO-002 2026-12-18).** Acknowledged PO-002. `shots-send.py` (browser account, no link following, bounded) streams the screenshots; `shots-receive.py` (suite, stdin only) admits exactly the expected bounded PNGs into a new directory or nothing; 29 synthetic refusal fixtures. Verification found the browser account on UID 999 shared with PostgreSQL containers (now fixed UID 61999 plus exclusivity check) and two new High SQLite FTS5 findings (runtime check, DEV dispositions). Submitted DEV-031.
- **WP-003 default-route candidate (PO-002, 2026-12-19, DEV-032).** Meta and shell registered in `aegis.urls`; frontend in the app image; option C from the installation proxy mode via Compose; suite 20/25/37/38/65/90 and the PG19 workflow updated; candidate image removed. Tested `d584e91`: 725 ok per architecture, only the F-018 gates fail. Evidence `docs/architecture/wp-003-evidence/default-route-candidate.md`.
- **WP-003 supply-chain corrections (PO-004, DEV-033).** Frontend CycloneDX fragment (lock-reconciled, shipped, merged and gated in section 90, negative and positive controls, 19 fixtures + schema in CI); per-finding Perl/SQLite map and digests. Tested `bccdce8`: 745 ok per architecture, only F-018 gates fail. Evidence `docs/architecture/wp-003-evidence/supply-chain-corrections.md`.

## Coordination queue

| Direction | IDs | State |
|---|---|---|
| Incoming (PO → DEV) | COORD-20261214-PO-004–014, COORD-20261215-PO-001/002, COORD-20261216-PO-001–006, COORD-20261217-PO-001–011, COORD-20261218-PO-001/002 | PO-002 answered in DEV-031; F-018 survey due 2026-12-23 05:17 UTC |
| Outgoing (DEV → PO) | COORD-20261214-DEV-004–013, COORD-20261215-DEV-014, COORD-20261216-DEV-015–018, COORD-20261217-DEV-019–028 (reviewed by PO), COORD-20261218-DEV-029/030 (reviewed by PO), COORD-20261219-DEV-031 | DEV-031 open; awaiting PO review |

## Required approvals and decisions

| Reference | Outstanding action | Authority |
|---|---|---|
| WP-003 / DEV-031 | Review the F-036 correction and decide closure; review the UID 999 disclosure for the F-035 evidence; decide the two SQLite FTS5 dispositions and the Perl/SQLite carry-forward for the new app digests (`bccfda10…`, `71f555b9…`) | PO (SEC-009) |
| WP-002 / F-018 | Manual dual-architecture survey on 2026-12-23 05:17 UTC; re-pin only passing official digests | DEV runs; PO reviews; human owner for production dependency decisions |
| Main-target integration | Squash candidate (tree `5cdd08415821`) computed locally; needs an authorised branch and merge authorisation | PO / human owner |
| DEC-027 deferred items | D-03/D-08 (WP-003, proposed in ADR-014/ADR-004), D-04/D-05/D-07 (WP-002), D-06 (WP-008/015) | PO |

## Verification summary

| Area | Status | Evidence |
|---|---|---|
| Clean-checkout install, lock checks, ruff, mypy, pytest (6), pip-audit, SBOM, gitleaks at `faa1648` | PASS | `docs/architecture/wp-001-bootstrap-evidence/clean-checkout-faa1648.log` |
| GitHub Actions green on `faa1648` (push, pull_request) | PASS | Runs 49283197473, 49283198775 |
| Evidenced CI failure path at `7cef646` | FAIL as intended, then reverted | Runs 49283379106, 49283387553 |
| CI token permissions / SHA-256 checkout | PASS (`Contents: read`; `object-format: sha256`) | `ci-green-faa1648-push-backend.log` |
| F-006 refusal test | PASS (first run FAIL, defect fixed); rerun on F-008 runner 15/15 PASS | `logs/f006-guard-test/`, `logs/f008-preflight-test/guard-test-real-docker.log` |
| F-008 inventory/prerequisite failure refusal (test double) | PASS 8/8, no side effects; FAIL (fail-open) against `1b219bb` as expected | `logs/f008-preflight-test/` |
| shellcheck 0.11.0 on replay scripts | PASS | DEV-005, DEV-006 |
| F-009 namespace isolation (test double: override refused, 10 distinct namespaces, scoped teardown) | PASS 12/12; shared namespace reproduced on `9e70fc2` | `logs/f009-namespace-test/` |
| Decoy guard test on F-009 runner (real Docker) | PASS 17/17 | `logs/f009-namespace-test/guard-test-real-docker.log` |
| Green CI on the submitted head | `1b219bb` green (runs 49284036102, 49284045703, 49284046145); DEV-005 head recorded on PR #3 after push | PR #3 comments |
| Full guarded probe replay | NOT RUN (not required; guard tested in isolation) | — |
| Windows checkout of new files, ARM64 | NOT RUN | — |
| Frontend checks, image scan/SBOM, DB tests, migrations, signing | NOT APPLICABLE at WP-001 | `docs/development.md` |
| Discovery evidence (earlier sessions) | As recorded in DEV-003 | `docs/architecture/wp-001-evidence/` |
| WP-002 probe at `41f7876` (amd64/IPv4, r1) | Reviewed in PO-008 | `docs/architecture/wp-002-evidence/logs/run-41f7876/` |
| WP-002 probe r3 at `71a811c` (GitHub amd64 and arm64, IPv4) | PASS: all 192 checked steps per architecture, including bound gate decisions, evidence refusals and recovery gated before cutover. NOT RUN: as r2 | `docs/architecture/wp-002-evidence/logs/run-71a811c-*/`, run 49346505621 |
| WP-002 probe r2 at `9d8dfd0` (GitHub amd64 and arm64, IPv4) | Reviewed in PO-010. PASS: all 174 checked steps per architecture (principals, gate and recovery, relay and nginx, egress, local ACME issuance, system libpq, SBOM, scan with loaded DB). NOT RUN: IPv6, public ACME, relay client-address propagation, proxy host-firewall egress | `docs/architecture/wp-002-evidence/logs/run-9d8dfd0-*/`, run 49335905447 |
| WP-002 implementation at `bde1934` (GitHub amd64 and arm64, system libpq, IPv6, scan) | PASS: 234/234 checked steps per architecture; ci green. Earlier FAIL at `6a2ef1a` disclosed in DEV-010. NOT RUN: public ACME, relay client-address propagation, host egress firewall, rootless, sizing, Python 3.9/3.10 hosts, Windows | Runs 49363309101, 49363309074; DEV-010 |
| WP-002 corrections at `00f9c06` (GitHub amd64 and arm64, system libpq, IPv6, scan) | 311 matched per architecture; FAIL on 2 steps: PostgreSQL and Caddy scan gates (fixable upstream findings, escalated). Test defect at `ce8f27b` disclosed in DEV-011. ci green | Runs 49391206038, 49391205945; DEV-011 |
| WP-002 PO-013 corrections at `7fc8cb8` (GitHub amd64 and arm64) | 341 steps matched per architecture. FAIL on 2 steps, the official PostgreSQL and Caddy scan gates (F-018). ci green. Derived-image study: 0 fixable Critical/High and smoke tests pass on both architectures; its comparison step failed on re-versioned glibc CVEs, a script defect fixed in `70110c5` | Runs 49403947830, 49403947845, 49403948028; DEV-012 |
| WP-002 image remediation candidates at `1ab6570` (GitHub amd64 and arm64, candidate mode, system libpq, IPv6, scans) | PASS 414/414 per architecture: official-to-candidate upgrade, restore, rollback and forward, storage/collation/amcheck, all TLS modes with the Caddy candidate, gosu fail-closed, candidate scans 0 fixable and 0 undisposed, scope refusals. Product deploy still fails the two official-image gates (bundle unchanged). ci green. Provenance text has two formatting defects (disclosed) | Runs 49419073202, 49419072937, 49419073019; DEV-013 |
| WP-002 signed multi-image candidate at `c7f7b60` (GitHub amd64 and arm64, candidate mode, system libpq, IPv6, scans) | PASS 515/515 per architecture: format-2 fixtures, official-origin restore under the candidate, offline install with 0 images and no registry, 9 pre-load refusals, exact-archive scans 0 fixable/0 undisposed/0 stale, Caddy build-info and offline source rebuild. Product deploy 405 matched, FAIL only the two official-image gates. At `5691acc` 5 candidate steps per architecture failed on two test-wiring defects, fixed in `c7f7b60` | Runs 49497126736, 49497126366, 49492683817; DEV-014 |
| WP-002 app-only release at `bbc1817` (GitHub amd64 and arm64, system libpq, IPv6, scans) | 477 matched per architecture: app-only package, 10 bundle refusals, clean-host pull by digest and unreachable-registry refusal (section 95, 25/25), both HTTPS modes, least privilege, update and recovery with the pinned official images; app gate 0 fixable/0 undisposed; BusyBox gate PASS. FAIL on 2 steps: PostgreSQL `768da55b…` (40 fixable, 104 undisposed) and Caddy `ba5419d5…` (30 fixable) gates. Earlier defects at `346fe77` and `597c998` disclosed in DEV-015. PostgreSQL 19 comparison 174/174. ci green | Runs 49830307025, 49830306683, 49830306744, 49830306866; DEV-015 |
| WP-002 Compose pulls at `222913a` (GitHub amd64 and arm64, system libpq, IPv6, scans) | 521 matched per architecture: traced Compose-only pulls, absent and wrong digest refusals, recover and update preflight with selection, containers and database unchanged, clean host and cache-only restart, platform manifest digests, SQLite shell absent. FAIL on 2 steps: PostgreSQL `768da55b…` and Caddy `ba5419d5…` gates. A test-step defect at `e5bf18e` disclosed in DEV-016. ci and PostgreSQL 19 comparison green | Runs 49845554332, 49845554177, 49845554150, 49841603047; DEV-016 |
| WP-002 resolve preflight at `124e3c8` (GitHub amd64 and arm64, system libpq, IPv6, scans) | 548 matched per architecture: section 69 27/27 (resolve refused for a missing target-only pin and a missing shared pin, read-only calls only, journal, selection and containers unchanged, resume). FAIL on 2 steps: PostgreSQL `768da55b…` and Caddy `ba5419d5…` gates. amd64 attempt 1 rate-limited by Docker Hub (failed closed), re-run once; a test defect at `f19bddf` disclosed in DEV-017. ci and PostgreSQL 19 comparison green | Runs 49861986940, 49861986707, 49861986753; `docs/architecture/wp-002-evidence/logs/run-124e3c8-*`; DEV-017 |
| WP-003 shell and contract at `1f08bec` | PASS: ci green (frontend job: Node SHA-256, npm ci, audit signatures 219 verified, audit 0, lint, typecheck, Vitest 35/35, build checks with 5 MIT bundled packages; backend pytest 57 incl. 18 contract cases, pip-audit clean); local Chromium smoke 13/13 under strict CSP. NOT RUN: runtime API permission tests (no endpoints), CI browser tests, image integration | Runs 49875340000, 49875356879; `docs/architecture/wp-003-evidence/`; DEV-018 |
| WP-003 contract rev. 2 at `727f258` | PASS: ci 49945093876 green; pytest 74 (35 contract cases incl. 23 mutation tests, old-client decoding, replay identity, digest); DRF probe 13/13 (401 challenge, 6 csrf-failed cases with Django reasons, 2 accepted, OpenAPI 3.1 generation). NOT RUN: runtime permission tests, Fetch Metadata middleware, drift test (need implementation) | DEV-019; `docs/architecture/wp-003-evidence/drf-probe/probe-run.log` |
| WP-003 contract rev. 3 at `0a6be6a` | PASS: ci 49952471090 green; pytest 112 (32 mutation tests; 10 contract replay scenarios and 19 more replay/paging fixtures against reference models); DRF probe 13/13. NOT RUN: runtime HTTP/concurrency/permission tests (no served routes) | DEV-020 |
| WP-003 contract rev. 4 and API foundation at `0d1f1cb` | PASS: ci 49956418377 green; pytest 132 + 1 skipped (40 mutation tests, 16 contract scenarios in the reference model); PostgreSQL 18.7 `768da55b…` 29/29 (contention, rollback, isolation, retention, denial equivalence); API foundation 43 (problems, strict query, meta, parity, isolation, licences); pip-audit clean. NOT RUN: HTTP concurrency tests (no product routes), arm64 for the PostgreSQL job | DEV-021; `docs/architecture/wp-003-evidence/pg-contention-ci.md` |
| WP-003 contract rev. 5 and F-028 at `8362ed6` | PASS: ci 49959335918 green; pytest 135 + 1 skipped (42 mutation tests, 17 contract scenarios); PostgreSQL 18.7 `768da55b…` 36/36 (shared deadline for key and job, successive holders, past-deadline free lock, unrelated failures and safety net as errors); foundation runtime-only smoke 20 PASS (exact runtime closure, no generator installed or imported, meta 200), `tests/` 42, `schema_tests/` 5, pip-audit clean (runtime, schema, all). NOT RUN: HTTP/session runtime, arm64 for Python jobs | DEV-022; `docs/architecture/wp-003-evidence/` |
| WP-003 public metadata slice at `621d5cf` | PASS: ci 49994570053 green; pytest 199 + 1 skipped (58 API tests), schema parity 5, runtime-only smoke 38 PASS (exact closure, no generator, gunicorn, meta, problems, 429, gated URLs, health), pip-audit clean; deploy 49994570045 548 matched per architecture (only F-018 gates fail). NOT RUN: production registration, Windows/macOS, smoke on arm64 | DEV-023; `docs/architecture/wp-003-evidence/api-meta-slice.md` |
| WP-003 F-030 correction at `60713ca` | PASS: ci 50003883997 green; pytest 231 + 1 skipped (32 pointer cases: formatter, parser, HTTP with literal and encoded slash, tilde, percent, non-ASCII and ordinary names), schema parity 5, runtime-only smoke, pip-audit clean. NOT RUN: deployment suite at this revision (cancelled by the handoff push; no deploy-relevant change) | DEV-024 |
| WP-003 pre-registration (section 37) at `5da001a` and `dd294b2` (GitHub amd64 and arm64, system libpq) | PASS: section 37 58 matched, 0 mismatched per architecture in deploy 50030229073 and 50034221719; at `dd294b2` 590 matched per architecture, only the two F-018 gates fail. ci 50034221559 green (pytest 231 + 1 skipped, schema 5, smoke, audits, PostgreSQL 36) | DEV-025 |
| WP-003 boundary corrections F-033/F-034 at `547f6b3` (local and GitHub amd64/arm64) | PASS: pytest 478 + 1 skipped (29 new boundary regressions, 22 of them fail on `be620f7`), schema parity 5, runtime smoke; deploy 618 ok per architecture, only the two F-018 gates fail; ci 50104537236 green | DEV-028 |
| WP-003 packaged frontend/API preview at `ff555e2` (local and GitHub amd64/arm64) | PASS: pytest 590 + 1 skipped (112 new), runtime smoke; deploy 690 ok per architecture, section 38 72/0, browser checks 36/36 (Chromium 161), only the two F-018 gates fail; ci 50230633754 green | DEV-029 |
| WP-003 F-036 screenshot handoff at `a1ba543` (local and GitHub amd64/arm64) | PASS: handoff admitted 3 screenshots, fixtures 29/29 (28/28 in ci), browser 43/43 as uid 61999 with an exclusive-UID check, section 35 SQLite not loaded (with control), section 38 87/0; deploy 706 ok per architecture, only the two F-018 gates fail; ci 50491594232 green. At `d07ab86`: UID clash and two new SQLite findings (disclosed, fixed) | DEV-031 |
| WP-003 F-035 browser isolation at `20aaa60` (local and GitHub amd64/arm64) | PASS: browser 43/43 per architecture as unprivileged `aegis-browser` (uid 999, no capabilities, no_new_privs, no Docker access), pinned archive and executable hashes, sandbox on (renderer seccomp 2, own user namespace); section 38 80/0; deploy 698 ok per architecture, only the two F-018 gates fail; ci 50242505911 green | DEV-030 |
| WP-003 isolated API foundation at `be620f7` (local and GitHub amd64/arm64) | PASS: pytest 449 + 1 skipped (pager vs reference model, boundary with CSRF enforced), schema parity 5, runtime smoke incl. unregistered-module checks (also in the image, section 37 64/0); deploy 618 ok per architecture, only the two F-018 gates fail; ci 50077174251 green | DEV-027 |
| WP-002/003 image corrections at `c03ea9b` (GitHub amd64 and arm64, system libpq, IPv6, scans) | PASS: 618 ok per architecture in `summary.txt` (DEV-026 reported 602, a counting error), only the two F-018 gates fail; section 10 15/0 (notice path, mode, digest, licence match), 37 64/0 (clean startup, 404/200/404), 90 app gate 0 undisposed with Perl evidence. ci 50045934169 green | DEV-026 |
| WP-002 suite in the DEV container (amd64, dev psycopg variant, no IPv6/scan) | PASS 214/214 (not release evidence) | DEV-010 |
| PO acceptance | WP-001 Accepted at `75b44e1dd490` (PO-007); WP-002 none | — |

## Risks and blockers

| Item | State | Next treatment |
|---|---|---|
| SBOM dependency graph incomplete (flat export) | Known limitation | Image SBOM evidenced in WP-002 r2; backend SBOM graph unchanged |
| Debian `wont-fix`/`not-fixed` High scanner findings in the app image | 64 High, none fixable, on both architectures | DEV dispositions in `deploy/security/vulnerability-dispositions.json`; PO decision (SEC-009) |
| TypeScript 7 not adopted | typescript-eslint 8.76.0 supports TypeScript <6.1 only; 6.0.3 selected (DEC-056 reason recorded in ADR-004) | Re-check at each frontend dependency update |
| Fixable Critical/High in current official PostgreSQL and Caddy images (F-018) | Survey 2026-12-16, both architectures: every PostgreSQL 18/19 trixie, bookworm and alpine digest and both Caddy 2 digests fail (pinned PostgreSQL `768da55b…`: 40 fixable, 38 from Go 1.24.6 in `/usr/local/bin/gosu`; Caddy `ba5419d5…`: 30 fixable). BusyBox 1.37 passes | Manual survey 2026-12-23 05:17 UTC (PO-005); re-pin when an official digest passes. Blocks WP-002 acceptance and WP-003 integration |
| Deployment limitations | Public ACME, relay client address, host egress firewall, rootless, sizing not verified; full-scan data fingerprint; update record unsigned (digest held by installer and marker) | PO review of DEV-010 |
| Dependabot and GitHub secret scanning / push protection | Unverified (config only active on default branch; settings not inspected) | PO or human owner checks repository settings |
| Red/green CI commits share the review branch history | Disclosed | PO decides whether to squash at merge |
| Independent security review | Not available to DEV | PO escalates at high-risk gates (RSK-034) |
| Local checkout drift on the human owner's machine | Observed, untouched | Human owner reconciles (COORD-20261214-DEV-002) |

## Next action

**PO:** review COORD-20261219-DEV-031 at the submitted head (F-036 correction, UID disclosure, SQLite dispositions, new app image digests); decide the main-target integration path.
**DEV:** address review findings; run the manual F-018 survey on 2026-12-23 at 05:17 UTC and re-pin only to a passing official digest. Register no API operation in `aegis.urls` before packaged integration is authorised.

## Snapshot maintenance

At each session start, reconcile this snapshot with the repository and shared records. Update timestamps, branch/revision, scope, completed work, coordination IDs, verification and next action at meaningful transitions. Never modify the PO status file, fabricate acknowledgements or approvals, or mark own work Accepted.
