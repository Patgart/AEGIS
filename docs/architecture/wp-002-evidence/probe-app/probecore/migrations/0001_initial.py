# SPDX-License-Identifier: AGPL-3.0-only
from django.db import migrations, models


def seed(apps, schema_editor):
    Item = apps.get_model("probecore", "Item")
    Item.objects.bulk_create([Item(name=f"synthetic-{i}") for i in range(3)])


class Migration(migrations.Migration):
    initial = True
    dependencies: list = []
    operations = [
        migrations.CreateModel(
            name="Item",
            fields=[
                ("id", models.BigAutoField(primary_key=True)),
                ("name", models.CharField(max_length=64, unique=True)),
            ],
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
