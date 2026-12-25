# ADR-001 — Modular monolith with independently scalable workers

| Field | Value |
|---|---|
| Status | **Accepted** (architecture design, 2026-12-14) |
| Date / proposer | 2026-12-14, DEV |
| Approver | PO, against [PR #2 at e9df9fdd33f5](https://github.com/Patgart/AEGIS/pull/2). See [DEC-027](../../project/DECISION_LOG.md#dec-027--wp-001-discovery-review). |
| Related | NFR-006, AC-NFR-006, DEC-027, DEC-052, ADR-003, ADR-006, ADR-028, RSK-019, WP-001 |
| Evidence | [WP-001 discovery proposal](../architecture/WP-001-discovery-proposal.md), [trust-boundary map](../architecture/trust-boundaries.md) |

## Context

AEGIS is built by one developer, deployed by one administrator on one host, and must cover many security modules that share assets, assessments, findings, scoring, evidence and audit. VISION.md section 7 selects a modular monolith; DEC-052 asks DEV to validate it.

## Options

1. **Modular monolith, one codebase and one image, with separate worker and scheduler processes** (recommended).
2. Microservices per module. Rejected for now: multiplies deployment, contracts, observability and security boundaries with no demonstrated need, contrary to RSK-019 and the single-host default.
3. Single-process monolith without separate workers. Rejected: long-running DNS checks and report ingestion would block web requests and could not be scaled independently (NFR-006).

## Decision

- One Django project. Each product area (assets, assessments, findings, scoring, email, dns, …) is a Django app with an explicit public service interface. Shared engines live in platform apps and are reused, not copied.
- Modules call each other through those service interfaces, not through another module's models. Enforcement by import-boundary linting is proposed at WP-003 (tool to be chosen then).
- The same image runs `app`, `worker`, `scheduler` and the one-shot `migrate` with different commands.
- PostgreSQL owns durable job records and protected file storage holds file-backed evidence. The broker carries job IDs only. Configuration, TLS material and protected keys retain their separate ownership and recovery requirements.

## Consequences

- Security: one dependency set to patch and scan; one authorisation layer for API and background jobs.
- Operations: fewest services; workers scale by replica count or concurrency.
- Risk: module boundaries can erode in a monolith. Mitigation: explicit service interfaces, boundary lint, PO review of shared-interface changes (AGENTS.md section 6).
- HA readiness: stateless web processes and DB-leased jobs allow more replicas later without a redesign.

## Validation

The disposable shared-image probe served an API, ran migrations, executed Celery tasks and showed Beat startup. Verify product boundary enforcement at WP-003 and worker reliability and scaling at WP-008. Implementation readiness is governed by the WP-001 review.

## Rollback / reversal

Extracting a module into a separate service later stays possible because modules interact through service interfaces and versioned contracts. No data migration is implied by this ADR.
