# SPDX-License-Identifier: AGPL-3.0-only
# Release "fail": creates a table, rewrites data, then hits an error. On PostgreSQL the whole
# migration runs in one transaction, so all three steps must be rolled back together.
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    dependencies = [("probeupgrade", "0001_initial")]
    operations = [
        migrations.RunSQL("CREATE TABLE probefail_partial (id bigint PRIMARY KEY)"),
        migrations.RunSQL("UPDATE probecore_item SET name = name || '-mutated'"),
        migrations.RunSQL("SELECT 1/0"),
    ]
