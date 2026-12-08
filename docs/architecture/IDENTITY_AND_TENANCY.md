# Identity and tenant isolation design (ADR-0002 proposal)

Status: **Approved** by the human project owner on 2026-12-08 with decisions D1–D6 as recommended. **Implemented in WP-003** (Ready for Review). [ADR-0002](../decisions/ADR-0002.md) records the approval.

Implementation differs from the proposal in three places:

- **CSRF token** is derived from the session token (`SHA-256("aegis-csrf-v1:" + token)`), not stored. It needs no storage, it changes with every session, and it cannot be computed without the HttpOnly cookie. `sessions` has no `csrf_hash` column.
- **Last-admin serialization** uses a transaction-scoped advisory lock keyed on the tenant id instead of `SELECT … FOR UPDATE` on the tenant row. This gives the same serialization without granting the runtime role UPDATE on `tenants`. All membership writes go through that lock.
- **Operator CLI** (`python -m app.cli`) authenticates an instance administrator with `--as <login>` and a password on stdin. `recover-admin` (migrator credentials) is deferred to the WP-006 runbook.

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
| Read tenant audit events (WP-006) | via membership | yes | – |

Permissions are evaluated as named capabilities (`memberships:read`, `memberships:manage`, `domains:read`, `domains:manage`, `audit:read`, `instance:manage`) mapped from roles in one table in code, so finer roles later do not change endpoint code. `GET /api/v1/session` returns the capability list per membership for the UI (UI visibility only; the server re-checks every call).

## 3. Data model (Phase 1 identity subset)

| Table | Tenant-scoped | Key columns and constraints |
| --- | --- | --- |
| `accounts` | no | `id uuid`, `login citext UNIQUE` (normalized, NFKC + lowercase), `password_hash text`, `is_instance_admin bool`, `disabled_at`, `password_changed_at` |
| `tenants` | self | `id uuid`, `name`, `created_at`. Public identifier = `id` (random UUIDv4, never authorization) |
| `memberships` | yes | `(tenant_id, account_id)` PK, `role` CHECK in (`tenant_admin`, `viewer`), FK to tenants and accounts |
| `sessions` | no | `id uuid`, `token_hash bytea UNIQUE`, `csrf_hash bytea`, `account_id`, `created_at`, `last_seen_at`, `expires_at`, `revoked_at` |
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
  - `aegis.session_resolve(token_hash)` → `(session_id, account_id, csrf_hash)` for a live, unexpired, unrevoked session, also bumping `last_seen_at`;
  - `aegis.session_create / session_revoke / record_login_failure` for writes.

  All are `SECURITY DEFINER`, owned by the migrator, with `SET search_path = aegis, pg_temp`, and `EXECUTE` granted only to the runtime role. This is the "explicit privileged lookup path" DATA_MODEL.md asks for, kept to five functions that can be reviewed line by line.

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
| CSRF | Unsafe methods require both an `Origin` header equal to the configured public origin and an `X-CSRF-Token` header matching the per-session token (returned by `GET /api/v1/session`, stored hashed). Either missing → 403 `csrf_failed` |
| Password hashing | Argon2id via `argon2-cffi` (new dependency, decision D1), RFC 9106 second recommended parameters (t=3, p=4, m=64 MiB); parameters stored in the hash so they can be raised later with rehash-on-login |
| Login limits | Per normalized login and per source address: after 5 failures, exponential lock starting at 30 s, capped at 15 min. Same generic 401 `invalid_credentials` for unknown login, wrong password, disabled account and lock. Verification of an unknown login still runs a dummy Argon2 hash to keep timing flat |

## 7. Bootstrap and operator provisioning

Phase 1 provisioning is an operator CLI in the backend image (`aegis-admin`), run with `docker compose run --rm api aegis-admin …` using the runtime role and the same SECURITY DEFINER boundary (plus two functions `tenant_create`, `account_create` that check `is_instance_admin` of the acting account, or the bootstrap condition).

- `aegis-admin bootstrap --login <l>` reads the password from stdin, never from arguments. In one transaction: `INSERT INTO instance_state (id, bootstrapped_at) VALUES (1, now()) ON CONFLICT DO NOTHING`; if no row was inserted, exit code 3 "already bootstrapped" and nothing else happens. Otherwise create the account with `is_instance_admin = true`. Two concurrent runs: the primary key makes exactly one succeed.
- Recovery when the only instance admin is lost: `aegis-admin recover-admin` run with the **migrator** credentials (operator has host access), audited, documented in the WP-006 runbook.

## 8. Last-admin protection

Any change that removes or demotes a `tenant_admin` runs in one transaction that first takes `SELECT … FROM tenants WHERE id = :tenant FOR UPDATE`, then counts remaining admins excluding the target, and refuses with 409 `last_admin` if the count would be zero. The tenant-row lock serializes all membership changes of one tenant, including two admins removing each other at once, without blocking other tenants.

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
- Login limits: 6th failure locked; lock is per login and source; timing of unknown vs known login within a stated tolerance.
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
