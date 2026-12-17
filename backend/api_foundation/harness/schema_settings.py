# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI only: the harness settings plus schema generation (F-028)."""

from harness.settings import *  # noqa: F403
from harness.settings import INSTALLED_APPS, REST_FRAMEWORK

INSTALLED_APPS = [*INSTALLED_APPS, "drf_spectacular", "schema_tools.apps.SchemaToolsConfig"]
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "OAS_VERSION": "3.1.0",
    "TITLE": "AEGIS API",
    "VERSION": "harness",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}
