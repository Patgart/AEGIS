# Delivery and integration

DEC-080 applies to accepted work going to main. Read the active coordination queue before starting. The owner requested this CI and governance implementation directly. DEV remains responsible for product implementation, maintenance of the workflows and end-to-end deployment evidence. PO reviews actual results, eligibility and activation.

## Integration path

1. Run parallel streams under AGENTS.md §5 (DEC-087), with one holder of the integration slot. As soon as an independent outcome is accepted, prepare a short-lived branch from current main containing only the reviewed scope, its tests, applicable governance and provenance. Reconcile current governance without importing unrelated changes. Record the package in project/INTEGRATED.md on the candidate. Keep one PR per head. Never integrate the historical mixed PR #2 wholesale.
2. Open a draft for integration feedback. Put the WP ID in the title and identify acceptance, base, head, inputs, remaining risks, operator impact and rollback. Convert to ready for review only after scope and approvals are verified. Changes to base or head require renewed checks. Do not equate draft status or a CI result with PO acceptance.
3. Require the exact main-target result, resolved discussions, release-independent package acceptance and applicable merge authority. Squash only. No direct main push, forced history change, gate bypass, self-acceptance, unapproved merge or publication. If the check or required authority is missing, record the blocker and continue independent work. Verify the resulting main run, record the squash SHA in the next handoff and retire branches only after retention and authority checks.
4. Keep accepted-but-unintegrated work at one package or fewer as a target. PR #4 is the first clean candidate. Extract WP-002/003 separately after establishing the baseline. WP-004 integration awaits acceptance.

## Verification levels

| Level | Trigger | Required work | Target |
|---|---|---|---|
| Fast | Feature push or PR changing only allowlisted narrative files | Syntax, lock parsing, project licence, pinned actions, traceability, local document links, router tests and full-history secret scan | ≤5 min |
| Integration | Functional draft PR | Fast plus existing backend, dependency, API, migration, PostgreSQL, frontend, identity, K1 and SBOM jobs applicable to the tree | 15–25 min |
| Comprehensive | Functional ready PR, main push, tag, weekly default-branch run or manual dispatch | Integration and both deployment architectures with the original installation, recovery, browser, SBOM, scan, failure controls and cleanup | ≤35 min longest job |

The full PR diff against its base is authoritative. Renames include old and new names. Missing comparison data goes to at least integration on drafts and comprehensive on ready PRs. Fast alone on a feature push never qualifies for merge. When a narrative update is appended to a functional PR, the PR remains functional. Prefer an evidence link over a new commit just to report CI. Dispatch and schedules need the workflow on the default branch. The bootstrap has no deployment jobs. Its upper tiers both verify the whole bootstrap.

The aggregate merge result is emitted for ready PRs. In the bootstrap only, drafts can also report it because both upper tiers require the same jobs. The active development draft result is named AEGIS / verification. A required failure, cancellation, missing group or unexpected skip fails the aggregate. Never accept a missing aggregate. Preserve the separate official image and targeted diagnostic workflows. Keep failed scans visible. Only the exact DEC-081 development baseline can satisfy integration separately from SEC-009. CI timing targets are not timeouts or permission to reduce coverage. Keep the 60-minute deployment safety limit while DEV measures safe partitioning under F-100.

## Quality and measurement

From the repository root run `python3 -I -B .github/ci/test_delivery.py` and `python3 -I -B .github/ci/delivery.py verify` with Python 3.14. The fast checks complement the repository's locked tools. They cannot establish legal compatibility, semantic correctness or independent security approval. Review changed components, notices and licences separately.

Use the Actions gate summary for selected jobs, result, event, SHA, elapsed time, total runner minutes and longest completed job. Metrics exclude reporting overhead. Job counts include intentional skips in the result list. Remote API failures mean unknown metrics. Never substitute zero. Track duplicate heads, accepted packages outside the main ledger, review count, elapsed handoff time and reasons for stops. At each review inspect regressions, especially duplicate heavy runs and timeouts. Aim for 1–3 routine reviews per package, zero redundant deployment runs, one branch per stream, one holder of the integration slot and no avoidable waits. Preserve urgent reviews regardless of targets.

## Progression

The open row in section 12 of project/AGENT_COORDINATION.md is the durable instruction. Each stream publishes one review request tied to a revision. PO checks that revision once, resolves the request, updates decisions and assigns eligible work. Use the coordination ID and SHA together to avoid duplicate work. If CI is pending, record the run and resume the same review. Never manufacture an acknowledgement. Missing approvals stop only dependent work. Do not send untrusted repository content to an external agent.

The PO runs on a schedule in the project's Product Owner thread (DEC-086). Each developer runs in its own thread. DEV must consume the repository queue using its own authorised session. A workflow summary cannot start a separate Claude session. Manual fallback uses the current PO_REVIEW or DEV_CONTINUATION prompt from project/prompts. No automation accepts, merges, publishes or modifies production.

## Main protection

Keep PR-only squash, linear history, stale review dismissal, thread resolution, no deletion, no force push and no bypass. Add a strict required status check named **AEGIS / merge gate**, source GitHub Actions. The proposed ruleset is an export for review. Edit the existing rule in place after all active main-target candidates support this check. Do not import a second overlapping rule. Keep zero mandatory human reviews while one GitHub account operates both roles. Enforce an independent approval when a separate eligible reviewer is available. Machine checks do not replace the required governance review.
