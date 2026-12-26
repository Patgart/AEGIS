# SPDX-License-Identifier: AGPL-3.0-only
# DRAFT, not in the product (WP-008 PO-047). Migration N of the runner: the tables of
# backend/jobs/schema.sql plus the least-privilege grants for aegis_app. Applied by aegis_migrator,
# which owns the tables. Reversal drops the tables and so every queued and finished job; it runs
# only after the runner is stopped and its queue is recorded (integration plan, section 4).
# Location, number and dependency are set at integration, after the WP-006 migration.
from pathlib import Path

from django.db import migrations

SCHEMA_SQL = (Path(__file__).resolve().parents[3] / "jobs" / "schema.sql").read_text()

GRANTS = """
GRANT SELECT, INSERT, UPDATE, DELETE ON jobs TO aegis_app;
GRANT SELECT, INSERT, DELETE ON job_results TO aegis_app;
GRANT SELECT, INSERT, UPDATE ON job_schedules TO aegis_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO aegis_app;
"""

REVERSE = """
DROP TABLE IF EXISTS job_results;
DROP TABLE IF EXISTS job_schedules;
DROP TABLE IF EXISTS jobs;
"""


class Migration(migrations.Migration):
    dependencies: list[tuple[str, str]] = []  # set at integration: after the WP-006 migration

    operations = [
        migrations.RunSQL(sql=SCHEMA_SQL + GRANTS, reverse_sql=REVERSE),
    ]
