# WP-005 integration plan against the WP-004 candidate (draft, documents only)

Assigned by COORD-20261226-PO-024, revised for COORD-20261226-PO-028 and DEC-094. Status: plan for
PO review. Nothing here is approved for integration, activation or merge. Product files
(`backend/src/aegis/`, `backend/contracts/`, `deploy/`, `frontend/`) are not touched by this stream.
WP-005 is not accepted: the 98 open matrix rows need the HTTP, UI, export and job layers.

## Preconditions (all must hold before any product change)

1. WP-004 is integrated and reviewed, and the PO names the integration slot holder (DEC-087).
2. WP-004 supplies the principal state projection `authz.principal_user (id, username,
   is_active, needs_reenrolment)` and takes the binding-set lock (`authz.binding_set`, FOR UPDATE,
   DEC-089) whenever it changes account state.
3. WP-004 supplies the R15 evidence projection `authz.r15_evidence` for the host repair path.
4. WP-006 replaces `DraftAuditSink` with the real audit store, in the same transaction.
5. The PO approves the OpenAPI fragment (`docs/architecture/wp-005-evidence/openapi/`, version
   0.2.0-draft) as a separate additive contract revision. `backend/contracts/` stays unchanged
   until then.
6. WP-004 and WP-006 confirm their migration names and numbers. Neither is in the repository yet,
   so the names used below are placeholders.

## Migration order (PO-028 3a)

1. WP-004 identity projections (`authz.principal_user`, `authz.r15_evidence`, the second-factor
   session property). Placeholder name: WP-004 identity migration.
2. WP-006 audit schema (the real audit store that replaces `DraftAuditSink`). Placeholder name:
   WP-006 audit migration.
3. WP-005 authz schema: `0001_authz_draft.sql`, then `0002_authz_grants.sql`, both applied by the
   migration owner in one transaction.
4. Seed the registry (`seed_registry`) as the migration owner.
5. First-administrator binding (see 3c below).

## Database logins (DEC-094 D7, amended)

No new logins are created. The draft roles `authz_app` and `authz_migration` map onto the product's
`aegis_app` (runtime) and `aegis_migrator` (migrations). The runtime role never owns tables. The
host repair path keeps its own separate authority and is not granted to `aegis_app`. This mapping
is a plan item: it is verified only when WP-004 wires it, and the install check runs one
administration call and one disposition call as each role.

## Permission mapping for existing endpoints (PO-028 3b)

Product contract (`backend/contracts/openapi/aegis-api-v1.yaml`, 5 operations) and the rev6 staged
contract (`backend/contracts/openapi/staged/aegis-api-v1.rev6.yaml`, 14 distinct operations).
Every row needs a registry permission or an explicit "no permission" reason. "Session" means the
WP-004 session layer; "public" means no authentication.

| Operation | Method and path | Mapping |
|---|---|---|
| getApiMeta | GET /api/v1/meta | public: static metadata, no permission |
| getAuthCsrf | GET /api/v1/auth/csrf | public: issues the CSRF token, no authority |
| getSetupState | GET /api/v1/setup | public: reports only whether setup is open; WP-004 confirms the fields |
| verifySetupToken | POST /api/v1/setup/token | public with the setup token; WP-004 identity, no registry permission |
| completeSetup | POST /api/v1/setup/complete | public with the setup token; creates the first account; refused unless no usable administrator exists (3c) |
| createSession | POST /api/v1/session | public sign-in; WP-004 identity and rate limit, no registry permission |
| verifySessionSecondFactor | POST /api/v1/session/second_factor | session of the caller; sets the fresh second factor (D6), no registry permission |
| startTotpEnrolment | POST /api/v1/session/totp | session of the caller, own account only; no registry permission |
| confirmTotpEnrolment | POST /api/v1/session/totp/confirm | session of the caller, own account only; no registry permission |
| getCurrentSession | GET /api/v1/session | session of the caller, returns only the caller's own session; no registry permission |
| deleteSession | DELETE /api/v1/session | session of the caller, own session; CSRF required; no registry permission |
| listJobs | GET /api/v1/jobs | `jobs.view`, scoped: out-of-scope jobs are not listed |
| getJob | GET /api/v1/jobs/{job_id} | `jobs.view`, scoped: out of scope or unknown is 404 |
| cancelJob | POST /api/v1/jobs/{job_id}/cancel | `jobs.cancel`, scoped: out of scope or unknown is 404; CSRF required for sessions |

