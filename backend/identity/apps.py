# SPDX-License-Identifier: AGPL-3.0-only
from django.apps import AppConfig


class IdentityConfig(AppConfig):
    name = "identity"
    label = "identity"
    verbose_name = "Identity (WP-004 I1, internal)"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        # Registers the boundary system check only; nothing is validated at import, so the
        # host recovery command does not depend on the client-address configuration (D9).
        from identity import checks  # noqa: F401
