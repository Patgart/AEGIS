# SPDX-License-Identifier: AGPL-3.0-only
# Expand-safe: commits on its own before 0002 runs. (edited after it was applied)
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [("fx_upgrade", "0001_initial")]
    operations = [
        migrations.CreateModel(
            "Event", [("id", models.BigAutoField(primary_key=True)), ("item_name", models.CharField(max_length=100))]
        )
    ]
