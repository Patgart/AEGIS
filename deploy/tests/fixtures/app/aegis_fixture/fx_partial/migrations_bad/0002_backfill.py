# SPDX-License-Identifier: AGPL-3.0-only
# Corrected 0002 (release fpartialfix). 0001 is byte-identical to the failed release's file.
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("fx_partial", "0001_event_table")]
    operations = [
        migrations.RunSQL(
            "INSERT INTO fx_partial_event (item_name) SELECT name FROM fx_core_item;", migrations.RunSQL.noop
        )
    ]
