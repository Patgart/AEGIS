# SPDX-License-Identifier: AGPL-3.0-only
# DRAFT, not in the product (WP-008 PO-047, PO-055). Migration N of the runner: the SQL of
# 0001_background_jobs.sql, applied by aegis_migrator. Irreversible on purpose: a reverse would
# drop every queued and finished job. Location, number and dependency (after the WP-006 migration)
# are set at integration.
from pathlib import Path

from django.db import migrations

SQL = (Path(__file__).resolve().parent / "0001_background_jobs.sql").read_text()


class Migration(migrations.Migration):
    dependencies: list[tuple[str, str]] = []  # set at integration: after the WP-006 migration

    operations = [
        migrations.RunSQL(sql=SQL),  # no reverse_sql: the migration cannot be reversed
    ]
