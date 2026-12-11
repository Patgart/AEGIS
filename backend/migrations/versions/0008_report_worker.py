"""Leased report worker entry points (WP-008-03/08/09, docs/api/REPORTS.md "Worker").

Report jobs and pending payloads are tenant-scoped under FORCE row-level security.
The worker serves all tenants, so it finds work through two narrow SECURITY DEFINER
functions owned by the migrator:

- ``report_job_claim(worker, lease_seconds)`` leases one claimable job (queued and
  due, or running with an expired lease) whose pending bytes exist, increments its
  attempt and returns only ``(intake id, tenant id, attempt)``;
- ``report_expiry_lock(cap_seconds, limit)`` locks up to ``limit`` jobs whose pending
  bytes are older than the cap, skipping jobs locked by processing *before* the
  limit applies, and returns ``(intake id, tenant id)``. The caller expires them in
  the same transaction, so the locks hold until it commits;
- ``report_pending_overdue(cap_seconds)`` returns the number of pending payloads
  older than the cap and the age of the oldest, the worker's overdue signal.

They see all tenants through policies that apply only to the migrator role (the
function owner): SELECT and UPDATE on ``report_jobs``, SELECT on
``report_pending_payloads`` and ``report_intakes``. The last one also lets the
``park-pending`` restore step (migrator credentials) find pending intakes of every
tenant; it changes each one with that tenant's context.

Privilege boundary (WP-008-08): only the worker role (``AEGIS_DB_WORKER_ROLE``,
provisioned like the runtime role) may execute the two functions; the API's runtime
role may not. The worker role gets exactly the table privileges processing needs and
does all processing, expiry and auditing under the tenant policies, with the
intake's tenant context, after checking it still owns the lease.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

from app.core.config import Settings

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTIONS = (
    "report_job_claim(text, int)",
    "report_expiry_lock(int, int)",
    "report_pending_overdue(int)",
)


def _settings() -> Settings:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    return settings


def _names() -> tuple[str, str]:
    settings = _settings()
    return settings.db_schema, settings.db_worker_role


def _require_separate_worker_role(worker: str, runtime: str) -> None:
    """WP-008-10: refuse a manually provisioned configuration that shares identities.

    Runs before any grant, so a refused configuration changes nothing (in particular it
    never widens the API's runtime role). The worker must be its own unprivileged login
    role, distinct from the API's runtime role and the migrator, and neither may be a
    member of the other: membership would let the API run the cross-tenant functions
    or let the worker act as the API or as the schema owner.
    """
    bind = op.get_bind()
    row = bind.execute(
        text(
            "SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication, "
            "current_user FROM pg_roles WHERE rolname = :w"
        ),
        {"w": worker},
    ).one_or_none()
    if row is None:
        raise RuntimeError(
            f'database role "{worker}" does not exist: provision the report worker role first '
            "(scripts/provision-worker-role.sh, docs/operations/RUNTIME.md)"
        )
    privileged, migrator = row
    hint = " (docs/operations/RUNTIME.md, database roles)"
    if worker in (runtime, migrator):
        raise RuntimeError(
            f'report worker role "{worker}" is also the '
            f"{'runtime' if worker == runtime else 'migrator'} role: give the worker its own "
            "role" + hint
        )
    if privileged:
        raise RuntimeError(
            f'report worker role "{worker}" has SUPERUSER, BYPASSRLS, CREATEROLE, CREATEDB or '
            "REPLICATION; refusing to grant it report privileges" + hint
        )
    for member, of in (
        (runtime, worker),
        (worker, runtime),
        (worker, migrator),
        (migrator, worker),
    ):
        shared = bind.execute(
            text(
                "SELECT pg_has_role(m.oid, o.oid, 'MEMBER') FROM pg_roles m, pg_roles o "
                "WHERE m.rolname = :m AND o.rolname = :o"
            ),
            {"m": member, "o": of},
        ).scalar()
        if shared:
            raise RuntimeError(
                f'role "{member}" is a member of "{of}": the report worker, runtime and '
                "migrator roles must not share privileges through membership" + hint
            )


def upgrade() -> None:
    s, wk = _names()
    _require_separate_worker_role(wk, _settings().db_runtime_role)
    op.execute(f"""
CREATE POLICY report_jobs_owner_read ON "{s}".report_jobs
  FOR SELECT TO CURRENT_USER USING (true);
CREATE POLICY report_jobs_owner_lease ON "{s}".report_jobs
  FOR UPDATE TO CURRENT_USER USING (true) WITH CHECK (true);
CREATE POLICY report_pending_payloads_owner_read ON "{s}".report_pending_payloads
  FOR SELECT TO CURRENT_USER USING (true);
CREATE POLICY report_intakes_owner_read ON "{s}".report_intakes
  FOR SELECT TO CURRENT_USER USING (true);

CREATE FUNCTION "{s}".report_job_claim(p_worker text, p_lease_seconds int)
  RETURNS TABLE (claimed_intake uuid, claimed_tenant uuid, attempt int)
  LANGUAGE sql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  UPDATE report_jobs j
     SET state = 'running', attempts = j.attempts + 1, worker = p_worker,
         lease_until = clock_timestamp() + make_interval(secs => p_lease_seconds)
   WHERE j.intake_id = (
     SELECT c.intake_id FROM report_jobs c
      WHERE ((c.state = 'queued' AND c.available_at <= clock_timestamp())
             OR (c.state = 'running' AND c.lease_until < clock_timestamp()))
        AND EXISTS (SELECT 1 FROM report_pending_payloads p WHERE p.intake_id = c.intake_id)
      ORDER BY c.available_at, c.intake_id
      LIMIT 1 FOR UPDATE SKIP LOCKED)
  RETURNING j.intake_id, j.tenant_id, j.attempts $$;

CREATE FUNCTION "{s}".report_expiry_lock(p_cap_seconds int, p_limit int)
  RETURNS TABLE (due_intake uuid, due_tenant uuid)
  LANGUAGE sql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  SELECT j.intake_id, j.tenant_id
    FROM report_jobs j JOIN report_pending_payloads p ON p.intake_id = j.intake_id
   WHERE p.stored_at < clock_timestamp() - make_interval(secs => p_cap_seconds)
   ORDER BY p.stored_at, j.intake_id
   LIMIT p_limit FOR UPDATE OF j SKIP LOCKED $$;

CREATE FUNCTION "{s}".report_pending_overdue(p_cap_seconds int)
  RETURNS TABLE (overdue bigint, oldest_seconds double precision)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  SELECT count(*), coalesce(extract(epoch FROM clock_timestamp() - min(p.stored_at)), 0)
    FROM report_pending_payloads p
   WHERE p.stored_at < clock_timestamp() - make_interval(secs => p_cap_seconds) $$;

CREATE INDEX report_pending_payloads_stored ON "{s}".report_pending_payloads (stored_at);

GRANT USAGE ON SCHEMA "{s}" TO "{wk}";
GRANT SELECT, UPDATE ON "{s}".report_intakes, "{s}".report_jobs TO "{wk}";
GRANT SELECT, DELETE ON "{s}".report_pending_payloads TO "{wk}";
GRANT SELECT, INSERT ON "{s}".aggregate_reports, "{s}".aggregate_records TO "{wk}";
GRANT SELECT ON "{s}".domains TO "{wk}";
GRANT INSERT ON "{s}".audit_events TO "{wk}";
GRANT EXECUTE ON FUNCTION "{s}".ctx_tenant(), "{s}".ctx_account() TO "{wk}";
""")
    for fn in FUNCTIONS:
        op.execute(f'REVOKE ALL ON FUNCTION "{s}".{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION "{s}".{fn} TO "{wk}"')


def downgrade() -> None:
    s, wk = _names()
    for fn in FUNCTIONS:
        op.execute(f'DROP FUNCTION "{s}".{fn}')
    op.execute(f"""
REVOKE EXECUTE ON FUNCTION "{s}".ctx_tenant(), "{s}".ctx_account() FROM "{wk}";
REVOKE ALL ON "{s}".report_intakes, "{s}".report_jobs, "{s}".report_pending_payloads,
  "{s}".aggregate_reports, "{s}".aggregate_records, "{s}".domains, "{s}".audit_events
  FROM "{wk}";
REVOKE USAGE ON SCHEMA "{s}" FROM "{wk}";
DROP INDEX "{s}".report_pending_payloads_stored;
DROP POLICY report_intakes_owner_read ON "{s}".report_intakes;
DROP POLICY report_pending_payloads_owner_read ON "{s}".report_pending_payloads;
DROP POLICY report_jobs_owner_lease ON "{s}".report_jobs;
DROP POLICY report_jobs_owner_read ON "{s}".report_jobs;
""")
