# SPDX-License-Identifier: AGPL-3.0-only
# Expand-safe: a new table the previous release does not use.
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [("fx_core", "0001_initial")]
    operations = [
        migrations.CreateModel(
            "Tag", [("id", models.BigAutoField(primary_key=True)), ("label", models.CharField(max_length=50))]
        )
    ]
