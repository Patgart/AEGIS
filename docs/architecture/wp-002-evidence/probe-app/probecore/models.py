# SPDX-License-Identifier: AGPL-3.0-only
from django.db import models


class Item(models.Model):
    name = models.CharField(max_length=64, unique=True)
