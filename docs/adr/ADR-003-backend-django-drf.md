# ADR-003 — Python, Django and Django REST Framework backend with pinned supported versions

| Field | Value |
|---|---|
| Status | **Proposed** (revisions requested on 2026-12-14) |
| Date / proposer | 2026-12-14, DEV |
| Approver | PO disposition pending corrected discovery evidence. See [DEC-027](../../project/DECISION_LOG.md#dec-027--wp-001-discovery-review). |
| Related | DEC-026, DEC-027, DEC-052, NFR-006, SEC-009, SEC-010, ADR-001, ADR-014, WP-001, WP-003 |
| Evidence | [WP-001 discovery proposal](../architecture/WP-001-discovery-proposal.md) sections 3–5; [probe logs](../architecture/wp-001-evidence/logs/) |

## Context

The baseline names Python, Django and DRF. DEC-027 requires supported versions, compatibility and licence evidence before pinning.

## Options

| Option | Support horizon | Notes |
|---|---|---|
| **A. Python 3.14 + Django 6.1, then 6.2 LTS** (recommended) | 6.1 extended support to Dec 2027; 6.2 LTS to Apr 2030; Python 3.14 to Oct 2030 | Probed end to end. `django-celery-beat` 2.9.0 is incompatible (`Django<6.1`); not needed if schedules are AEGIS data. One feature-release hop to the next LTS. |
| B. Python 3.14 + Django 5.2 LTS | Extended support to Apr 2028 | Resolves with the same stack and with `django-celery-beat`. Later upgrade to 6.2 crosses 6.0, 6.1, 6.2 deprecations. |
| C. Python 3.13 instead of 3.14 | Python 3.13 to Oct 2029 (security-only already) | Probed: check, migrate and OpenAPI pass. Shorter horizon. |
| D. Different framework (e.g. FastAPI + SQLAlchemy) | — | Not proposed: loses Django's admin-grade auth, sessions, CSRF, migrations and i18n that v0.1 needs; contradicts the approved baseline. |

## Decision (proposed)

Option A with: Django REST Framework 3.18.x, drf-spectacular 0.30.x for OpenAPI (Django 6.1 support not declared upstream; protect with schema contract tests), psycopg 3.3.x, Gunicorn 27.x, exact pins in `pyproject.toml`, hashes in `uv.lock`, image install via `pip --require-hashes`.

## Consequences

- Security: supported versions receive security fixes through the planned window; hash-locked installs reduce supply-chain substitution risk (RSK-018).
- Licensing: all probed runtime packages are permissive except psycopg (LGPL-3.0-only), which is compatible with AGPL-3.0-only when notices are shipped.
- Maintenance: a Django 6.2 upgrade must be scheduled before December 2027. The annual Django release cycle starting 2028 should be reflected in the update policy.

## Validation

Done (probe): build on 3.14.11 and 3.13.18, `check`, `migrate` on PostgreSQL 18.7, no migration drift, OpenAPI validation, API request through Gunicorn and Caddy, `pip-audit` clean. To do after approval: real project skeleton in CI with tests, lint and types (WP-001 implementation), deploy checks clean (WP-003/004).

## PO review disposition

Python 3.14 is accepted as the bootstrap runtime line. The Django recommendation must be supported by clean, correctly scoped evidence and a concrete supported-version maintenance plan. Reconcile this draft's package list and validation claims with the reviewed bootstrap scope. DRF/OpenAPI adoption and production driver/image choices remain with WP-003 and WP-002 respectively. See [COORD-20261214-PO-003](../../project/AGENT_COORDINATION.md#coord-20261214-po-003--wp-001-discovery-review-and-correction-assignment).

## Rollback / reversal

Option B can be adopted by changing pins before any product migration exists. After product migrations exist, a downgrade is not supported; only forward upgrades are planned.
