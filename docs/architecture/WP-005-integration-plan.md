# WP-005 integration plan against the WP-004 candidate (draft, documents only)

Assigned by COORD-20261226-PO-024. Status: plan for PO review. Nothing here is approved for
integration, activation or merge. Product files (`backend/src/aegis/`, `backend/contracts/`,
`deploy/`, `frontend/`) are not touched by this stream.

## Preconditions (all must hold before any product change)

1. WP-004 is integrated and reviewed, and the PO names the integration slot holder (DEC-087).
2. WP-004 supplies the principal state projection `authz.principal_user (id, username,
   is_active, needs_reenrolment)` and takes the binding-set lock (`authz.binding_set`, FOR UPDATE,
   DEC-089) whenever it changes account state. Until then a disable can race a grant; the store's
   revalidation catches it only between prepare and commit.
3. WP-004 supplies the R15 evidence projection `authz.r15_evidence` (one row per account, with its
   enrolment event when present) for the host repair path.
4. WP-006 replaces `DraftAuditSink` with the real audit store, in the same transaction.
5. The PO approves the OpenAPI fragment (`docs/architecture/wp-005-evidence/openapi/`) as a
   separate additive contract revision (ADR-018 decision d/e). `backend/contracts/` stays unchanged
   until then.

## Steps, in order

1. **Database roles at install.** The installer creates `authz_app` and `authz_migration` and
   applies `0001_authz_draft.sql` and `0002_authz_grants.sql` as the owner. Seeding (`seed_registry`)
   runs as the owner. Application and migration connections use their own login credentials and
   do not hold superuser rights. Test: the install check runs one administration call and one
   disposition call as each role.
2. **Policy service.** One module wraps `check_detail`, `LIST_VISIBLE_SQL` and the mutation
   functions. Every protected query uses it; an architecture test fails on any scoped query that
   bypasses it (ADR-018 negative consequence).
3. **Endpoints.** Implement only the operations in the approved fragment. Each returns the
   refusal class named in its `x-refusals`, writes its `x-audit` event, and carries the matrix rows
   in `x-matrix`. Status mapping: 401 not authenticated (inactive, restricted, bad or revoked
   token), 403 permission-denied, 404 not-found (out of scope), 409 concurrent change, 422 refused
   change with the reason class.
4. **Second factor.** Issuance and role or binding changes need a second factor no older than 15
   minutes (ADR-018 b/c; VAL-29 to VAL-31, VAL-38). This is a WP-004 session property, not a store
   parameter (see D6).
5. **Tests on PostgreSQL.** Every open matrix row (98 at 32e887a) becomes an executed test against
   the real endpoints and sessions, with PostgreSQL 18 as in CI. The store traceability file is
   regenerated as rows move to covered.
6. **Latency gate (DEC-030-f).** Re-measure the list and count paths on the reference host at
   1,000 domains, 20 groups and 100,000 findings, with the plans recorded. The provisional target
   is 300 ms p95 for list and aggregate separately. The local sandbox run (paged list 3 ms, count
   163 ms at p95) is not the reference measurement.
7. **Contract and documentation.** Revision after 6 (ADR-018 d/e): metrics and sampled events for
   reads, full audit for administrative and credential actions. Update the stream record and the
   handoff with the evidence.

## Rollback

No data migration exists in the draft beyond the new `authz` schema. Rollback is to disable the
endpoints and leave the schema in place; bindings and tokens are not rewritten. A revoked binding
and a deactivated service account stay revoked by the database rules, so a rollback cannot
reactivate them.

## Stop conditions

Stop and ask the PO if integration would change ADR-018, the identity tables, the session model,
or a shared product file outside the agreed list.

## Open decisions

See `docs/architecture/WP-005-decisions.md`.
