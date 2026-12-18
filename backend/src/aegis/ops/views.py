# SPDX-License-Identifier: AGPL-3.0-only
"""Liveness and readiness endpoints.

``/readyz`` is ready only when the database answers with the runtime principal, the
installation record exists, no update is open (maintenance) and no migration of this release is
pending. It reports the failing condition by name only, never connection details.
"""

from django.conf import settings
from django.http import HttpRequest, JsonResponse

from aegis.ops.readiness import not_ready_reasons

_DUMMY = "django.db.backends.dummy"


def livez(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "alive"})


def readyz(request: HttpRequest) -> JsonResponse:
    if settings.DATABASES.get("default", {}).get("ENGINE", _DUMMY) == _DUMMY:
        return JsonResponse(
            {"status": "not-ready", "reasons": ["no database configured"]}, status=503
        )
    reasons = not_ready_reasons()
    if reasons:
        return JsonResponse({"status": "not-ready", "reasons": reasons}, status=503)
    return JsonResponse({"status": "ready"})
