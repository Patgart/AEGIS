# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE ONLY (PO-010): an ordinary, expand-safe identity release update (fidnext).
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    dependencies = [("identity", "0005_digest_session_store")]
    operations = [
        migrations.RunSQL("CREATE TABLE fx_idnext_note (id integer PRIMARY KEY)", "DROP TABLE fx_idnext_note")
    ]
