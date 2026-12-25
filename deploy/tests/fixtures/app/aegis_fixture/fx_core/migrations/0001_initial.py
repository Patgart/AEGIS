# SPDX-License-Identifier: AGPL-3.0-only
from django.db import migrations, models


def seed(apps, schema_editor):
    Item = apps.get_model("fx_core", "Item")
    for name in ("synthetic-alpha", "synthetic-beta", "synthetic-gamma"):
        Item.objects.create(name=name)


class Migration(migrations.Migration):
    initial = True
    operations = [
        migrations.CreateModel(
            "Item", [("id", models.BigAutoField(primary_key=True)), ("name", models.CharField(max_length=100))]
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
