# Identity and tenant isolation design (ADR-0002 proposal)

Status: **Approved** by the human project owner on 2026-12-08 with decisions D1–D6 as recommended. **Implemented in WP-003**; PO re-review findings (PO-003) addressed by migrations `0003_active_admin_invariant` and `0004_tenant_create_disable_race` (PO-005). [ADR-0002](../decisions/ADR-0002.md) records the approval. Section 13 records the member-assignment decision of the same day.

The body below describes the implemented design. It differs from the original proposal in four places:

- **CSRF token** is derived from the session token (`SHA-256("aegis-csrf-v1:" + token)`), not stored. It needs no storage, it changes with every session, and it cannot be computed without the HttpOnly cookie. `sessions` has no `csrf_hash` column.
- **Last-admin serialization** uses a transaction-scoped advisory lock keyed on the tenant id instead of `SELECT … FOR UPDATE` on the tenant row. This gives the same serialization without granting the runtime role UPDATE on `tenants`. All membership writes go through that lock.
- **Admin invariant counts active accounts** (section 8). A disabled tenant admin no longer counts as the remaining admin, and disabling an account is refused when it would leave a tenant, or the instance, without an active administrator.
- **Operator CLI** (`python -m app.cli`) authenticates an instance administrator with `--as <login>` and a password on stdin. `recover-admin` (migrator credentials, run in the `migrate` service) is the break-glass path; see [BACKUP_RESTORE.md](../operations/BACKUP_RESTORE.md#lost-administrator-recover-admin).

ADR-0002 asks for: a scoped design, role grants, last-admin race handling, membership revocation model and planned PostgreSQL evidence. Each has a section below. Decisions that need PO approval are collected at the end.

## 1. Summary

Shared tables with a `tenant_id` column, application-level authorization on every request, and PostgreSQL row-level security (RLS) as a second, independent filter. The API sets the caller's account and tenant as **transaction-local** settings after it has validated the session and membership. If the application forgets a predicate, RLS still returns no foreign rows; if the context is missing, RLS returns no tenant rows at all. Pre-authentication lookups (login, session resolution) go through two narrow `SECURITY DEFINER` functions instead of giving the runtime role read access to credentials.

RLS here protects against application *bugs*, not against a compromised API process: the runtime role can set its own context settings. That limit is stated so that nobody relies on RLS for more than it gives.

## 2. Roles and capabilities

Two scopes. Instance roles are a property of the account; tenant roles are a property of a membership. An instance admin has **no implicit tenant access**: they must hold a membership like anyone else (recommended; see decision D2).

| Capability | Instance admin | Tenant admin | Viewer |
| --- | --- | --- | --- |
| Create tenants and local accounts (operator CLI in Phase 1) | yes | – | – |
| Read own session and memberships (`GET /api/v1/session`) | yes | yes | yes |
| List memberships of the tenant | via membership | yes | yes |
| Add / change role / remove membership | via membership | yes | – |
| Read domains (WP-004) | via membership | yes | yes |
| Create domain, issue challenge, verify (WP-004) | via membership | yes | – |
| Read tenant audit events (`audit:read` reserved; no endpoint until Phase 5, operator procedure in [BACKUP_RESTORE.md](../operations/BACKUP_RESTORE.md#reading-the-audit-trail)) | via membership | yes | – |

Permissions are evaluated as named capabilities (`memberships:read`, `memberships:manage`, `domains:read`, `domains:manage`, `audit:read`, `instance:manage`) mapped from roles in one table in code, so finer roles later do not change endpoint code. `GET /api/v1/session` returns the capability list per membership for the UI (UI visibility only; the server re-checks every call).

## 3. Data model (Phase 1 identity subset)

| Table | Tenant-scoped | Key columns and constraints |
| --- | --- | --- |
| `accounts` | no | `id uuid`, `login citext UNIQUE` (normalized, NFKC + lowercase), `password_hash text`, `is_instance_admin bool`, `disabled_at`, `password_changed_at` |
| `tenants` | self | `id uuid`, `name`, `created_at`. Public identifier = `id` (random UUIDv4, never authorization) |
| `memberships` | yes | `(tenant_id, account_id)` PK, `role` CHECK in (`tenant_admin`, `viewer`), FK to tenants and accounts |
| `sessions` | no | `id uuid`, `token_hash bytea UNIQUE`, `account_id`, `created_at`, `last_seen_at`, `expires_at`, `revoked_at` |
| `login_attempts` | no | `(login, source)`, `failures`, `locked_until` |
| `instance_state` | no | single row (`id = 1` CHECK), `bootstrapped_at` |

Every later tenant-owned table carries `tenant_id NOT NULL`, a `UNIQUE (tenant_id, id)`, and child tables reference parents with composite FKs `(tenant_id, parent_id) → parent(tenant_id, id)`, so a row can never point at another tenant's parent even if application code passes the wrong id. Indexes lead with `tenant_id`.

## 4. Database grants and RLS

Builds on the WP-001 role model (migrator owns everything, runtime has DML via default privileges and owns nothing).

- `ALTER TABLE … ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` on every tenant-scoped table.
- Context is read with a helper that turns "unset" into NULL. Verified on PostgreSQL 16: after a transaction that used `set_config(…, true)` ends, `current_setting('aegis.tenant_id', true)` returns `''`, not NULL, on the same pooled connection. A plain `::uuid` cast would then raise an error instead of returning no rows. Hence:

  ```sql
  CREATE FUNCTION aegis.ctx_tenant() RETURNS uuid LANGUAGE sql STABLE
    AS $$ SELECT NULLIF(current_setting('aegis.tenant_id', true), '')::uuid $$;
  CREATE POLICY tenant_isolation ON aegis.memberships
    USING (tenant_id = aegis.ctx_tenant())
    WITH CHECK (tenant_id = aegis.ctx_tenant());
  ```

  With no context the comparison is NULL, so no row is visible or writable.
- `memberships` gets a second, read-only policy `account_id = aegis.ctx_account()` so the API can list the caller's own memberships across tenants (needed to build `GET /session` and to authorize a tenant before setting tenant context).
- The runtime role gets **no** privileges on `accounts.password_hash`, `sessions` or `login_attempts`. It reaches them only through:
  - `aegis.auth_lookup(login)` → `(account_id, password_hash, disabled)` for verification in Python;
  - `aegis.session_resolve(token_hash, idle_seconds)` → `(session_id, account_id, expires_at)` for a live, unexpired, unrevoked session, also bumping `last_seen_at`;
  - `aegis.session_create / session_revoke` and `login_locked_until / login_failed / login_succeeded` for session and throttling state;
  - `aegis.bootstrap_admin / account_create / account_set_password / account_set_disabled / tenant_create` for the operator CLI; each checks that the acting account is an active instance administrator (or the one-time bootstrap condition).

  All are `SECURITY DEFINER`, owned by the migrator, with `SET search_path = aegis, pg_temp`, and `EXECUTE` granted only to the runtime role. This is the "explicit privileged lookup path" DATA_MODEL.md asks for, kept small enough to review line by line.

## 5. Request flow and pooled connections

1. Middleware reads the session cookie, hashes it (SHA-256; the token is 256 random bits, so a slow hash adds nothing), calls `session_resolve`. Unknown, expired or revoked → 401.
2. One database transaction per request. First statement: `set_config('aegis.account_id', :account, true)`.
3. For `/api/v1/tenants/{tenant_id}/…`: look up the caller's membership in that tenant (visible via the account policy). None → **404** (does not reveal that the tenant exists). Present → `set_config('aegis.tenant_id', :tenant, true)`, then check the endpoint's capability → 403 if missing.
4. Handler runs; commit or rollback ends the transaction and with it both settings.

Because both settings are transaction-local (`is_local = true`) they cannot survive into the next request on the same pooled connection. The pool additionally rolls back on return (SQLAlchemy default `reset_on_return='rollback'`). Membership is read on every request and never cached, so removal takes effect on the next call.

Background jobs (Phase 2) use the same pattern: the job carries `tenant_id`, the worker opens a transaction and sets context before touching data; a job with no tenant sees nothing.

## 6. Sessions, CSRF and login limits

| Item | Proposal |
| --- | --- |
| Token | 32 bytes from `secrets.token_bytes`, base64url in the cookie; only the SHA-256 hash is stored |
| Cookie | `__Host-aegis_session`, `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/`. Loopback development without TLS uses `aegis_session` without `Secure`, enabled only when `AEGIS_ENVIRONMENT=development` and the request host is a loopback address |
| Lifetime | Idle timeout 30 min, absolute 12 h (configurable). New token on every sign-in (no fixation). Sign-out revokes the row |
| Revocation | Disabling an account or changing its password revokes all its sessions in the same transaction |
| CSRF | Unsafe methods require both an `Origin` header equal to the configured public origin and an `X-CSRF-Token` header matching the per-session token. The token is derived, not stored: base64url(`SHA-256("aegis-csrf-v1:" + session token)`), returned by `POST` and `GET /api/v1/session`. Either check failing → 403 `csrf_failed` |
| Password hashing | Argon2id via `argon2-cffi` (new dependency, decision D1), RFC 9106 second recommended parameters (t=3, p=4, m=64 MiB); parameters stored in the hash so they can be raised later with rehash-on-login |
| Login limits | Per normalized login and per source address: after 5 failures within the failure window (`AEGIS_LOGIN_FAILURE_WINDOW_SECONDS`, default 15 min), exponential lock starting at 30 s, capped at 15 min. While a lock is active, attempts are refused before any credential lookup or Argon2 work and do not extend the lock; they are still audited (`reason: locked`). Failures older than the window stop counting once no lock is active. Same generic 401 `invalid_credentials` for unknown login, wrong password, disabled account and lock. Verification of an unknown login still runs a dummy Argon2 hash to keep timing flat |

## 7. Bootstrap and operator provisioning

Phase 1 provisioning is an operator CLI in the backend image, run with `docker compose run --rm api python -m app.cli …` using the runtime role and the SECURITY DEFINER functions listed in section 4. Commands: `bootstrap`, `create-account`, `create-tenant`, `add-member`, `set-password`, `disable-account`, `enable-account`; every command except `bootstrap` authenticates an instance administrator with `--as <login>` and a password on stdin. See [RUNTIME.md](../operations/RUNTIME.md).

- `bootstrap --login <l>` reads the password from stdin, never from arguments. In one transaction: `INSERT INTO instance_state (id, bootstrapped_at) VALUES (1, now()) ON CONFLICT DO NOTHING`; if no row was inserted, exit code 3 "already bootstrapped" and nothing else happens. Otherwise create the account with `is_instance_admin = true`. Two concurrent runs: the primary key makes exactly one succeed.
- Recovery when the only instance admin is lost: a `recover-admin` command run with the **migrator** credentials (operator has host access), audited, documented in the WP-006 runbook.
- Instances that already lost their last active administrator before migration 0003 (possible with the WP-003 code, which counted disabled admins) are recovered the same way. A tenant whose only admins are disabled is recovered by an instance administrator running `enable-account` for one of them. If no active instance administrator is left, the operator runs `recover-admin`.

## 8. Last-admin protection

Invariant: every tenant keeps at least one **active** (not disabled) `tenant_admin`, and the instance keeps at least one active instance administrator.

- **Lock.** Every change that can reduce a tenant's administrators first takes the transaction-scoped advisory lock `aegis.lock_tenant_memberships(tenant)` (key `hashtextextended('aegis.memberships:' || tenant, 0)`). Membership writes in the API take it for their one tenant. This serializes them, including two admins removing each other at once, without blocking other tenants and without granting the runtime role `UPDATE` on `tenants`.
- **Demote or remove** (API). Under the lock, refuse with 409 `last_admin` when the target is an active admin and no *other active* admin exists. A disabled admin does not count, and can itself be demoted or removed.
- **Disable an account** (CLI, `account_set_disabled`). Takes the instance-admin lock, then the lock of every tenant where the target is an admin, in tenant-id order, re-reading until the set is stable. Refuses (exit code 1, `last_active_admin`) when the target is the last active instance administrator or the last active admin of any tenant. Because both paths hold the same tenant lock, a concurrent disable and removal cannot both succeed.
- **Create a tenant** (CLI, `tenant_create`, migration 0004). The first administrator must be active, checked inside the function while holding a share lock on its account row. `account_set_disabled` takes an exclusive lock on the same row before its checks, so a concurrent create and disable serialize: either the tenant commits first and the disable is refused as the tenant's last active admin, or the disable commits first and tenant creation is refused (`inactive_account`).
- **Enable, promote, add** never reduce the count and need no check.

Evidence: `test_last_admin_cannot_be_demoted_or_removed`, `test_concurrent_mutual_removal_never_leaves_zero_admins`, `test_disabling_last_active_tenant_admin_is_refused`, `test_disabled_peer_admin_does_not_count`, `test_last_active_instance_admin_cannot_disable_itself`, `test_concurrent_disable_and_removal_keep_an_active_admin`, `test_tenant_creation_waits_for_a_concurrent_disable`, `test_concurrent_tenant_creation_and_disable_never_strand_a_tenant`.

## 9. Audit envelope (to freeze in WP-003 for WP-004/006)

`occurred_at` (UTC), `scope` (`instance`|`tenant`), `tenant_id` (nullable), `actor_type` (`account`|`system`|`operator_cli`), `actor_id`, `action` (dotted, e.g. `membership.role_changed`), `resource_type`, `resource_id`, `outcome` (`success`|`denied`|`failed`), `request_id`, `details` (JSON, allow-listed keys only; never tokens, hashes or passwords). Append-only: runtime role gets `INSERT, SELECT` only, no `UPDATE/DELETE`; tenant-scoped rows under the same RLS policy.

## 10. Planned evidence (AC-02, AC-03)

Real PostgreSQL in CI, runtime role, two tenants A and B, one account member of both with different roles:

- For every tenant-scoped endpoint: list/read/create/change in A cannot see or affect B; B object ids in A paths return 404; unknown tenant and non-member tenant return identical 404.
- Direct SQL as the runtime role: with no context → 0 rows in every tenant table; with tenant A context → no B rows; `INSERT` with B's `tenant_id` under A context → RLS violation.
- Pool reuse: request for A then request with no tenant on the same connection (pool size 1) → 0 rows.
- Runtime role: no `SELECT` on `sessions`, `login_attempts`, `accounts.password_hash`; `BYPASSRLS` false (already enforced by migration 0001).
- Concurrent bootstrap ×5 → exactly one instance admin. Concurrent mutual removal of the last two admins ×50 iterations → never zero admins.
- Sessions: expired, idle-expired, revoked, after password change, after membership removal (next request 404), fixation (token changes on login).
- CSRF: missing token, wrong token, foreign `Origin`, missing `Origin` → 403; `GET` unaffected.
- Login limits: 6th failure locked; lock is per login and source; a locked login does no Argon2 work and does not extend the lock; failures outside the window stop counting.
- Audit: each mutation above produces one event with the envelope fields and no secret values.

## 11. Alternatives considered

| Option | Why not chosen |
| --- | --- |
| Application filters only | One missed predicate leaks data; ADR-0002 rejects this |
| Schema or database per tenant | Migrations × tenants, connection pools per tenant, harder cross-tenant operator views; disproportionate for the Phase 1 scale |
| `SET ROLE` per tenant | Needs one database role per tenant and role management at runtime; no added safety over RLS with a non-owner role |
| Session-level `SET` instead of `set_config(…, true)` | Context would survive on pooled connections; transaction-local settings remove that class of bug |

## 12. Decisions requested from the Product Owner

| ID | Decision | Recommendation |
| --- | --- | --- |
| D1 | Add `argon2-cffi` (MIT) as a new dependency for password hashing | Approve; maintained, standard Argon2id binding |
| D2 | Instance admins get no implicit tenant access | Approve; access to tenant data always goes through an explicit, audited membership |
| D3 | Session lifetimes 30 min idle / 12 h absolute | Approve as defaults, configurable |
| D4 | Non-member tenant access returns 404, not 403 | Approve; matches INTERFACES.md and avoids tenant enumeration |
| D5 | Login identifier: free-form normalized login (not required to be an email) | Approve; SSO later maps external subjects to accounts |
| D6 | Accept the stated limit that RLS does not protect against a compromised API process | Approve as documented residual risk under R-01 |

## 13. Member assignment without account enumeration (decided)

**Decision (human project owner, 2026-12-08): option B for Phase 1.** Only an instance administrator adds accounts to tenants, with `python -m app.cli add-member --as <admin> --tenant <id> --login <l> --role <role>`. The API no longer has `POST /api/v1/tenants/{t}/memberships`; tenant admins list members, change roles and remove members. Invitations (option C) are to be planned as a work package before the first multi-customer pilot.

**Problem it solves.** The former `POST` endpoint answered 404 `account_not_found` when no active account had the login, and 201 or 409 otherwise, so any tenant admin could probe which logins exist on the instance (and whether an account is disabled), across tenant boundaries.

| Option | How it works | Cost |
| --- | --- | --- |
| A. Accept for Phase 1 | Keep the endpoint, record as residual risk under R-01 | None now |
| **B. Instance admin assigns, tenant admin manages (chosen)** | Only the operator CLI creates memberships; tenant admins change roles and remove existing members | Small; tenant admins depend on the operator for onboarding |
| C. Invitations with uniform responses | Tenant admin creates an invitation for a login; the API always answers 202. The invited account accepts after sign-in; only then is the membership created. Invitations expire and are audited | Medium: new table, two endpoints, one UI flow (Developer 2) |
