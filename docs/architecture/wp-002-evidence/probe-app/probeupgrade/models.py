# SPDX-License-Identifier: AGPL-3.0-only
from django.db import models


class Tag(models.Model):
    label = models.CharField(max_length=64)
