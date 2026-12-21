# SPDX-License-Identifier: AGPL-3.0-only
from django.apps import AppConfig


class IdentityConfig(AppConfig):
    name = "identity"
    label = "identity"
    verbose_name = "Identity (WP-004 I1, internal)"
    default_auto_field = "django.db.models.BigAutoField"
