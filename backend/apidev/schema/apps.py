# SPDX-License-Identifier: AGPL-3.0-only
"""Loads the drf-spectacular extensions. Installed only by apidev.schema_settings."""

from django.apps import AppConfig


class SchemaConfig(AppConfig):
    name = "apidev.schema"
    label = "aegis_apidev_schema"

    def ready(self) -> None:
        from apidev.schema import declarations  # noqa: F401  # registers the extensions
