# AEGIS — Developer Status

> Current-state snapshot, not an assignment, approval record or historical log. Maintained exclusively by the Developer (DEV). Reconcile against the actual repository and authoritative project records at the start of every session.

## Current state

| Field | Value |
|---|---|
| Role | Developer (DEV) |
| Team | One Product Owner (PO), one DEV, human project owner |
| Last updated (UTC) | 2026-12-14T15:17:39Z |
| Current milestone | v0.1 — Platform Foundation (planned) |
| Primary work package | WP-002 — Container deployment and controlled migrations (design discovery). WP-001 Accepted by PO at `75b44e1dd490` (PO-007). |
| Current state | WP-001 Accepted (PO-007). WP-002 Proposed; DEV acknowledged the design-discovery assignment and submitted the design and decision request (COORD-20261214-DEV-007). BACKLOG.md state is PO-maintained. |
| Authorised scope | WP-002 design discovery: proposal drafting and bounded synthetic disposable probes (PO-007). No product implementation, live/production operations, public ACME, WP-003+, merge or publication. |
| Repository branch / PR | Branch `claude/project-thread-phgq1p` (SHA-256 object format). Implementation [PR #3](https://github.com/Patgart/AEGIS/pull/3) (review vehicle, base `codex/wp-001-discovery-review` at `1b511aea84b4`). Discovery record [PR #2](https://github.com/Patgart/AEGIS/pull/2) stays open. |
| Working-tree status at session start | Branch at `75b44e1dd490`, clean. PO commit `9c26584` fast-forwarded in. `project/prompts/DEV_CONTINUATION.md` is still absent from every remote branch; DEV worked from AGENTS.md and PO-007. |
| Last implementation / tested revision | WP-001 accepted at `75b44e1dd490`. WP-002 probe inputs at `41f78761a38f` (clean-checkout run recorded). |
| Current objective | PO review of the WP-002 design and decisions (COORD-20261214-DEV-007) |
| Review status | WP-001 Accepted (F-006–F-009 resolved). WP-002 design submitted, not reviewed. |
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

## Coordination queue

| Direction | IDs | State |
|---|---|---|
| Incoming (PO → DEV) | COORD-20261214-PO-004/005/006 (resolved), COORD-20261214-PO-007 | PO-007 acknowledged; design submitted in DEV-007 |
| Outgoing (DEV → PO) | COORD-20261214-DEV-004/005/006 (resolved by PO), COORD-20261214-DEV-007 | DEV-007 open; awaiting PO review |

## Required approvals and decisions

| Reference | Outstanding action | Authority |
|---|---|---|
| WP-002 decisions | D-04, D-05, D-07, DEC-028 (WP-002 portion), gunicorn dependency, ADR-005, ADR-033, `proxy-init` acceptability; then WP-002 readiness | PO (human owner for production dependency per AGENTS.md section 6) |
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
| WP-002 probe at `41f7876` (amd64/IPv4) | PASS for install, both proxy modes, privileges, network, concurrent/failed migrations, upgrade, restore, SBOM; scan BLOCKED; ARM64/IPv6/ACME issuance/driver B NOT RUN | `docs/architecture/wp-002-evidence/` |
| PO acceptance | WP-001 Accepted at `75b44e1dd490` (PO-007); WP-002 none | — |

## Risks and blockers

| Item | State | Next treatment |
|---|---|---|
| SBOM dependency graph incomplete (flat export) | Known limitation | Revisit with image SBOM at WP-002 |
| Dependabot and GitHub secret scanning / push protection | Unverified (config only active on default branch; settings not inspected) | PO or human owner checks repository settings |
| Red/green CI commits share the review branch history | Disclosed | PO decides whether to squash at merge |
| Independent security review | Not available to DEV | PO escalates at high-risk gates (RSK-034) |
| Local checkout drift on the human owner's machine | Observed, untouched | Human owner reconciles (COORD-20261214-DEV-002) |

## Next action

**PO:** review COORD-20261214-DEV-007 and record WP-002 design dispositions and readiness; decide the main-target integration path.
**DEV:** address review findings; implement WP-002 only after PO readiness. No WP-003+ work.

## Snapshot maintenance

At each session start, reconcile this snapshot with the repository and shared records. Update timestamps, branch/revision, scope, completed work, coordination IDs, verification and next action at meaningful transitions. Never modify the PO status file, fabricate acknowledgements or approvals, or mark own work Accepted.
