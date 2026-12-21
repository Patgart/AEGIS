# SPDX-License-Identifier: AGPL-3.0-only
"""System check of the identity boundary configuration (ADR-034 D7/D8, I3b).

``manage.py check --deploy`` reports an invalid client-address or source-policy configuration
as an error; ``apidev.identity_wsgi`` refuses to start with it (the start-up gate). It is a
deployment check so that commands that are not the web service (``migrate``, which runs the
default checks) do not depend on the proxy configuration. Host recovery (``identity.recover``)
runs no checks and never loads the boundary (D9 independence).
"""

from __future__ import annotations

from typing import Any

from django.core import checks

from identity import boundary


@checks.register("identity", deploy=True)
def check_boundary(app_configs: Any = None, **kwargs: Any) -> list[checks.CheckMessage]:
    try:
        boundary.load()
    except boundary.BoundaryConfigurationError as exc:
        return [checks.Error(str(exc), id="identity.E001")]
    return []
