# SPDX-License-Identifier: AGPL-3.0-only
# Atomic failure: creates a table and rewrites rows, then fails; the transaction rolls back.
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    dependencies = [("fx_upgrade", "0001_initial")]
    operations = [
        migrations.RunSQL(
            "CREATE TABLE fx_fail_partial (id int); UPDATE fx_core_item SET name = name || '-mutated'; SELECT 1/0;"
        )
    ]
