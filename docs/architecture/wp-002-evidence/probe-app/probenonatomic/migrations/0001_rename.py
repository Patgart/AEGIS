# SPDX-License-Identifier: AGPL-3.0-only
# Release "nonatomic": atomic = False, so each statement commits on its own. The incompatible
# rename survives the later failure and the migration is not recorded in django_migrations,
# which is why the release gate also compares the schema with the recorded known state.
from django.db import migrations


class Migration(migrations.Migration):
    atomic = False
    initial = True
    dependencies = [("probeupgrade", "0001_initial")]
    operations = [
        migrations.RunSQL("ALTER TABLE probecore_item RENAME COLUMN name TO title"),
        migrations.RunSQL("SELECT 1/0"),
    ]
