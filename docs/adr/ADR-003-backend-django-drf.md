# ADR-003 — Python, Django and Django REST Framework backend with pinned supported versions

| Field | Value |
|---|---|
| Status | **Proposed**, revision 2 (revisions requested on 2026-12-14; resubmitted for PO re-review) |
| Date / proposer | 2026-12-14, DEV |
| Approver | PO disposition pending corrected discovery evidence. See [DEC-027](../../project/DECISION_LOG.md#dec-027--wp-001-discovery-review). |
| Related | DEC-026, DEC-027, DEC-052, NFR-006, SEC-009, SEC-010, ADR-001, ADR-014, WP-001, WP-003 |
| Evidence | [WP-001 discovery proposal](../architecture/WP-001-discovery-proposal.md) sections 3–5; [probe logs](../architecture/wp-001-evidence/logs/) |

## Context

The baseline names Python, Django and DRF. DEC-027 requires supported versions, compatibility and licence evidence before pinning.

## Options

| Option | Support horizon | Evidence |
|---|---|---|
| **A. Python 3.14 + Django 6.1, upgrade to 6.2 LTS once released** (DEV recommendation) | 6.1 security support to Dec 2027; 6.2 LTS to Apr 2030 | Clean replay at `425af2b24a48` on the tuple below: build, check, migrate, migration drift, OpenAPI validation, API request, pip-audit all pass. `django-celery-beat` 2.9.0 not installable (`Django<6.1`). |
| B. Python 3.14 + Django 5.2 LTS | Security support to Apr 2028 | Same replay, same tuple, identical results. `django-celery-beat` installable. Upgrade to 6.2 crosses three feature releases. |
| C. Python 3.13 | Python EOL Oct 2029 | Superseded: PO accepted Python 3.14 (DEC-027 D-01). |
| D. Different framework | — | Not proposed; contradicts the approved baseline. |

Common replay tuple: Python 3.14.11, DRF 3.18.3, Celery 5.7.0, Kombu 5.7.0, redis-py 8.2.0, psycopg 3.3.10 (binary wheel), drf-spectacular 0.30.0, Gunicorn 27.0.1, PostgreSQL 18.7. See [proposal section 5.1](../architecture/WP-001-discovery-proposal.md#51-backend-django-61-and-52-lts-on-the-same-tuple).

## Decision (proposed)

**Scope of this ADR (bootstrap, WP-001):** Python runtime line (accepted by PO, D-01), the Django line (D-02, open) and the pinning method (hash-locked, exact top-level pins; D-09 approved). Option A, with the support and upgrade plan in proposal section 6.1.

**Explicitly not decided here (later packages):**

| Dependency | Decided at | Why |
|---|---|---|
| DRF and OpenAPI generator (drf-spectacular) | WP-003 (D-03) | API contract work; generator does not declare Django 6.1 support |
| PostgreSQL driver packaging (`psycopg[c]` vs binary wheel) | WP-002 (D-04) | Bundled libraries, patch ownership and notices (proposal section 4.2) |
| WSGI server and production image | WP-002 | Deployment design |
| Celery, Kombu, broker client, scheduler | WP-008/015 (D-06) | Durable job design under DEC-033 |

The replay tuple above is evidence that these candidates are mutually compatible with the chosen Django line, not an adoption of them.

## Consequences

- Security: exact pins and hash-checked installs reduce substitution risk (RSK-018). Supported lines receive security fixes through the planned window only if the upgrade plan is executed.
- Licensing: Django and the Python runtime are permissive (BSD-3-Clause, PSF-2.0). Licence screening of later-package dependencies is in proposal section 4 and is not settled by this ADR.
- Maintenance: a forward upgrade to 6.2 LTS must finish before the chosen line's security support ends (Dec 2027 for 6.1, Apr 2028 for 5.2). From 2028 Django moves to annual releases.

## Validation

Done: clean-checkout replay of options A and B (logs `replay-425af2b/10-backend-*.log`, `11-pip-audit-*.log`). To do after approval: project skeleton with pinned Django in CI with tests, lint and types (WP-001 implementation); deploy checks clean (WP-003/004); deprecation-warning run against 6.2 when released.

## PO review disposition

Python 3.14 is accepted as the bootstrap runtime line. The Django recommendation must be supported by clean, correctly scoped evidence and a concrete supported-version maintenance plan. Reconcile this draft's package list and validation claims with the reviewed bootstrap scope. DRF/OpenAPI adoption and production driver/image choices remain with WP-003 and WP-002 respectively. See [COORD-20261214-PO-003](../../project/AGENT_COORDINATION.md#coord-20261214-po-003--wp-001-discovery-review-and-correction-assignment).

## Rollback / reversal

Option B can be adopted by changing pins before any product migration exists. After product migrations exist, a downgrade is not supported; only forward upgrades are planned.