Rule for WP-004 and WP-005: a "no permission" row must still require an authenticated session where
the table says so, and it must not return data outside the caller's own account. Any new
protected operation needs a row here before it is implemented.

## Steps, in order

1. **Database logins and roles at install.** Per the DEC-094 mapping above. The install applies
   the migrations in the migration order, then seeds the registry.
2. **Policy service.** One module wraps `check_detail`, `LIST_VISIBLE_SQL` and the mutation
   functions. Every protected query uses it; an architecture test fails on any scoped query that
   bypasses it.
3. **Endpoints.** Implement only the operations in the approved fragment (PO-028 fragment 0.2.0).
   Errors use the product `Problem` schema with `code` (DEC-094 D5). Status mapping: 401 not
   authenticated, 403 refused (permission-denied, second-factor-stale, csrf-failed,
   service-account-not-permitted), 404 for any out-of-scope or unknown identifier (same answer),
   409 version-changed (role edits need If-Match; a missing If-Match is 428), 422 refused change
   with the refusal class.
4. **Second factor.** Issuance and role or binding changes need a second factor no older than 15
   minutes (ADR-018 b/c; VAL-29 to VAL-31, VAL-38). This is a WP-004 session property, not a store
   parameter (D6).
5. **Tests on PostgreSQL.** Every open matrix row becomes an executed test against the real
   endpoints and sessions, on PostgreSQL 18 as in CI. The store traceability file is regenerated as
   rows move to covered.
6. **Latency gate (DEC-030-f, DEC-094 D9 amended).** Measure the list and count paths on the CI
   runner with recorded plans and data size (1,000 domains, 20 groups, 100,000 findings). The
   provisional target is 300 ms p95 for list and aggregate separately. The release reference host
   belongs to WP-010. The local sandbox run (paged list 3 ms, count 163 ms at p95) is not the
   reference measurement.
7. **Contract and documentation.** Revision after step 6 (ADR-018 d/e): metrics and sampled events
   for reads, full audit for administrative and credential actions. Update the stream record and
   the handoff with the evidence.

## First administrator and upgrade of an existing installation (PO-028 3c)

- A new installation: `completeSetup` writes the first account and its `platform_administrator`
  organisation binding in one transaction, and only when no usable administrator is bound.
- An installation that already has one administrator (an upgrade): that account receives the
  `platform_administrator` organisation binding exactly once and with an audit event. The guard is
  the partial unique index `binding_one_active_organisation_grant` (principal, role, one active
  organisation grant), together with a check under `authz.binding_set` (FOR UPDATE): bind only when
  no usable administrator is bound. The migration runs atomically in one transaction.
- Re-running the upgrade is safe: the second run finds the binding and writes nothing.

## Interrupted upgrade and return to the previous release (PO-028 3d)

- An interrupted upgrade rolls back completely: the transaction holds the schema, the index, the
  registry seed and the administrator binding together, so either all of them are present or none.
- Return to the previous release: the previous release ignores the additive `authz` schema. Bindings
  are not dropped and tokens are not rewritten. A revoked binding and a deactivated service account
  stay revoked by the database rules, so a rollback cannot reactivate them.
- Re-upgrade after a rollback is idempotent: the same guard as in 3c applies.

## Rollback

Disable the WP-005 endpoints and leave the `authz` schema in place. No data is rewritten.

## Stop conditions

Stop and ask the PO if integration would change ADR-018, the identity tables, the session model,
the login model (D7), or a shared product file outside the agreed list.

## Open decisions

See `docs/architecture/WP-005-decisions.md`. DEC-094 has decided D1 to D11 (D5, D7 and D9 amended as
above).
