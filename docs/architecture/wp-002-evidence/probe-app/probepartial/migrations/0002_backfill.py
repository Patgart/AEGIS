# SPDX-License-Identifier: AGPL-3.0-only
# Release "partial", migration 2 of 2: fails after its first statement (rolled back with this
# migration's transaction), after 0001 has already committed. Release "partialfix" ships a
# corrected file under the same name in probepartial/migrations_fixed/; 0001 is byte-identical
# there, so its recorded integrity hash still matches and the update can resume.
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("probepartial", "0001_event_table")]
    operations = [
        migrations.RunSQL("INSERT INTO probepartial_event (item_name) SELECT name FROM probecore_item"),
        migrations.RunSQL("SELECT 1/0"),
    ]
