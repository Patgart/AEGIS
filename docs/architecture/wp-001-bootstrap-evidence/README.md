<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-001 bootstrap verification evidence

Assignment: COORD-20261214-PO-004. Handoff: COORD-20261214-DEV-004. Commands are documented in [docs/development.md](../../development.md). Logs are raw output; nothing was edited except that GitHub already masks credentials as `***` in job logs.

## Revisions

| Role | Commit (SHA-256) |
|---|---|
| F-006 guard and PO-004 acknowledgement | `62cd3c272fc25b0444b23467f61c5747164a29b71f376019b227344068601f59` |
| Implementation (scaffold, lock, CI) | `faa164824b38cf5c5419f8cacc632f707237bade68c3164155ae60f5ab322495` |
| Deliberate failing check | `7cef646a0b9f3c541fde9689dea52b6884b60a43f0af66e72ed0e1c3e3189cc3` |
| Revert of the failing check (tree identical to `faa1648`) | `4a56a7b89ed1853716cbf17c735a5f6d0ef0f6663c9b189775925dfe8cb5c74f` |
| Handoff documentation | the commit that adds this file; CI on the branch head is the submitted green run |

## Clean-checkout verification (local)

`clean-checkout-faa1648.log`: fresh `git clone` of the branch, checked out at `faa1648`, verified in `python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` (Python 3.14.11) with the hash-locked uv 0.13.15. The container image has no git, so object format, clean status and the gitleaks history scan ran on the host against the same clone. All steps exited 0:

| Check | Result |
|---|---|
| `pip install --require-hashes` of uv | PASS |
| `uv sync --locked`, `uv lock --check` | PASS |
| `ruff check`, `ruff format --check` | PASS |
| `mypy` (strict, django-stubs) | PASS, 5 files |
| `pytest` bootstrap smoke tests | PASS, 6 passed |
| `pip-audit --strict --require-hashes` on all-groups export | PASS, no known vulnerabilities |
| CycloneDX 1.6 runtime SBOM with `--validate` | PASS; root component `aegis` licence `AGPL-3.0-only` |
| gitleaks 8.30.1 (`sha256 551f6fc8…70eb` verified) full history | PASS, no leaks |

Lock digests at `faa1648`: `backend/uv.lock` `480df08acf95e2052b5fc07136b9dc9d203c48a39ed13e96ccffc4dc348c1b5c`; `.github/ci-tools/requirements.txt` `0a115b2725bbc769b875703442ed0d19576cd65b504d958d6e6256efca2a4614`. Output digests are at the end of the log.

Known SBOM limitation: cyclonedx-py warns that the root component has no declared dependency graph (built from a flat requirements export). The component list is complete for the runtime lock; the graph is not.

## GitHub Actions

| Run | Revision | Event | Result | Log |
|---|---|---|---|---|
| [49283197473](https://github.com/Patgart/AEGIS/actions/runs/49283197473) | `faa1648` | push | success (backend checks, secret scan) | `ci-green-faa1648-push-backend.log`, `ci-green-faa1648-push-secret-scan.log` |
| [49283198775](https://github.com/Patgart/AEGIS/actions/runs/49283198775) | `faa1648` | pull_request (PR #2) | success | — |
| [49283379106](https://github.com/Patgart/AEGIS/actions/runs/49283379106) | `7cef646` | push | **failure, as intended**: `1 failed, 6 passed`, `Process completed with exit code 1` | `ci-red-7cef646-push-backend.log` |
| [49283387553](https://github.com/Patgart/AEGIS/actions/runs/49283387553) | `7cef646` | pull_request | failure, as intended | — |

Observed in the green job logs: `GITHUB_TOKEN Permissions: Contents: read, Metadata: read`; `git version 2.56.1`; `git init --object-format=sha256`; `object-format: sha256`; Python 3.14.10 on `ubuntu-24.04`; artifact `backend-sbom` uploaded. The red run was pushed to the working branch and reverted in the next commit, because this session may push only to `claude/project-thread-phgq1p`.

## F-006 replay guard

See [`../wp-001-evidence/logs/f006-guard-test/`](../wp-001-evidence/logs/f006-guard-test/). The guarded `replay.sh` was not used to rerun the probes.
