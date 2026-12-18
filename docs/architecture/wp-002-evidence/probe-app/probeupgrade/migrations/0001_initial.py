# SPDX-License-Identifier: AGPL-3.0-only
# Release 2: additive table plus a data migration that reads release-1 data.
from django.db import migrations, models


def copy(apps, schema_editor):
    Item = apps.get_model("probecore", "Item")
    Tag = apps.get_model("probeupgrade", "Tag")
    Tag.objects.bulk_create([Tag(label=i.name.upper()) for i in Item.objects.all()])


class Migration(migrations.Migration):
    initial = True
    dependencies = [("probecore", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Tag",
            fields=[("id", models.BigAutoField(primary_key=True)), ("label", models.CharField(max_length=64))],
        ),
        migrations.RunPython(copy, migrations.RunPython.noop),
    ]
