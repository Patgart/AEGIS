# SPDX-License-Identifier: AGPL-3.0-only
# Slow atomic migration, used to interrupt an update while the migration job runs.
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    dependencies = [("fx_upgrade", "0001_initial")]
    operations = [migrations.RunSQL("SELECT pg_sleep(45); CREATE TABLE fx_slow_t (id int);")]
