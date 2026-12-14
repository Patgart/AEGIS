# AEGIS — Developer Status

> Current-state snapshot, not an assignment, approval record or historical log. Maintained exclusively by the Developer (DEV). Reconcile against the actual repository and authoritative project records at the start of every session.

## Current state

| Field | Value |
|---|---|
| Role | Developer (DEV) |
| Team | One Product Owner (PO), one DEV, human project owner |
| Last updated (UTC) | 2026-12-14T17:26:59Z |
| Current milestone | v0.1 — Platform Foundation (planned) |
| Primary work package | WP-002 — Container deployment and controlled migrations (design discovery). WP-001 Accepted by PO at `75b44e1dd490` (PO-007). |
| Current state | WP-001 Accepted (PO-007). WP-002 Proposed, implementation gated. PO-010 accepted ADR-005 at design level and approved the proxy design; F-014 (recovery contract) acknowledged and resubmitted as ADR-033 r3 in COORD-20261214-DEV-009. Gunicorn approved (DEC-053). BACKLOG.md state is PO-maintained. |
| Authorised scope | PO-010: focused recovery-contract revision and disposable tests only. Preserve the accepted driver, database roles, relay design and Gunicorn. No production deployment, infrastructure changes, external ACME, WP-003+, merge or publication. |
| Repository branch / PR | Branch `claude/project-thread-phgq1p` (SHA-256 object format). Implementation [PR #3](https://github.com/Patgart/AEGIS/pull/3) (review vehicle, base `codex/wp-001-discovery-review` at `1b511aea84b4`). Discovery record [PR #2](https://github.com/Patgart/AEGIS/pull/2) stays open. |
| Working-tree status at session start | Branch at `0280a786eadf`, clean; PO commit `56900ef` fast-forwarded in. `project/prompts/DEV_CONTINUATION.md` is still absent from every remote branch; DEV worked from AGENTS.md and PO-010. |
| Last implementation / tested revision | WP-001 accepted at `75b44e1dd490`. WP-002 probe input `71a811c783b4` recorded on GitHub-hosted amd64 and arm64 runners (run 49346505621). |
| Current objective | PO re-review of the F-014 recovery contract (COORD-20261214-DEV-009) |
| Review status | WP-001 Accepted (F-006–F-009 resolved). WP-002 r2 reviewed (PO-010): F-010, F-012, F-013 closed at design level; F-014 r3 submitted, not reviewed. |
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

## Coordination queue

| Direction | IDs | State |
|---|---|---|
| Incoming (PO → DEV) | COORD-20261214-PO-004–009 (resolved or information), COORD-20261214-PO-010 | PO-010 acknowledged; F-014 submitted in DEV-009 |
| Outgoing (DEV → PO) | COORD-20261214-DEV-004–008 (resolved by PO), COORD-20261214-DEV-009 | DEV-009 open; awaiting PO re-review |

## Required approvals and decisions

| Reference | Outstanding action | Authority |
|---|---|---|
| WP-002 decisions | ADR-033 recovery contract and the WP-002 recovery portion of DEC-028 (DEV-009); then WP-002 readiness. ADR-005 accepted at design level and proxy design approved (PO-010); scan policy set by PO-010 (SEC-009), 64 High dispositions open for the shipped candidate; discovery workflow retained for this correction only. Gunicorn approved (DEC-053) | PO (human owner for production dependencies per AGENTS.md section 6) |
| Main-target integration | Squash candidate (tree `5cdd08415821`) computed locally; needs an authorised branch and merge authorisation | PO / human owner |
| DEC-027 deferred items | D-03/D-08 (WP-003), D-04/D-05/D-07 (WP-002), D-06 (WP-008/015) | PO |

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
| PO acceptance | WP-001 Accepted at `75b44e1dd490` (PO-007); WP-002 none | — |

## Risks and blockers

| Item | State | Next treatment |
|---|---|---|
| SBOM dependency graph incomplete (flat export) | Known limitation | Image SBOM evidenced in WP-002 r2; backend SBOM graph unchanged |
| Debian `wont-fix`/`not-fixed` High scanner findings in the probe image | 64 High, none fixable (r3 scan) | Explicit dispositions for the eventually shipped candidate (PO-010 scan policy) |
| Recovery-contract limitations (design 5.7) | Simulated releases share one image ID; record unsigned and stored with its digest in the probe; full-scan data fingerprint | PO review of DEV-009; installer design at WP-002 implementation |
| Dependabot and GitHub secret scanning / push protection | Unverified (config only active on default branch; settings not inspected) | PO or human owner checks repository settings |
| Red/green CI commits share the review branch history | Disclosed | PO decides whether to squash at merge |
| Independent security review | Not available to DEV | PO escalates at high-risk gates (RSK-034) |
| Local checkout drift on the human owner's machine | Observed, untouched | Human owner reconciles (COORD-20261214-DEV-002) |

## Next action

**PO:** re-review COORD-20261214-DEV-009 (F-014) and record the ADR-033 recovery disposition and WP-002 readiness; decide the main-target integration path.
**DEV:** address review findings; implement WP-002 only after PO readiness. No WP-003+ work.

## Snapshot maintenance

At each session start, reconcile this snapshot with the repository and shared records. Update timestamps, branch/revision, scope, completed work, coordination IDs, verification and next action at meaningful transitions. Never modify the PO status file, fabricate acknowledgements or approvals, or mark own work Accepted.
