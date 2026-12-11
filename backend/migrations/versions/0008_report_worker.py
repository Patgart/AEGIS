"""Leased report worker entry points (WP-008-03, docs/api/REPORTS.md "Worker").

Report jobs and pending payloads are tenant-scoped under FORCE row-level security,
so the runtime role cannot see another tenant's rows. The worker serves all tenants,
so it finds work through two narrow SECURITY DEFINER functions owned by the migrator:

- ``report_job_claim(worker, lease_seconds)`` leases one claimable job (queued and
  due, or running with an expired lease) whose pending bytes exist, increments its
  attempt and returns only ``(intake id, tenant id, attempt)``;
- ``report_expiry_due(cap_seconds, limit)`` returns ``(intake id, tenant id)`` of
  pending payloads stored longer than the cap.

They see all tenants through policies that apply only to the migrator role (the
function owner): SELECT and UPDATE on ``report_jobs``, SELECT on
``report_pending_payloads`` and ``report_intakes``. The last one also lets the
``park-pending`` restore step (migrator credentials) find pending intakes of every
tenant; it changes each one with that tenant's context. The runtime role keeps its
tenant policy only and does all processing, expiry and auditing in a transaction
with the intake's tenant context, after checking it still owns the lease.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import Settings

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTIONS = ("report_job_claim(text, int)", "report_expiry_due(int, int)")


def _names() -> tuple[str, str]:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    return settings.db_schema, settings.db_runtime_role


def upgrade() -> None:
    s, rt = _names()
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

CREATE FUNCTION "{s}".report_expiry_due(p_cap_seconds int, p_limit int)
  RETURNS TABLE (due_intake uuid, due_tenant uuid)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  SELECT p.intake_id, p.tenant_id FROM report_pending_payloads p
   WHERE p.stored_at < clock_timestamp() - make_interval(secs => p_cap_seconds)
   ORDER BY p.stored_at LIMIT p_limit $$;

CREATE INDEX report_pending_payloads_stored ON "{s}".report_pending_payloads (stored_at);
""")
    for fn in FUNCTIONS:
        op.execute(f'REVOKE ALL ON FUNCTION "{s}".{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION "{s}".{fn} TO "{rt}"')


def downgrade() -> None:
    s, _ = _names()
    for fn in FUNCTIONS:
        op.execute(f'DROP FUNCTION "{s}".{fn}')
    op.execute(f"""
DROP INDEX "{s}".report_pending_payloads_stored;
DROP POLICY report_intakes_owner_read ON "{s}".report_intakes;
DROP POLICY report_pending_payloads_owner_read ON "{s}".report_pending_payloads;
DROP POLICY report_jobs_owner_lease ON "{s}".report_jobs;
DROP POLICY report_jobs_owner_read ON "{s}".report_jobs;
""")
