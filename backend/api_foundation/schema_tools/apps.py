# SPDX-License-Identifier: AGPL-3.0-only
"""Loads the drf-spectacular extensions. Installed only by harness.schema_settings."""

from django.apps import AppConfig


class SchemaToolsConfig(AppConfig):
    name = "schema_tools"
    label = "aegis_schema_tools"

    def ready(self) -> None:
        from schema_tools import declarations  # noqa: F401  # registers the extensions
