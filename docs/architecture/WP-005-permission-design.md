<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-005 — Scoped roles, service accounts and resource permissions (design)

| Field | Value |
|---|---|
| Status | **Design proposal for PO decision** (DEV-052). Assignment [COORD-20261221-PO-009](../../project/AGENT_COORDINATION.md#coord-20261221-po-009--wp-005-design-assignment), sequenced by COORD-20261221-PO-012. No runtime change, migration, dependency, credential, route, contract lock, merge or release. |
| ADR | [ADR-018 (Proposed)](../adr/ADR-018-scoped-rbac-and-service-accounts.md) |
| Decision requested | DEC-030 (resource-scoped permissions and aggregation/export filtering), proposal in §11 |
| Requirements | ADM-004, ADM-005; anchors SEC-006, SEC-007; AC-ADM-004/005, AC-SEC-006/007; RSK-009 |
| Inputs | ADR-034 (WP-004 I1–I3b accepted in isolation), ADR-014 and locked contract revision 5, ADR-011, ADR-030, VISION §8 |
| Evidence | [wp-005-evidence](wp-005-evidence/README.md): reference model, synthetic matrix, checker |

## 1. Scope

In: the permission registry, default and custom roles, domain-group scope, the object-visibility contract for every data path (list, detail, search, export, aggregate, job, evidence, UI), service accounts and their tokens (issuance, least scope, secret handling, expiry, revocation, audit), interfaces to WP-004 recovery and revocation, compatibility with ADR-034 and revision 5, the planned negative test matrix.

Out: implementation, schema, the domain and asset model itself (WP-011/012 provide domains; this design defines the anchor interface they must implement), approvals and separation of duties for sensitive actions (VISION §8, later package), SSO/external identity (v0.6), PostgreSQL row-level security (open decision).

## 2. Repository review (ADR-018 against the repository)

| Item | Finding |
|---|---|
| ADR-018 | Listed "Confirmed" in DECISION_LOG §4 but no file in `docs/adr/`; written now as Proposed. |
| Identity | `identity.Account` (UUID id, folded username, `credential_version`, `is_active`, no `PermissionsMixin`); sessions in `SessionRecord` with level `authenticated` or `restricted-recovery`; host recovery revokes sessions and contexts (ADR-034 D9). Every account currently has the single built-in administrator capability. |
| Contract revision 5 (locked) | `x-aegis-permission` on `listJobs`/`getJob` (`jobs.view`) and `cancelJob` (`jobs.cancel`); evaluation order authentication → CSRF → permission → visibility → idempotency → state; out-of-scope = 404 `not-found`; pages have no totals; cursors bound to the principal; `Principal.kind` open enum `user`, `service_account`; only the `session` security scheme. |
| ADR-014 | 403 `permission-denied` when the permission is missing; 404 for an object outside scope; idempotent replay re-evaluates authorisation (revoked permission → 403, changed scope → 404). "API tokens and service accounts: not declared." |
| Test fixtures | `tests/api/boundary_fixtures.py` uses a test-only permission policy for the boundary; WP-005 replaces it with the real policy service. |
| Domains | No domain, group or asset model yet (WP-011/012). |

## 3. Model

### 3.1 Permissions

A closed registry in code: `resource.action`, each **scoped** (evaluated per domain anchor) or **global** (organisation objects; organisation-scope bindings only). The proposal and the built-in role table are generated in [permission-matrix.md](wp-005-evidence/permission-matrix.md#built-in-roles-registry-proposal) from `permission_model.py`. Notable choices:

- `evidence.sensitive.view` separate from `evidence.view` (RUF and other sensitive report content, VISION §8 privacy).
- `jobs.view` / `jobs.cancel` match revision 5 exactly.
- Search has no own permission: each result type is filtered by its view permission.
- `aggregates.view` lets executive viewers see scores and counts without detail records.

### 3.2 Roles

- Seven built-in roles (VISION §8), immutable, versioned with the code; changes arrive with releases and are listed in release notes.
- A built-in role that contains a global permission (platform administrator, security administrator, compliance auditor, integration administrator) can only be bound at organisation scope. A group-scoped variant is a custom role without global permissions.
- Custom roles: a name and a subset of the registry; created and changed only by holders of `roles.manage` and only with permissions the creator holds (no escalation). Changing a custom role changes every holder's access at the next request.

### 3.3 Scope, domain groups and anchors

- A binding's scope is the organisation or a non-empty set of domain groups. A principal may hold several bindings; effective access is their union.
- A domain may belong to several groups (membership table); it is covered when any of its groups is in a granting binding's scope. Ungrouped domains are covered only by organisation scope. ADR-030's primary policy group governs policy inheritance only, not visibility.
- **Anchors**: every scoped object type implements one interface, "the set of domains this object belongs to": domain → itself; asset, check result, finding, evidence → their domain; job, report, export → the domains they target or contain (stored with the object when it is created and extended as the content grows). Organisation objects have an empty anchor set.
- **All-of rule**: an object is visible for permission *p* when every anchor domain is covered by the bindings granting *p*. Multi-domain objects never leak the other groups' part.
- **Membership changes** widen who sees a domain, so adding domain *d* to group *g* needs `domains.manage` covering *d* and every domain of *g* and a binding naming *g* (or organisation scope); see VAL-09/VAL-10.

## 4. Rules (R1–R11)

The rules are stated precisely in [`permission_model.py`](wp-005-evidence/permission_model.py) and summarised here:

| Rule | Statement |
|---|---|
| R1/R2 | No session or token → 401. Inactive user, `restricted-recovery` session, revoked/expired/unknown token, inactive or expired service account → 401 (same answer, no oracle). |
| R3 | Default deny: permissions only through bindings. |
| R4 | Global permissions only through organisation-scope bindings; refused at binding creation otherwise. |
| R5 | Capability: the permission in any binding, else 403 `permission-denied`, before any object lookup (revision 5 order). |
| R6 | Visibility: all-of anchors covered by the granting bindings; organisation scope covers everything. |
| R7 | Detail/cancel/evidence/result retrieval of an invisible object → 404 `not-found`, same as missing. |
| R8 | Collections, searches, exports and aggregates over visible objects only; denied records never in counts; a domain in several groups counts once. |
| R9 | Authorisation is read from the database on every request; stored results are re-checked at retrieval against the anchors of their content. |
| R10 | Service accounts only hold `SERVICE_ACCOUNT_PERMISSIONS` (scoped read, triage, assessment run, export, job view/cancel). |
| R11 | No escalation for custom roles, bindings and memberships; built-in roles immutable; last organisation-scope platform administrator protected. |

## 5. Enforcement architecture

1. **Policy service** (`authz` app, proposal): `capability(principal, p)`, `visible(queryset, principal, p)`, `check_object(principal, p, obj)` and `anchors_of(obj)`. Views and services never filter scoped models themselves.
2. **Query filter**: `visible()` adds a semi-join to the covered domains of the granting bindings and an anti-join excluding objects with any uncovered anchor (all-of), so pagination, search and aggregates work on the filtered set inside PostgreSQL. Live-keyset pages (revision 5) stay correct because visibility is part of the query of each page.
3. **Request order** as revision 5: authentication → CSRF (sessions only) → permission (403) → visibility (404) → idempotency → state. Idempotent replays re-run both checks (ADR-014).
4. **Aggregates and dashboards**: computed from the filtered set per request, or from per-domain materialisations combined over the caller's covered domains (never per-group sums, which double count shared domains).
5. **Search**: one query per result type, each through `visible()`; suggestions and facet counts from the same filtered set.
6. **Exports and asynchronous jobs**: the job stores the requesting principal and the anchors of its targets; the worker re-checks capability and visibility when it starts and filters content with the principal's current scope; the result stores the anchors of what it actually contains; retrieval re-checks permission and all-of visibility (R9). A principal that loses access gets 404 for the old result; a deactivated principal's queued jobs are cancelled and running ones have their results withheld.
7. **Evidence and files** (ADR-024 later): served only through an authorised endpoint that resolves the evidence's anchor; no direct file URLs.
8. **UI parity**: the frontend calls the same operations; navigation follows a capability summary from the API, but hiding an entry is never the control (UI-01–UI-03).
9. **Architecture tests** (planned): every registered protected operation declares `x-aegis-permission` from the registry; scoped model managers refuse unfiltered queries outside the policy service in tests; a contract rule keeps 404 for out-of-scope objects.

## 6. Service accounts (ADM-005)

| Aspect | Proposal |
|---|---|
| Principal | `ServiceAccount`: UUID id, name, description, owner (the creating user, for audit), `is_active`, mandatory `expires_at` (default 90 days, maximum 365), created/updated times. No password, session, MFA or recovery. `Principal.kind = service_account` (revision 5). |
| Issuance | Holders of `service_accounts.manage` (organisation scope) create accounts and tokens from an `authenticated` session (never with a token). Bindings follow R4, R10 and R11: the issuer can only grant permissions and scope they hold. Proposed: issuance and token creation require a second-factor confirmation within the last 15 minutes (DEC-030-c). |
| Tokens | Opaque `aegis_sa_<8-char lookup prefix>_<43-char base64url 256-bit secret>`; several per account for rotation; each with its own `expires_at` ≤ the account's; stored: prefix, SHA-256 digest of the whole token, created/expiry/revoked times, coarse `last_used_at` (once a minute, only after authorisation succeeded, ADR-034 D5). Shown once at creation. |
| Transport | `Authorization: Bearer <token>` only; never in URLs, cookies or bodies. A request carrying both a session cookie and a bearer token is refused (400) to avoid ambiguity. Token requests are not subject to CSRF (no ambient credential) but still to origin rules for browsers. Not accepted on identity, session, principal, role, binding, token or settings operations. Needs a new security scheme in a later contract revision (DEC-030-d). |
| Verification | Look up by prefix, constant-time compare of the digest, then account active and not expired, token not revoked or expired, then capability and visibility; every failure is the same 401 (R2). Failed token attempts go through WP-004 D6 admission keyed on the client address (D7). |
| Revocation | Revoke one token, deactivate the account (all tokens) or let them expire; effective at the next request (no cache). In-flight jobs follow §5.6. |
| Secret handling | Never logged; problem details and diagnostics redact the `aegis_sa_` pattern; a gitleaks rule for the pattern; synthetic tokens only in tests; no token in audit events (prefix only). |
| Least scope | Bindings restricted to `SERVICE_ACCOUNT_PERMISSIONS` and to the issuer's scope; no global permissions; review list of accounts with expiry and last use. |

## 7. Audit events (WP-006 sink; ADR-034 D10 interim)

`authz.role.created/changed/deleted`, `authz.binding.added/removed`, `authz.binding.refused` (escalation or R4/R10), `authz.membership.added/removed`, `service_account.created/deactivated/expired`, `service_account.token.issued/revoked/refused` (bounded, prefix only). Each event has actor, subject, scope summary, outcome and request id; no secrets. Denied data requests are not audited per request (volume); 403/404 counts go to metrics (open decision DEC-030-e).

## 8. Compatibility

- **ADR-034:** WP-005 replaces the single administrator predicate. Migration proposal: one data migration binds every existing local account to `platform_administrator` at organisation scope, so I1–I3b installations keep working. `restricted-recovery` sessions keep no permission (only TOTP enrolment, unchanged). Host recovery (D9) never changes bindings; the last-administrator rule (R11) keeps at least one organisation-scope platform administrator; if every administrator binding is lost anyway, a host-side grant (`aegisctl` with the same host-terminal rules as D9) is the only repair (DEC-030-b). Recovery and revocation are interfaces: credential revocation (D9) ends sessions; authorisation changes need no session revocation because they apply at the next request.
- **Revision 5 (locked):** no change. `jobs.view`/`jobs.cancel` map to the registry; 403 before 404; no totals; cursors bound to the principal and re-filtered per page. New operations (roles, bindings, groups, service accounts, tokens) and the bearer scheme go into a later contract revision after DEC-030 (the revision 6 draft is identity-only).
- **ADR-014 idempotency:** replay re-checks permission and visibility (already specified) and applies to service-account callers the same way.

## 9. Data model sketch (proposal only; no migration in this assignment)

`authz_role(id, name, builtin_key NULL, created_at)`, `authz_role_permission(role_id, permission)` (custom roles; built-ins from code), `authz_binding(id, principal_kind, principal_id, role, scope_kind {org, groups}, created_by, created_at)`, `authz_binding_group(binding_id, group_id)`, `domain_group(id, name)`, `domain_group_member(group_id, domain_id)` (domain table from WP-011), `service_account(...)`, `service_account_token(...)`; indexes for the covered-domain semi-join. Migrations would be additive and reversible while no data exists; the binding data migration for existing accounts is forward-only after release (as identity.0003, DEC-029).

## 10. Verification

The [synthetic matrix](wp-005-evidence/permission-matrix.md) has **81 scenarios and 11 validation changes**, each with principal, action, scope/target, path kind and expected result: two disjoint groups (both directions), an ungrouped domain, union of groups, unauthorised (no binding), deactivated, restricted, revoked/expired/unknown token and deactivated service-account principals, list/detail/search/export/aggregate/job/evidence/UI paths, changes between requests (membership move, binding removal, role edit, token revocation, deactivation) and refused escalations. `check_matrix.py` (standard library only) verifies that the hand-written expectations agree with the reference model (92/92), that traceability is complete, and that four weakened rules (any-of visibility, group-scoped global permission, no capability check, cached authorisation) are each detected (8, 1, 19 and 9 scenarios). **All scenarios are planned tests; none has been executed against product code.**

The requirement-to-scenario traceability table is generated with the matrix ([permission-matrix.md § Traceability](wp-005-evidence/permission-matrix.md#traceability-generated)) so it cannot drift from the scenarios; the checker fails when a requirement lacks a positive or a negative scenario.

Implementation-time verification (planned): every matrix row as an API test against PostgreSQL with real sessions and tokens; UI tests for UI rows; architecture tests (§5.9); query-plan and latency measurements with 1,000 domains, 20 groups and 10⁵ findings (DEC-030-f); export/job re-check tests with membership changes during execution.

## 11. DEC-030 proposal (for the PO to decide)

> **DEC-030 — Resource-scoped permissions and aggregation/export filtering (proposed by DEV in DEV-052).** Adopt ADR-018: code-defined permission registry (scoped/global), seven immutable built-in roles, custom roles without escalation, bindings scoped to the organisation or to domain groups, default deny. Enforce through one policy service: capability (403) then visibility (404) in revision 5 order; all-of anchor rule for multi-domain objects; every list, search, export, aggregate, job and evidence path computed over the filtered set inside the query; denied records never counted; stored results re-checked at retrieval. Service accounts as a second principal kind with mandatory expiry, issuer-bounded bindings limited to the service-account permission subset, opaque bearer tokens stored as SHA-256 digests and revocable with effect at the next request. Existing local accounts become organisation-scope platform administrators by data migration. Evidence before implementation acceptance: the matrix executed against real endpoints, architecture tests, and a 1,000-domain performance measurement.

## 12. Open decisions

| ID | Question | DEV recommendation |
|---|---|---|
| DEC-030-a | Multi-domain objects: all-of (proposed) or partial views (redacted parts)? | All-of now; partial views later per object type if needed. |
| DEC-030-b | Lost all administrators: host-side grant command in O1/WP-005, or only via a fresh enrolment? | Host-side grant with D9 terminal rules. |
| DEC-030-c | Step-up (recent second factor) for service-account issuance and role/binding changes? | Yes, 15 minutes. |
| DEC-030-d | Bearer scheme and new operations in which contract revision? | A revision after the identity revision 6 is locked. |
| DEC-030-e | Audit denied data requests individually or as metrics? | Metrics plus sampled events. |
| DEC-030-f | Performance gate for the scope filter at 1,000 domains (target latency)? | p95 list/aggregate under 300 ms on the reference host. |
| DEC-030-g | PostgreSQL row-level security as defence in depth? | Revisit after WP-008 workers; not in v0.1. |
| DEC-030-h | Integration administrator issuing service accounts with data permissions they do not hold (VAL-03 refused)? | Keep refused; platform administrator or a combined custom role issues them. |
| DEC-030-i | Domain in several groups (union, proposed) or exactly one group? | Union; membership changes guarded (VAL-09/10). |

## 13. Risks and gaps

- Nothing is implemented or executed against the product; the reference model can share a misconception with the expectations (mitigated by hand-written expectations and mutation controls, not eliminated).
- Domains and anchors depend on WP-011/012; each future object type must implement the anchor interface correctly (architecture tests planned).
- Bearer tokens are a new credential class; their contract, admission and redaction rules need PO and later specialist review.
- Performance of the all-of anti-join at scale is unmeasured.
