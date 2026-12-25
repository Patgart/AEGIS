# SPDX-License-Identifier: AGPL-3.0-only
# Release "partialfix": corrected migration 2 of 2 (see probepartial/migrations/0002_backfill.py).
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("probepartial", "0001_event_table")]
    operations = [
        migrations.RunSQL("INSERT INTO probepartial_event (item_name) SELECT name FROM probecore_item",
                          migrations.RunSQL.noop),
    ]
