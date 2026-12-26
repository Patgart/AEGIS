<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-005 — Scoped roles, service accounts and resource permissions (design)

| Field | Value |
|---|---|
| Status | **Design proposal, revision 2 for PO decision** (DEV-055: F-059 corrected and DEC-030 decisions applied under [COORD-20261222-PO-003](../../project/AGENT_COORDINATION.md#coord-20261222-po-003--wp-005-design-correction); revision 1 DEV-052 under COORD-20261221-PO-009). No runtime change, migration, dependency, credential, route, contract lock, merge or release. |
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
- `scope.authorise` (global; DEC-061 W-6, design only, added by DEV-078 for WP-011): grants
  per-asset assessment authorisation. Organisation-scope bindings only (R4), in the platform and
  security administrator built-in roles, never in the service-account subset (R10), and the
  operation needs a fresh second factor (R13). It grants no target access by itself; wiring
  waits for the registry and delegation review (GLB-05, GLB-06, VAL-40).

### 3.2 Roles

- Seven built-in roles (VISION §8), immutable, versioned with the code; changes arrive with releases and are listed in release notes.
- A built-in role that contains a global permission (platform administrator, security administrator, compliance auditor, integration administrator) can only be bound at organisation scope. A group-scoped variant is a custom role without global permissions.
- Custom roles: a name and a subset of the registry; created and changed only by holders of `roles.manage` (organisation scope) and only with permissions the creator holds (no escalation). **An edit is validated against every existing binding of the role before it is stored (R12, F-059 a):** each binding must stay valid under R4 (no global permission with group scope) and R10 (service-account subset), and the editor needs authority (R11) over each binding's scope for every permission the edit adds. One invalid binding refuses the whole edit; nothing changes. Narrowing is always allowed. A valid edit changes every holder's access at the next request.

### 3.3 Scope, domain groups and anchors

- A binding's scope is the organisation or a non-empty set of domain groups. A principal may hold several bindings; effective access is their union.
- A domain may belong to several groups (membership table); it is covered when any of its groups is in a granting binding's scope. Ungrouped domains are covered only by organisation scope. ADR-030's primary policy group governs policy inheritance only, not visibility.
- **Anchors**: every scoped object type implements one interface, "the set of domains this object belongs to": domain → itself; asset, check result, finding, evidence → their domain; job, report, export → the domains they target or contain (stored with the object when it is created and extended as the content grows). Organisation objects have an empty anchor set.
- **All-of rule**: an object is visible for permission *p* when every anchor domain is covered by the bindings granting *p*. Multi-domain objects never leak the other groups' part.
- **Authority is per named group, not per current member (R11, F-059 b).** An actor may delegate permission *p* over scope *S* only if *S* is the organisation and the actor holds *p* at organisation scope, or *S* is a set of groups each named in one of the actor's own bindings that grant *p* (or the actor holds *p* at organisation scope). The domains a group contains at the moment play no part, so binding on an empty group, or on a group that is filled later, never lets an actor delegate a permission it does not hold over that group (VAL-12, VAL-21, VAL-22). Creating a group needs organisation-scope `domains.manage` and gives nobody authority over it.
- **Membership changes** widen who sees a domain, so adding domain *d* to group *g* needs `domains.manage` authority over *g* itself and over a group that already holds *d* (or organisation scope); see VAL-09/VAL-10/VAL-23. Later memberships apply to every holder of *g* at the next request (LATER-02), which is why only actors with authority over *g* may add them.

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
| R10 | Service accounts only hold `SERVICE_ACCOUNT_PERMISSIONS` (scoped read, triage, assessment run, export, job view/cancel), also after a role edit. |
| R11 | No delegation beyond the issuer: bindings, memberships, role edits and tokens need the actor's own permission with authority over the whole target scope; authority = organisation or the named groups of the actor's granting bindings, independent of current members (F-059). Built-in roles immutable; last organisation-scope platform administrator protected. |
| R12 | A custom role edit revalidates every binding of the role atomically (R4, R10, R11 against the editor for added permissions); refused as a whole otherwise; narrowing always allowed. |
| R13 | Every change needs a user in an `authenticated` session with a second-factor confirmation at most 15 minutes old (DEC-030-c); never a token. |
| R14 | Service-account token issuance and replacement: organisation-scope `service_accounts.manage`, R11 for every permission of every binding of the account, account active and unexpired, lifetime 1 day to the account's remaining lifetime (≤ 365 days). |
| R15 | Migration of existing local accounts: only proven prior administrators get organisation-scope `platform_administrator`; restrictions kept; others unbound and reported (no blanket promotion). |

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
| Issuance | Holders of `service_accounts.manage` (organisation scope) create accounts and tokens from an `authenticated` session (never with a token). Bindings follow R4, R10 and R11: the issuer can only grant permissions and scope they hold. Issuance, token creation and role/binding changes require a second-factor confirmation within the last 15 minutes (DEC-030-c decided, R13). |
| Token replacement (R14) | A new or replacement token is a delegation: the issuer must satisfy R11 for every permission of every binding of the account (an integration administrator without the data permissions cannot mint a token for a data-reading account, VAL-33); the account must be active and unexpired; the lifetime is 1 day to the account's remaining lifetime (VAL-34/35). Replacement never extends the account's expiry. |
| Tokens | Opaque `aegis_sa_<8-char lookup prefix>_<43-char base64url 256-bit secret>`; several per account for rotation; each with its own `expires_at` ≤ the account's; stored: prefix, SHA-256 digest of the whole token, created/expiry/revoked times, coarse `last_used_at` (once a minute, only after authorisation succeeded, ADR-034 D5). Shown once at creation. |
| Transport | `Authorization: Bearer <token>` only; never in URLs, cookies or bodies. A request carrying both a session cookie and a bearer token is refused (400) to avoid ambiguity. Token requests are not subject to CSRF (no ambient credential) but still to origin rules for browsers. Not accepted on identity, session, principal, role, binding, token or settings operations. Needs a new security scheme in a later contract revision (DEC-030-d). |
| Verification | Look up by prefix, constant-time compare of the digest, then account active and not expired, token not revoked or expired, then capability and visibility; every failure is the same 401 (R2). Failed token attempts go through WP-004 D6 admission keyed on the client address (D7). |
| Revocation | Revoke one token, deactivate the account (all tokens) or let them expire; effective at the next request (no cache). In-flight jobs follow §5.6. |
| Secret handling | Never logged; problem details and diagnostics redact the `aegis_sa_` pattern; a gitleaks rule for the pattern; synthetic tokens only in tests; no token in audit events (prefix only). |
| Least scope | Bindings restricted to `SERVICE_ACCOUNT_PERMISSIONS` and to the issuer's scope; no global permissions; review list of accounts with expiry and last use. |

## 7. Audit events (WP-006 sink; ADR-034 D10 interim)

`authz.role.created/changed/deleted`, `authz.binding.added/removed`, `authz.binding.refused` (escalation or R4/R10), `authz.membership.added/removed`, `service_account.created/deactivated/expired`, `service_account.token.issued/revoked/refused` (bounded, prefix only). Each event has actor, subject, scope summary, outcome and request id; no secrets. Administrative and credential actions are audited in full, **refusals included** (DEC-030-e decided). Ordinary denied data reads produce bounded denial metrics (counts by permission and status) plus sampled, sanitised events, not one event per request.

## 8. Compatibility

- **ADR-034:** WP-005 replaces the single administrator predicate. **No blanket promotion (DEC-030, R15):** the data migration binds `platform_administrator` at organisation scope only to accounts with proven prior administrator status (evidence rule E1–E7 below; host recovery is **not** evidence, DEC-030), keeps every restriction as it is (`is_active`, `needs_reenrolment`; the migration changes no credential), binds nothing to any other account and reports those accounts for an explicit decision. It runs only after this evidence check is itself reviewed (MIG-01–MIG-04). `restricted-recovery` sessions keep no permission (only TOTP enrolment, unchanged). Host recovery (D9) never changes bindings; the last-administrator rule (R11) keeps at least one organisation-scope platform administrator; if every administrator binding is lost anyway, a host-only, audited repair (same host-terminal rules as D9) is the only path; it is a separate D9-grade proposal before any implementation, and ordinary host recovery never grants permissions (DEC-030-b decided). Recovery and revocation are interfaces: credential revocation (D9) ends sessions; authorisation changes need no session revocation because they apply at the next request.
- **Revision 5 (locked):** no change. `jobs.view`/`jobs.cancel` map to the registry; 403 before 404; no totals; cursors bound to the principal and re-filtered per page. New operations (roles, bindings, groups, service accounts, tokens) and the bearer scheme go into a later contract revision after DEC-030 (the revision 6 draft is identity-only).
- **ADR-014 idempotency:** replay re-checks permission and visibility (already specified) and applies to service-account callers the same way.

### 8.1 R15 evidence rule (proposal, COORD-20261222-PO-007; not approved)

The migration needs the following columns of the existing identity tables, as the I1–I3c code
writes them (verified on real rows in [r15](wp-005-evidence/r15/README.md)):

| Source | Field | Written by | Value |
|---|---|---|---|
| `identity_securityevent` | `action`, `outcome` | `enrolment.complete` | `enrolment-completed`, `success` |
| | `actor` | same | the new account's id |
| | `target` | same | `token-version:<n>` |
| | `occurred_at` | same | the completion instant (`now`) |
| | `action`, `actor`, `target` | `recovery.commit` (ordinary **and** `--new-admin`) | `host-recovery-completed`, `host`, `<account id>:sessions=<n>` (no creation flag) |
| `identity_enrolmentstate` | `state`, `token_version`, `completed_at` | `enrolment.complete` | `completed`, the version of the token used, the same instant |
| `identity_account` | `created_at`, `is_active`, `needs_reenrolment` | enrolment / recovery `--new-admin` / reset | creation instant; restrictions |

Rule (each step failing leaves **nobody** bound and reports the condition):

- **E1** Only `enrolment-completed` with outcome `success` counts. `host-recovery-completed` never counts, because both recovery paths write the same shape.
- **E2** Exactly one such event. Two or more is `ambiguous`; none is `missing`.
- **E3** The enrolment row is `completed`, and the event target names the row's current token version. Otherwise the result is `superseded`.
- **E4** The event actor is an existing account id. Otherwise the result is `superseded`.
- **E5** That account's `created_at` equals the row's `completed_at` and the event time, and no other account was created at that instant. Otherwise the result is `superseded` (the times differ) or `ambiguous` (more than one account at that instant).
- **E6** Restrictions are kept. A proven account that is inactive or must re-enrol is bound but cannot act until the existing procedures lift the restriction. The migration changes no credential.
- **E7** If nobody is proven, the migration binds nothing and reports `no-administrator`.

**Historic integrity and loss of administrators (to review before any migration):**

- `aegis_app` can still alter events (WP-006 G3), so the evidence is only as trustworthy as the database. The migration should therefore do the following:
  - run as a host operation in maintenance;
  - print the evidence row ids and the decision for the operator to confirm;
  - write its own audit event.
- The enrolment event is subject to the planned 90-day retention. Retention must keep it (like the reset marker, ADR-034 D10), or the migration must run before any retention job exists. Otherwise an older installation ends `missing` and has no administrator.
- `no-administrator` leads only to the DEC-030-b host repair (§8.2), never to recovery.

**Open decisions:**

1. Whether E5 (time equality) stays mandatory. A restore that rewrites timestamps would make the result `superseded` (safe, but more operator repair).
2. The retention exception for `enrolment-completed`.
3. The shape of the host repair command and of its event: proposed in §8.2 (new event actions would be a schema change).

### 8.2 Host-only administrator repair (proposal, COORD-20261222-PO-010; not approved)

DEC-030 (2026-12-22): keep E1–E7 including equal times; distinguish no proven administrator
from a restricted one; never grant through ordinary recovery; separate repair design. The
rules are fixed in a reference model and tested with synthetic scenarios
([repair evidence](wp-005-evidence/repair/README.md)). Nothing is built.

**Command.** `aegisctl identity administrator repair <username>` (O1), with internal form
`python -m identity.admin_repair_cmd`. It has the same host-terminal rules as D9:

- a terminal on stdin and stdout;
- exclusive maintenance;
- the installation id typed back;
- Ctrl-C held while the transaction runs.

**Rules:**

- **H1 Only for no bound administrator.** Refused `administrator-exists` while a usable
  organisation-scope platform administrator is bound. A bound administrator who is
  *restricted* (inactive, or must re-enrol after a key ring reset) is not a loss: refused
  `restricted-administrator`. The operator lifts the restriction with the existing
  procedures (host recovery re-enrols; reactivation), never with a second grant. The R15
  migration's `no-administrator` report (missing, ambiguous or superseded evidence) is the
  normal starting point. The repair does not re-read history.
- **H2 Explicit and host-only.** The target is named by username. The invoker is recorded as
  the kernel login uid (`uid:<n>`), or `uid:unknown` when the login uid is unset or unreadable
  (DEC-030 P1). It is never taken from `SUDO_USER`, `USER` or similar.
- **H3 Target and evidence (DEC-030, 2026-12-22).** The target must exist, be active and carry
  no restriction: `unknown-account`, `target-inactive`, and `target-restricted` for an account
  that must re-enrol. Such an account is recovered first (host recovery), then repaired. The
  repair also needs the recorded R15 disposition of the migration (`no-r15-disposition`),
  valid under D1–D5 (§8.3); the event detail carries its condition and row number.
- **H4 One transaction, revalidated under the lock (F-066, COORD-20261222-PO-012).** The
  preparation's checks are not trusted at the commit. In order:
  1. lock the binding set (`SELECT … FOR UPDATE` on the organisation's binding-set row) and
     the target account row (`FOR UPDATE`, by the id read at preparation);
  2. re-check H1 under the lock: zero bound administrators is the current locked proof
     (`administrator-exists`, `restricted-administrator`), and the binding version must equal
     the one read at preparation (`concurrent-change`, also when a binding was added and
     removed again);
  3. revalidate the target as the *same* account with a stable identity: the row with that
     id still exists (`unknown-account`); its username is unchanged and no other account
     holds the name (`target-changed`: removed and replaced, renamed, or name swapped); it is
     still active (`target-inactive`) and unrestricted (`target-restricted`);
  4. read the newest disposition row and its evidence again (D2–D4); a row other than the one
     read at preparation is `r15-disposition-changed`;
  5. insert the binding;
  6. increment the version;
  7. write the event;
  8. commit.

  Any refusal in steps 2–4 rolls back with no grant and no version step, and writes
  `administrator-repair-refused` with the reason class. Of concurrent repairs, exactly one
  grants.
- **H5 Audit.** The outcome is `administrator-repaired` (subject = account; actor = host
  invoker; detail = the R15 condition) or `administrator-repair-refused` (reason class only).
  The audit write is inside the transaction (F-062 pattern). These two new event actions are a
  schema change and are **not** requested yet.
- **H6 Recovery never grants.** Ordinary host recovery and `--new-admin` change no binding.
- **H7 Last administrator.** An ordinary binding removal (R11/R12) that would leave no usable
  administrator is refused (`last-administrator`). The repair removes nothing.
- **H8** A re-run after a successful repair is `administrator-exists`.

**Decisions (DEC-030, 2026-12-22):** a target that must re-enrol is refused (recover first);
the recorded R15 disposition is required; the two event actions are approved in concept only.
The disposition is a protected, versioned database row, not a host file (DEC-030/032,
2026-12-22; §8.3). **Still open:** the schema of the event actions, the binding set and the
disposition row (no migration).

### 8.3 Recorded R15 disposition (DEC-030/032 and DEC-085; schema not approved)

The PO chose a protected, versioned migration disposition row linked to the evidence and the
installation, so that it stays consistent with a restored database. Rules D1–D5 were
confirmed for design in [DEC-085](https://github.com/Patgart/AEGIS/blob/63e5606ad96d0e78daed7d1e10db91af55a8de1e1f7a9e860fba454e8dc29509/project/DECISION_LOG.md) and are tested in the
[repair model](wp-005-evidence/repair/README.md). Nothing is built.

| Column (sketch) | Content |
|---|---|
| `sequence` | Increasing row number; the newest row governs |
| `rule` | Version of the evidence rule E1–E7, for example `R15/1` |
| `installation` | The installation id |
| `condition` | `proven`, `missing`, `ambiguous` or `superseded` |
| `evidence_event` | Id of the evidence event, if any |
| `evidence_digest` | SHA-256 of the canonical evidence |
| `row_digest` | SHA-256 of the other columns |

- **D1 Restricted, append-only writes.** Only the host migration role inserts. The application
  role may not insert, update or delete, and no role updates or deletes. Recording a row never
  binds anybody; only the migration (R15) and the repair (H4) bind.
- **D2 Provenance.** The row names the installation, rule version and evidence. A row of
  another installation is refused (`r15-disposition-foreign`).
- **D3 Integrity.** The row digest must match, and the rule applied to the current evidence must
  give the recorded condition and event (`r15-disposition-invalid`). The digests are unkeyed:
  they detect corruption and partial edits. Protection against a writer rests on D1.
- **D4 Fail closed when missing or stale.** No row is `no-r15-disposition`. Another rule version
  or changed evidence is `r15-disposition-stale`. The evidence covers the
  `enrolment-completed` events, the enrolment row, and the id and creation time of the accounts
  concerned. It leaves out account restrictions, because recovery lifts those legitimately. The
  way out of a stale row is a new host evaluation, which appends a row and keeps the history.
- **D5 No outside authority.** The repair accepts no condition from its caller, a command
  option or a host file.

**Decided ([DEC-085](https://github.com/Patgart/AEGIS/blob/63e5606ad96d0e78daed7d1e10db91af55a8de1e1f7a9e860fba454e8dc29509/project/DECISION_LOG.md), [COORD-20261226-PO-005](https://github.com/Patgart/AEGIS/blob/63e5606ad96d0e78daed7d1e10db91af55a8de1e1f7a9e860fba454e8dc29509/project/AGENT_COORDINATION.md), 2026-12-26):**

- A stale row may be replaced by a fresh host evaluation, which appends an installation-bound row
  with its own audit event in the same transaction. It is serialised with the repair, which
  revalidates the newest row at commit. An evaluation never grants.
- Retention and paired restore keep the minimum `enrolment-completed` evidence R15 needs, with
  restricted access and no secrets. Other audit data gets no blanket exception.
- Digests detect corruption and confer no authority.

**Required in the schema proposal, as tests against PostgreSQL** (the model cannot prove them):

1. If the audit event cannot be written, the appended row rolls back with it, and the reverse.
2. A repair and an append running concurrently are serialised; the repair never commits against
   a superseded row.
3. Retention keeps the R15 evidence and still removes other expired events.
4. A paired restore brings back the row and its evidence together, and the repair accepts them.
5. The application role cannot insert, update or delete disposition rows.

**Still gated:** schema, database roles, recovery across installations (a different installation
id is refused as foreign) and all implementation.

## 9. Data model sketch (proposal only; no migration in this assignment)

`authz_role(id, name, builtin_key NULL, created_at)`, `authz_role_permission(role_id, permission)` (custom roles; built-ins from code), `authz_binding(id, principal_kind, principal_id, role, scope_kind {org, groups}, created_by, created_at)`, `authz_binding_group(binding_id, group_id)`, `domain_group(id, name)`, `domain_group_member(group_id, domain_id)` (domain table from WP-011), `service_account(...)`, `service_account_token(...)`; indexes for the covered-domain semi-join. Migrations would be additive and reversible while no data exists; the binding data migration for existing accounts is forward-only after release (as identity.0003, DEC-029).

## 10. Verification

The [synthetic matrix](wp-005-evidence/permission-matrix.md) has **96 scenarios and 39 validation changes** (DEV-055; DEV-052 had 81 and 11), each with principal, action, scope/target, path kind and expected result: two disjoint groups (both directions), an ungrouped domain, union of groups, unauthorised (no binding), deactivated, restricted, revoked/expired/unknown token and deactivated service-account principals, list/detail/search/export/aggregate/job/evidence/UI paths, changes between requests (membership move, binding removal, role edit, token revocation, deactivation) and refused escalations. `check_matrix.py` (standard library only, explicit UTF-8 I/O) verifies that the hand-written expectations agree with the reference model (135/135), that every refused change leaves roles, groups, bindings and tokens unchanged, that traceability is complete, and that ten weakened rules are each detected: any-of visibility (9), group-scoped global permission (1), no capability check (28), cached authorisation (11), and since DEV-055 role edit without holder revalidation (F-059 a, 6), non-atomic role edit (9), issuer authority from current members (F-059 b, 3), no fresh second factor (4), token replacement without the issuer check (1), blanket promotion of local accounts (3).

DEV-055 additions (COORD-20261222-PO-003): forbidden service and global role edits (VAL-13/14/15, F059-01), wider holders (VAL-16, ROLE-02), allowed edits (VAL-17/18, ROLE-01), empty group (VAL-12/19/21, LATER-01), overlapping groups (G-O: OVL-01–04, VAL-22), later membership (LATER-02/03, F059-02), group creation (VAL-24/25), empty and unknown scope (VAL-26/27), service accounts and global/domain management (VAL-28), stale second factor (VAL-29/30/31/38), token reissue bounds (VAL-32–39), migration without blanket promotion (MIG-01–04). **All scenarios are planned tests; none has been executed against product code.**

The requirement-to-scenario traceability table is generated with the matrix ([permission-matrix.md § Traceability](wp-005-evidence/permission-matrix.md#traceability-generated)) so it cannot drift from the scenarios; the checker fails when a requirement lacks a positive or a negative scenario.

Implementation-time verification (planned): every matrix row as an API test against PostgreSQL with real sessions and tokens; UI tests for UI rows; architecture tests (§5.9); query-plan and latency measurements with 1,000 domains, 20 groups and 10⁵ findings (DEC-030-f); export/job re-check tests with membership changes during execution.

## 11. DEC-030 proposal (revision 1; PO decision 2026-12-22 recorded in DECISION_LOG, applied in revision 2)

> **DEC-030 — Resource-scoped permissions and aggregation/export filtering (proposed by DEV in DEV-052).** Adopt ADR-018: code-defined permission registry (scoped/global), seven immutable built-in roles, custom roles without escalation, bindings scoped to the organisation or to domain groups, default deny. Enforce through one policy service: capability (403) then visibility (404) in revision 5 order; all-of anchor rule for multi-domain objects; every list, search, export, aggregate, job and evidence path computed over the filtered set inside the query; denied records never counted; stored results re-checked at retrieval. Service accounts as a second principal kind with mandatory expiry, issuer-bounded bindings limited to the service-account permission subset, opaque bearer tokens stored as SHA-256 digests and revocable with effect at the next request. ~~Existing local accounts become organisation-scope platform administrators by data migration.~~ (Rejected by DEC-030: no blanket promotion; replaced by R15.) Evidence before implementation acceptance: the matrix executed against real endpoints, architecture tests, and a 1,000-domain performance measurement.

## 12. Open decisions

Decided by the PO in DEC-030 (2026-12-22); the "Decision" column records the PO text, the rules that apply it are named.

| ID | Question | DEV recommendation (revision 1) / PO decision |
|---|---|---|
| DEC-030-a | Multi-domain objects: all-of (proposed) or partial views (redacted parts)? | All-of now; partial views later per object type if needed. **Decided:** all anchors covered for the same permission (R6). |
| DEC-030-b | Lost all administrators: host-side grant command in O1/WP-005, or only via a fresh enrolment? | Host-side grant with D9 terminal rules. **Decided:** host-only audited repair only when no administrator remains, as a separate D9-grade proposal; never via ordinary recovery. |
| DEC-030-c | Step-up (recent second factor) for service-account issuance and role/binding changes? | Yes, 15 minutes. **Decided** (R13). |
| DEC-030-d | Bearer scheme and new operations in which contract revision? | A revision after the identity revision 6 is locked. **Decided:** separate additive revision. |
| DEC-030-e | Audit denied data requests individually or as metrics? | Metrics plus sampled events. **Decided:** bounded denial metrics and sampled sanitised events for reads; full audit of administrative and credential actions including refusals (§7). |
| DEC-030-f | Performance gate for the scope filter at 1,000 domains (target latency)? | p95 list/aggregate under 300 ms on the reference host. **Decided:** list and aggregate p95 measured separately against a provisional 300 ms at 1,000 domains, 20 groups, 100,000 findings, with documented hardware, load and plans; misses reviewed before acceptance. |
| DEC-030-g | PostgreSQL row-level security as defence in depth? | Revisit after WP-008 workers; not in v0.1. **Decided:** deferred pending WP-008 worker-context evidence. |
| DEC-030-h | Integration administrator issuing service accounts with data permissions they do not hold (VAL-03 refused)? | Keep refused; platform administrator or a combined custom role issues them. **Decided:** reject delegation beyond issuer permissions and explicit scope, including token replacement; revalidate all holders on role edit; service subset mandatory (R11, R12, R14). |
| DEC-030-i | Domain in several groups (union, proposed) or exactly one group? | Union; membership changes guarded (VAL-09/10). **Decided:** union, deduplicated (OVL-01–04). |

## 13. Risks and gaps

- Nothing is implemented or executed against the product; the reference model can share a misconception with the expectations (mitigated by hand-written expectations and mutation controls, not eliminated).
- Domains and anchors depend on WP-011/012; each future object type must implement the anchor interface correctly (architecture tests planned).
- Bearer tokens are a new credential class; their contract, admission and redaction rules need PO and later specialist review.
- Performance of the all-of anti-join at scale is unmeasured.
