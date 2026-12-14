# SPDX-License-Identifier: AGPL-3.0-only
# Release "partial", migration 2 of 2. In release "partial" it fails after its first statement
# (rolled back with this migration's transaction). Release "partialfix" ships the corrected
# migration under the same name, so the deployment can resume from the committed migration 1.
from django.conf import settings
from django.db import migrations

BACKFILL = "INSERT INTO probepartial_event (item_name) SELECT name FROM probecore_item"
if settings.RELEASE == "partialfix":
    OPERATIONS = [migrations.RunSQL(BACKFILL, migrations.RunSQL.noop)]
else:
    OPERATIONS = [migrations.RunSQL(BACKFILL), migrations.RunSQL("SELECT 1/0")]


class Migration(migrations.Migration):
    dependencies = [("probepartial", "0001_event_table")]
    operations = OPERATIONS
