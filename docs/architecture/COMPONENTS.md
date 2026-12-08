# Components

| Component | Owner | Responsibility |
| --- | --- | --- |
| API, identity, authorization, domain inventory and resolver adapter | D1 | Server enforcement, tenant context, verified domain state and contract publication |
| Database, migrations, audit and runtime packaging | D1 | Constraints, role grants, migration procedure, health, backup and restore |
| Browser UI and frontend integration | D2 | Same-origin client, typed API use, tenant cache invalidation, accessibility and design patterns |
| CI frontend jobs and end-to-end harness | D2 | Build and browser evidence, shared-workflow changes coordinated with D1 |
| CI workflow entry point, Compose | D1 | Own shared orchestration and aggregate check identifiers; D2 owns frontend commands called by CI |
| Ingestion, normalization and worker jobs | D1, planned | Provenance, processing bounds and deduplication |
| Analytics, findings, connector UX and external adapters | D2, planned | Operator workflows and integration surfaces under D1 identity, data and egress contracts |

See [interfaces](INTERFACES.md) and [ownership](../coordination/OWNERSHIP.md) for change procedures.
