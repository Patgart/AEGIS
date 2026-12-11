# Acceptance register

Latest Product Owner decisions for the synthetic Phase 1 scope. The open preview decision is WP-007.

| Review | Package and revision | Evidence | Findings | Decision and date |
| --- | --- | --- | --- | --- |
| PO-001 | WP-001 at `fa7c88c` | [Foundation CI](https://github.com/Patgart/AEGIS/actions/runs/48020417085) | Record shared runtime and CI peer sign-off. | Accepted with Conditions for the local synthetic foundation |
| PO-004 | WP-002 integrated runtime at `edf5fb7` | [Linux CI](https://github.com/Patgart/AEGIS/actions/runs/48048197233) | Frontend checks and same-origin Compose smoke passed. | Accepted for the local synthetic scope |
| PO-007 | WP-003 at `8cd67f3` | [PostgreSQL regressions](https://github.com/Patgart/AEGIS/actions/runs/48053811669/job/147434015177) | Tenant creation and account disable serialize. The later sign-in availability follow-up is [PR #18](https://github.com/Patgart/AEGIS/pull/18). | Accepted for the local synthetic baseline |
| PO-008 | WP-004 contract at `d118377` | [Consumer sign-off](https://github.com/Patgart/AEGIS/pull/11#issuecomment-7517623937) | Contract accepted. Runtime AC-04 closes in WP-007 after review. | Contract Accepted |
| PO-015 | WP-006 at `edd6418`, merged as `976a118` | [50-check restore rehearsal](https://github.com/Patgart/AEGIS/actions/runs/48724886173/job/149779898275) | Loopback recovery and concurrent backup publication verified. | Accepted for the synthetic recovery baseline |
| PO-016 | WP-005 at `9228c68`, merged as `318207d` | Five independent live Chromium tests passed. [CI](https://github.com/Patgart/AEGIS/actions/runs/48725544812) | The tested tree includes the session commit-ordering fix. Firefox report is tracked in WP-007. | Accepted for the synthetic preview |
| Pending | WP-007 and Phase 1 preview | [D1 backend contribution](https://github.com/Patgart/AEGIS/pull/17) | D2 collects the integrated evidence after WP-003 availability review. | In Progress |

## Formal review template

| Field | Entry |
| --- | --- |
| Review ID, package, implementation and reviewer | Unique ID, package ID, commit SHA/PR and reviewer |
| Summary | Objective and main outcomes |
| Functional, architectural and security findings | Severity, evidence, requirement/control and impact |
| Quality, testing, documentation and operational findings | Maintainability, accessibility, performance, migration and compatibility, evidence quality and licensing |
| Required changes and recommended improvements | Separate blockers from follow-ups and identify owners |
| Residual risks | Risk IDs, authorization, conditions and expiry |
| Acceptance criteria results | Criterion ID, passed/failed/pending and test references |
| Evidence reviewed | Exact artifacts, commands, results and environment |
| Decision | Accepted, Accepted with Conditions, Changes Required or Rejected |
| Rationale and follow-up tasks | Explain criteria, unresolved work and review deadline/owner |

Use Critical for blockers, High for significant deficiencies, Medium for important remediation, Low for minor findings and Informational for observations. Critical blocks acceptance. High normally blocks and any exception requires documented justification and appropriate authority.
