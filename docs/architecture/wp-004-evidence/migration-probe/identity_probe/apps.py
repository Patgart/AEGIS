# SPDX-License-Identifier: AGPL-3.0-only
from django.apps import AppConfig


class IdentityProbeConfig(AppConfig):
    name = "identity_probe"
    label = "identity"
    default_auto_field = "django.db.models.BigAutoField"
