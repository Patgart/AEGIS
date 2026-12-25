# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE ONLY (PO-010): a non-atomic migration that commits a change and then fails, so that
# the update of an identity-bearing installation ends in RESTORE_REQUIRED (fidbroken).
from django.db import migrations


class Migration(migrations.Migration):
    atomic = False
    initial = True
    dependencies = [("fx_idnext", "0001_initial")]
    operations = [
        migrations.RunSQL("CREATE TABLE fx_idbreak_partial (id integer)"),
        migrations.RunSQL("SELECT 1/0"),
    ]
