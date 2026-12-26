# Branch migration inventory (PO-013 item 4, DEC-078/080)

DEV, 2026-12-26. Input for the PO's clean main extractions (project/DELIVERY.md, integration path).
Inventory only: no branch, PR, merge or deletion was changed by DEV.

## Heads compared (fetched 2026-12-26 00:15 UTC)

| Ref | Head | Role |
|---|---|---|
| `main` | `f604d95` | WP-001 integrated (PR #4, squash of the accepted bootstrap) |
| `integration/wp-002-deployment` | `6ce52d0` | Draft PR #7 to `main`: WP-002 extraction |
| `integration/wp-003-shell` | `ff7e67b` | Draft PR #8 to #7's branch: WP-003 extraction |
| `claude/project-thread-phgq1p` | `4b7d1b2` | Active DEV branch (historical mixed PR #2 to `main`; never merged wholesale) |
| `feature/wp-004-po013-verification` | this PR (#9) | PO-013 work, base `4b7d1b2` |

`main` and the DEV branch share only `666fb81` (governance bootstrap): `main`'s WP-001 commit is a
squash, so none of the DEV branch's 390 commits are ancestors of `main`. Counts below are from
`git log`/`git diff --no-renames` at the heads above.

## Unique commits on the DEV branch (`main..4b7d1b2`, 390)

Authors: 297 DEV (Claude), 93 PO (Patrick Zander / Patgart). 44 merges (PO review branches merged by
DEV, PO integrations). Subjects by prefix: WP-004 64, WP-003 50, WP-002 47, DEV-nnn handoffs 45,
DEC-nnn PO decisions 19, F-nnn corrections 13, discovery packages WP-005..WP-015 and WP-075 30, the
rest untagged (PO review merges and acknowledgements).

Intentional failure history that must not enter a candidate: `7cef646` (WP-001 deliberate failing
check) and its revert `4a56a7b` (already excluded from PR #4). `8bf0823` is a regular F-040 correction
despite its wording.

## What the DEV head adds beyond the WP-003 extraction (`ff7e67b..4b7d1b2`, file level)

1178 files differ. By owner and package (A added, M modified; no deletions):

| Area | Files | Package / status | Proposed destination |
|---|---|---|---|
| `backend/identity/` (A 28), `backend/identity_tests/` (A 38), `backend/apidev/identity_*` (A 4, M 1), `backend/tests/test_identity_isolation.py` (A) | 72 | WP-004 isolated identity, **Changes Requested** (PO-012) | WP-004 candidate after acceptance |
| `backend/src/aegis/ops/state.py` (M, F-098), `backend/tests/test_state_shape.py` (A) | 2 | WP-004 recovery gate correction (accepted narrowly in PO-012) | WP-004 candidate (or a WP-002 fix candidate if the PO prefers) |
| `deploy/bundle/` (aegisctl, Caddyfile, trust snippets, Compose; A 2, M 4) | 6 | WP-004 O1 proxy integration, edge ownership, session invalidation | WP-004 candidate |
| `deploy/tests/` (A 38, M 4), `deploy/ruff.toml`, `deploy/INVENTORY.md` | 44 | Sections 86 to 88, identity fixtures, clients | WP-004 candidate with its tests |
| `deploy/release/k1-inventory.py`, `build-image.sh`, `build-release.sh`, `deploy/security/*` (openssl-inventory, check-scan, survey) | 7 | WP-004 K1 runtime (C-15i), SEC-009 tooling, WP-075 survey | WP-004 candidate; survey with WP-075 |
| `backend/pyproject.toml`, `uv.lock`, `THIRD-PARTY-NOTICES.txt` | 3 | K1 `cryptography` and identity dependencies | WP-004 candidate with `docs/THIRD_PARTY.md` |
| `.github/ci/*`, `.github/workflows/*`, `dependabot.yml` | 10 | PO delivery automation (DEC-080/081) and DEV deploy suite growth | Per DELIVERY.md: delivery checks reach `main` with each candidate |
| `docs/adr/ADR-018`, `ADR-034` (A), `ADR-033` (M) | 3 | ADR-018 WP-005 proposal; ADR-034 WP-004 proposed; ADR-033 implementation notes | ADR-034 and ADR-033 notes with WP-004; ADR-018 with WP-005 |
| `docs/architecture/WP-004..WP-015-*.md` (A 13), `WP-002/003-*-design.md` (M 2) | 15 | Discovery and design records (WP-005..015 not implemented) | Documentation candidate only after PO accepts each design; not product code |
| `docs/architecture/wp-0xx-evidence/` | 952 | Evidence trees (WP-002 283, WP-004 247, WP-003 165, WP-075 103, WP-009 58, others 96) | Retain on the DEV branch or an archive tag; copy into a candidate only what its review cites |
| `docs/architecture/deploy-accounting/` (A 31) | 31 | DEV deploy accounting per handoff | Same as evidence trees |
| `docs/administration/updates-and-recovery.md`, `docs/installation/deployment.md`, `docs/security/deployment-controls.md` (M), `docs/installation/install-and-upgrade.md`, `docs/THIRD_PARTY.md` (A) | 5 | Technical runbooks (DEV) and the operator guide (PO) | With the package each describes; README and install guide by the PO |
| `project/*`, `AGENTS.md`, `README.md` | 22 | PO governance | PO reconciles once per candidate (DELIVERY.md item 1) |

## Proposed accepted-tree diff

No further package is accepted beyond WP-001 (on `main`) and WP-002/WP-003 (in PRs #7 and #8). WP-004
is Changes Requested, WP-005 to WP-015 are discovery or design. So the proposed accepted-tree diff
beyond PR #8 is **empty** at this revision. When the PO accepts WP-004, its candidate would be PR #8's
head plus the WP-004 rows above (identity code and tests, aegisctl and bundle, deploy tests, K1 and
SEC-009 tooling, dependency lock and notices, ADR-033/034, runbook, the evidence the acceptance cites),
reconciled with the governance on `main` at that time, and verified on its own exact SHA.

## Not done here

- No candidate branch was created: nothing beyond PR #8 is accepted.
- Commit-level attribution of each evidence file to its review is not repeated: every evidence
  directory is indexed in `docs/architecture/WP-010-foundation-evidence-index.md`.
