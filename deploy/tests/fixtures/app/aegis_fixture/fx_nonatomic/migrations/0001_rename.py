# SPDX-License-Identifier: AGPL-3.0-only
# Non-atomic: the incompatible rename commits, then the migration fails.
from django.db import migrations


class Migration(migrations.Migration):
    atomic = False
    initial = True
    dependencies = [("fx_upgrade", "0001_initial")]
    operations = [
        migrations.RunSQL("ALTER TABLE fx_core_item RENAME COLUMN name TO title"),
        migrations.RunSQL("SELECT 1/0"),
    ]
