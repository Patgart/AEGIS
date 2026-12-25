# SPDX-License-Identifier: AGPL-3.0-only
from django.apps import AppConfig


class SessionProofConfig(AppConfig):
    name = "identity_sessionproof"
    label = "identity_sessionproof"
    verbose_name = "Digest-indexed session store (WP-004 F-095 proof, not adopted)"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from identity_sessionproof import signals  # noqa: F401
