<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-018 — Scoped RBAC, custom roles and service accounts

| Field | Value |
|---|---|
| Status | **Proposed** (DEV-052, 2026-12-21). Design only under [COORD-20261221-PO-009](../../project/AGENT_COORDINATION.md#coord-20261221-po-009--wp-005-design-assignment); no implementation before a PO decision (DEC-030). |
| Date / proposer | 2026-12-21, DEV |
| Approver | PO (DEC-030; authorisation design is a gated decision, AGENTS.md §6) |
| Related | ADM-004, ADM-005, SEC-006, SEC-007, AC-ADM-004/005, AC-SEC-006/007, RSK-009, ADR-011 (single organisation), ADR-014 (403/404 rule, locked revision 5), ADR-030 (primary policy group), ADR-034 (local identity), DEC-029, DEC-030 |
| Design and evidence | [WP-005 permission design](../architecture/WP-005-permission-design.md); [reference model and synthetic matrix](../architecture/wp-005-evidence/README.md) |

## Repository review

The DECISION_LOG index lists ADR-018 "Scoped RBAC and custom roles" as **Confirmed** for WP-005, but no ADR-018 file existed in `docs/adr/` before this proposal, and no code implements roles: `identity.Account` has no `PermissionsMixin` (ADR-034 D2), and every local account holds the single built-in administrator capability through one predicate that WP-005 replaces (ADR-034). ADR-014 already relies on ADR-018 for the rule that an object outside the caller's scope answers 404, and revision 5 declares `x-aegis-permission` (`jobs.view`, `jobs.cancel`) and `Principal.kind` `user | service_account`. This record turns the confirmed direction into a reviewable design; "Confirmed" in the index is read as the confirmed scope (VISION §8), not as approval of a mechanism.

## Context

VISION §8 requires granular backend-enforced RBAC with domain-group scopes, custom roles, scoped service accounts and seven default roles (platform administrator, security administrator, security analyst, domain manager, compliance auditor, executive viewer, integration administrator). RSK-009 (Critical) is cross-group disclosure through API, search, aggregation, jobs or exports. ADR-011 fixes one organisation. ADR-030 proposes one primary policy group per domain for policy inheritance; this ADR treats policy inheritance and visibility scope separately.

## Decision (proposed)

1. **Relational RBAC in the application**, evaluated on every request from the database: permission registry in code (`resource.action`, each scoped or global), roles (built-in, immutable and versioned with the code; custom roles as stored sets of registry permissions), and role bindings `(principal, role, scope)` where scope is the organisation or a non-empty set of domain groups. Nothing is granted by default.
2. **One policy service** is the only way to obtain authorised data: a capability check (any binding grants the permission, else 403 `permission-denied`) followed by a visibility filter applied inside the database query (objects whose every domain anchor is covered by a granting binding; else 404 `not-found` on detail). List, search, export, aggregate, job and evidence paths all use the same filter; aggregates and counts are computed from the filtered set only.
3. **Scope anchors**: every domain-derived object type declares how it maps to domains (a domain, an asset's domain, a finding's domain, a job's or report's set of target domains). Multi-domain objects use the all-of rule. Objects without a domain anchor (organisation objects: settings, backups, audit) need an organisation-scope binding.
4. **Global permissions** (principal, role, service-account, integration, credential, settings, backup and audit management, system health) are effective only through organisation-scope bindings; a binding that would grant one with group scope is refused at creation.
5. **No escalation**: custom roles, bindings and domain-group membership changes are validated against the actor's own effective permissions and scope; built-in roles cannot be edited; the last organisation-scope platform administrator cannot be removed or deactivated through the API (host recovery stays the break-glass path, ADR-034 D9).
6. **Service accounts** are a second principal kind (no password, no session, no MFA) with mandatory expiry, an owner, bindings restricted to a service-account permission subset, and one or more opaque bearer tokens: 256-bit random secret shown once, only a SHA-256 digest and a short lookup prefix stored, per-token expiry not beyond the account's, immediate revocation, coarse `last_used_at` recorded only after authorisation succeeds (ADR-034 D5 activity rule). Token transport requires a new security scheme in a later contract revision.
7. **Audit**: role, binding, membership, service-account and token lifecycle changes are security events with actor, subject and outcome; no token secret or digest is logged.

## Alternatives considered

| Option | Why not (for v0.1) |
|---|---|
| `django.contrib.auth` groups and model permissions | Global per-model permissions only; no domain-group scope; pulls auth group/permission tables that ADR-034 D2 deliberately avoided. |
| Per-object permissions (e.g. django-guardian) | New dependency; one row per object and principal grows with 1,000 domains × derived objects; aggregates and searches still need a scope filter; stale rows after membership changes. |
| External policy engine (OPA, Cedar, Casbin) | New service or dependency; list/search/aggregate filtering needs partial evaluation into SQL; two places to keep consistent; operational weight against the homelab goal. |
| PostgreSQL row-level security as the primary control | Strong defence in depth, but needs per-request role/claim setup on every connection (WP-002 principals, pooling), complicates migrations and job workers; kept as an optional later hardening (open decision DEC-030-g). |
| Any-of visibility for multi-domain objects | Leaks the other groups' part of a job, report or export; rejected (mutation control in the matrix). |
| Snapshotting permissions into long-lived tokens or jobs | Revocation and membership changes would lag; rejected (R9). |

## Consequences

- Positive: a single, testable enforcement point; immediate effect of revocation and membership changes; no new dependency; compatible with locked revision 5 (permission before visibility, 404 for out-of-scope, no page totals).
- Negative: every protected query joins through the scope tables; the policy service must be used by every future module (enforced by architecture tests: every registered protected operation declares a permission, and queries of scoped models outside the policy service fail a test); 1,000-domain performance must be measured (DEC-030-f).
- Security: RSK-009 mitigation rests on the all-of anchor rule, filter-before-aggregate, re-check at result retrieval and the negative matrix. Service-account tokens add a bearer credential class: theft risk is bounded by scope, expiry and revocation, and requires secret-redaction rules (logs, diagnostics, gitleaks pattern).

## Validation plan

The synthetic matrix (81 scenarios, 11 validation changes) and its reference model are checked now (`check_matrix.py`: expectations agree with the model, traceability complete, four rule-weakening mutations each detected). Implementation will turn every row into an executed test against real endpoints and PostgreSQL, plus performance measurements at 1,000 domains; all are **planned, not executed**.

## Rollback

No schema exists yet. If rejected, the single built-in administrator predicate (ADR-034) stays in place; no data migration is needed.
