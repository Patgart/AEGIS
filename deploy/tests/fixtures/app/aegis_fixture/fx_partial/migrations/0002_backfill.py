# SPDX-License-Identifier: AGPL-3.0-only
# Fails after 0001 committed: the release is partially applied.
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("fx_partial", "0001_event_table")]
    operations = [
        migrations.RunSQL("INSERT INTO fx_partial_event (item_name) SELECT name FROM fx_core_item; SELECT 1/0;")
    ]
