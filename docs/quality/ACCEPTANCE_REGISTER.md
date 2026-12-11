# Acceptance register

Latest Product Owner decisions for the synthetic Phase 1 scope.

| Review | Package and revision | Evidence | Findings | Decision and date |
| --- | --- | --- | --- | --- |
| PO-001 | WP-001 at `fa7c88c` | [Foundation CI](https://github.com/Patgart/AEGIS/actions/runs/48020417085) | Record shared runtime and CI peer sign-off. | Accepted with Conditions for the local synthetic foundation |
| PO-004 | WP-002 integrated runtime at `edf5fb7` | [Linux CI](https://github.com/Patgart/AEGIS/actions/runs/48048197233) | Frontend checks and same-origin Compose smoke passed. | Accepted for the local synthetic scope |
| PO-007 | WP-003 at `8cd67f3` | [PostgreSQL regressions](https://github.com/Patgart/AEGIS/actions/runs/48053811669/job/147434015177) | Tenant creation and account disable serialize. The later sign-in availability follow-up is [PR #18](https://github.com/Patgart/AEGIS/pull/18). | Accepted for the local synthetic baseline |
| PO-008 | WP-004 contract at `d118377` | [Consumer sign-off](https://github.com/Patgart/AEGIS/pull/11#issuecomment-7517623937) | Contract accepted. Runtime AC-04 closes in WP-007 after review. | Contract Accepted |
| PO-015 | WP-006 at `edd6418`, merged as `976a118` | [50-check restore rehearsal](https://github.com/Patgart/AEGIS/actions/runs/48724886173/job/149779898275) | Loopback recovery and concurrent backup publication verified. | Accepted for the synthetic recovery baseline |
| PO-016 | WP-005 at `9228c68`, merged as `318207d` | Five independent live Chromium tests passed. [CI](https://github.com/Patgart/AEGIS/actions/runs/48725544812) | The tested tree includes the session commit-ordering fix. Firefox report is tracked in WP-007. | Accepted for the synthetic preview |
| PO-022 | WP-007 at `d19f46b` | [Six Linux jobs](https://github.com/Patgart/AEGIS/actions/runs/48768760054) | Live browser, DNS, backend, Compose and isolated restore evidence passed. | Accepted for the synthetic preview, 2026-12-11 |

## 2026-12-11 WP-007 review

Product Owner review of `d19f46bfec59fc3bdc2910344e137a3c8eb15757283f99e32c6233b9e4ab9f8f`. Git confirmed its tree matched GitHub's tested merge tree, and the candidate contains the exact reviewed heads of PRs #17 through #20. Use a merge commit for #21 to preserve their order and retain the evidence in one integration. [Integration CI](https://github.com/Patgart/AEGIS/actions/runs/48768760054)

| Review | Disposition | Findings |
| --- | --- | --- |
| PO-018 | Resolved in [PR #17](https://github.com/Patgart/AEGIS/pull/17) at `45ec26c` | High cleanup finding closed. The benchmark selects a fresh Compose project and stops before Compose commands if Docker inspection fails. All ten safety checks passed. Medium logging finding closed. Authentication diagnostics use route templates. |
| PO-019 | Resolved in [PR #18](https://github.com/Patgart/AEGIS/pull/18) at `da0a13f` | The single API process initializes its Argon2 service at startup and bounds hashing and verification. The cold-start tests passed. The API stayed ready through 12 parallel sign-ins without an OOM or restart. Waiting for a hashing slot still occupies a request thread. |
| PO-020 | Documentation carried in [PR #19](https://github.com/Patgart/AEGIS/pull/19) at `56a655b` | Retained the work-package history and updated current ownership under the Dev 1 handoff. |
| PO-021 | Candidate carried in [PR #20](https://github.com/Patgart/AEGIS/pull/20) at `38ec68d` | Developer 1 continued the candidate in #21 and added a dedicated Linux Firefox job. |
| PO-022 | Accepted for the loopback synthetic preview in [PR #21](https://github.com/Patgart/AEGIS/pull/21) | Six Linux jobs passed. The keyboard fixture waits for the signed-in tenant control. The Firefox regression passed with the API's exact-origin and CSRF controls in place. |

| Criterion | Verified result |
| --- | --- |
| AC-01 | Pass. Compose smoke verified startup, migrations, loopback ingress, readiness and database outage handling. [Smoke](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188091) |
| AC-02 | Pass. PostgreSQL checked tenant isolation and pooled context. Integrated Chromium checked tenant switching and sign-out. [Backend](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927187586) · [Chromium](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188247) |
| AC-03 | Pass. Backend tests and Compose smoke verified identity and session handling. Firefox 159.0 got HTTP 200 on sign-in and the first tenant read at the configured loopback origin. The hostname alias got HTTP 403. [Firefox](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188103) |
| AC-04 | Pass. Backend and live DNS tests covered controlled TXT outcomes and the resolver boundary. The restore job verified a domain using the server resolver. [Backend](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927187586) · [Recovery](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188007) |
| AC-05 | Pass. CI ran 14 fixture browser cases, five integrated Chromium cases and two Firefox cases. [Fixtures](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188097) · [Chromium](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188247) · [Firefox](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188103) |
| AC-09 recovery subset | Pass. The isolated encrypted restore verified recovered domain and audit data, tenant isolation and session revocation. Readiness returned after 9.68 seconds in the synthetic Linux rehearsal. [Recovery](https://github.com/Patgart/AEGIS/actions/runs/48768760054/job/149927188007) |
| Proposed AC-10 | Provisional. Developer 1 reported p95 72.3 ms and zero errors on 42,000 synthetic domains. DR-001 still needs a reference host, workload and threshold. [Benchmark evidence](PHASE1_BACKEND_EVIDENCE.md) |

The Product Owner reviewed the workflow logs, the changed code and the walkthrough against the live and restore coverage. The PostgreSQL suite passed 197 tests. Production recovery objectives and data retention remain with the human owner under DR-001 and DR-002. Developer 1 owns the follow-ups. [Handover](../coordination/HANDOVER.md)

## PO-023 · Changes Required

Reviewed `ae39772f54070fed76e26b151ae260b60a0476df59d6633c891728d2ac81dafa` on 2026-12-11. The PR head and GitHub's tested merge `5f0bea1` have identical trees. All six application CI jobs passed, including 197 PostgreSQL backend tests, 14 fixture browser cases, five live Chromium cases, two live Firefox cases and the 50-check isolated restore. The workflow does not run the prototype. The Product Owner inspected the source and reconciled the four checked-in result files without executing the destructive setup. [CI](https://github.com/Patgart/AEGIS/actions/runs/48771720666) · [Raw results](https://github.com/Patgart/AEGIS/tree/ae39772f54070fed76e26b151ae260b60a0476df59d6633c891728d2ac81dafa/prototypes/adr-0003-queue/results)

| Severity | Finding and required change for Dev 1 |
| --- | --- |
| High | The prototype points at caller-supplied endpoints, drops four unqualified PostgreSQL tables and deletes the fixed RabbitMQ queue `reports`. Run against fresh benchmark-owned resources and confine cleanup to those resources. Demonstrate that unrelated resources survive and an unsuitable target is rejected before setup. [SQL setup](https://github.com/Patgart/AEGIS/blob/ae39772f54070fed76e26b151ae260b60a0476df59d6633c891728d2ac81dafa/prototypes/adr-0003-queue/bench.py#L40) · [Broker setup](https://github.com/Patgart/AEGIS/blob/ae39772f54070fed76e26b151ae260b60a0476df59d6633c891728d2ac81dafa/prototypes/adr-0003-queue/bench.py#L239-L248) |
| High | The proposed contract acknowledges an asynchronous job while retaining only a digest. A restarted worker would have no bytes to parse. Specify what commits before acknowledgment, how a worker resumes, when any bytes are deleted and what backups may contain. Evaluate bounded synchronous normalization or a durable pending payload with an explicitly approved lifetime. Demonstrate recovery after acknowledgment and before parse, including one analytics effect. [Proposed contract](https://github.com/Patgart/AEGIS/blob/ae39772f54070fed76e26b151ae260b60a0476df59d6633c891728d2ac81dafa/docs/decisions/ADR-0003-evidence.md#L42-L58) |
| Medium | The RabbitMQ files report `see broker` for redelivery. A primary-key result count alone cannot show which job crashed and was retried. Capture job-level recovery and propagate worker failures to the command exit status. Report unique intake and completion rates on comparable windows. The PostgreSQL burst averaged about 458 unique submissions/s during intake and 388 results/s through drain; the published 503/s includes duplicates. Separate measured latency from causation and leave capacity thresholds provisional pending the reference workload. [Raw output fields](https://github.com/Patgart/AEGIS/blob/ae39772f54070fed76e26b151ae260b60a0476df59d6633c891728d2ac81dafa/prototypes/adr-0003-queue/bench.py#L295-L318) · [Interpretation](https://github.com/Patgart/AEGIS/blob/ae39772f54070fed76e26b151ae260b60a0476df59d6633c891728d2ac81dafa/docs/decisions/ADR-0003-evidence.md#L25-L41) |

Keep ADR-0003 and DR-006 open pending re-review. WP-008 and WP-009 remain Proposed. DR-002 remains with the human owner for real-data handling and retention.

## PO-024 · Re-review of PR #22

The Product Owner reviewed [PR #22](https://github.com/Patgart/AEGIS/pull/22) at `287b07d8c7c28ab528eb2fa44c4f9977d27f5dd86f1c40b586924823fcdf01f3` on 2026-12-11. GitHub tested merge `06ddf68` against `5e84a7a`. All six application CI jobs passed, including 197 PostgreSQL backend tests, 14 browser fixtures, five live Chromium cases, two live Firefox cases and the 50-check isolated restore. The restore job covers the existing Phase 1 application. The prototype is outside that CI workflow. [CI run](https://github.com/Patgart/AEGIS/actions/runs/48776514560)

The review verified the runner's Bash syntax, inspected the pinned Docker image configs, and checked all 12 submitted JSON results for the recovery assertions and consistency of submitted and completed rates. Each file reports a second worker completing the interrupted job on attempt or delivery two. The committed manifest names the previous PR head `ae39772`; the benchmark was not rerun in this review. [Submitted environment](https://github.com/Patgart/AEGIS/blob/287b07d8c7c28ab528eb2fa44c4f9977d27f5dd86f1c40b586924823fcdf01f3/prototypes/adr-0003-queue/results/2026-12-11-rerun/environment.txt) · [Results](https://github.com/Patgart/AEGIS/tree/287b07d8c7c28ab528eb2fa44c4f9977d27f5dd86f1c40b586924823fcdf01f3/prototypes/adr-0003-queue/results/2026-12-11-rerun)

| Severity | Finding and required change for Dev 1 |
| --- | --- |
| High | The runner now creates its own containers and namespaces, resolving the fixed-name deletion finding. Its cleanup removes containers without their anonymous data volumes. The pinned PostgreSQL and RabbitMQ image configs declare volumes at `/var/lib/postgresql` and `/var/lib/rabbitmq`. Docker's removal command requires the volume option to remove anonymous mounts. Scope cleanup to this run's containers and associated volumes, propagate cleanup failure, and verify unrelated Docker resources survive both successful and interrupted runs. [Runner cleanup](https://github.com/Patgart/AEGIS/blob/287b07d8c7c28ab528eb2fa44c4f9977d27f5dd86f1c40b586924823fcdf01f3/prototypes/adr-0003-queue/run.sh#L29-L39) |
| High | The proposed logical restore excludes the pending payload and marks the intake `needs_resubmission`. The normal deduplication path always returns the existing intake, so a resubmission of the original report would leave the restored job without bytes. Define the allowed state transition and authorization. Prove an isolated restore followed by concurrent resubmissions produces one requeued job and one analytics effect. State where the pending bytes may persist, including supported backup and recovery modes, under DR-002. [Restore and identity contract](https://github.com/Patgart/AEGIS/blob/287b07d8c7c28ab528eb2fa44c4f9977d27f5dd86f1c40b586924823fcdf01f3/docs/decisions/ADR-0003-evidence.md#L8-L40) |
| Medium | The checked-in result files report recovery and comparable rates, but the manifest identifies the previous head, and the worker exit is keyed to first claim rather than an observed acknowledgment. Preserve the exact source revision and dirty-state metadata. Synchronize the recovery case with a recorded acknowledgment and verify job completion, payload cleanup and one effect. [Manifest generation](https://github.com/Patgart/AEGIS/blob/287b07d8c7c28ab528eb2fa44c4f9977d27f5dd86f1c40b586924823fcdf01f3/prototypes/adr-0003-queue/run.sh#L59-L67) · [Crash and recovery trigger](https://github.com/Patgart/AEGIS/blob/287b07d8c7c28ab528eb2fa44c4f9977d27f5dd86f1c40b586924823fcdf01f3/prototypes/adr-0003-queue/bench.py#L283-L321) |

**Decision** Changes Required. PostgreSQL with a leased job table remains the candidate for ADR-0003 and DR-006. The WP-009 consumer draft is ready for contract review. WP-008 and WP-009 remain Proposed, and the human owner retains DR-002.

## PO-025 · Phase 2 preparation accepted

The Product Owner reviewed [PR #22](https://github.com/Patgart/AEGIS/pull/22) at `9270515968b2f8c1b9e82a1870b068b27f2828e7e5a8010a45cbb5155da739e8` on 2026-12-11. The benchmark manifest and result files identify clean source `e8baf1505de4d3c0a0e1b68335a623f4010a0e51762b8e074b4b02d9ff887b1d`. Git confirmed the benchmark code and runner are identical in the measured revision and GitHub's tested merge tree. All six application CI jobs passed, including 197 PostgreSQL backend tests, 14 fixture browser cases, five live Chromium cases, two live Firefox cases and the 50-check Phase 1 restore. [CI run](https://github.com/Patgart/AEGIS/actions/runs/48781840913)

| Prior finding | Verified disposition |
| --- | --- |
| P2-01 · Benchmark scope and cleanup | The runner removes its labeled containers and anonymous volumes and propagates cleanup failure. The evidence reports seven runner self-checks and 16 cleanup checks, including successful completion, SIGTERM and injected failure with unrelated resources preserved. |
| P2-02 and P2-03 · Durable intake and reproducible recovery | All 12 result files identify the clean measured source. Each records an interruption after acknowledgment, recovery by another worker on attempt or delivery two, exactly one effect and no remaining payload for that job. Burst drain was 264–293 effects/s for PostgreSQL and 282–290 for RabbitMQ on the sandbox. DR-001 governs capacity targets. |
| P2-05 · Restore and resubmission | The three submitted logical restores excluded pending payload data and each passed 14 checks. Of 3,200 same-tenant resubmissions per run, 200 requeued parked intakes and 3,000 were duplicates. A different tenant's submission produced a separate intake. |
| P2-04 · Analytics draft | The draft distinguishes a duplicate submission outcome from persisted report states and maps tenant isolation, fixture totals and accessible UI states to AC-08. WP-009 depends on the reviewed WP-008 contract. |

The Product Owner independently ran the measured PostgreSQL restore path on disposable local containers: 14 checks passed, with 50 requeues, 750 duplicate resubmissions and one separate intake for the alternate tenant. The archive excluded pending payload data. The test containers and volumes were removed.

**Decision** Accept the preparation evidence. Approve ADR-0003 with conditions and resolve the queue choice in DR-006. Developer 1 may start WP-008 with synthetic data using a leased PostgreSQL queue. Capacity remains provisional. Real-data handling and retention require DR-002, including explicit treatment of database files, WAL and backup methods. [Submitted prototype evidence](https://github.com/Patgart/AEGIS/tree/9270515968b2f8c1b9e82a1870b068b27f2828e7e5a8010a45cbb5155da739e8/prototypes/adr-0003-queue/results/2026-12-11-po024) · [ADR-0003](../decisions/ADR-0003.md)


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
