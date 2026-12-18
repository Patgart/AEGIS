# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY: ``apidev.urls`` plus ``/__preview__/ident``, which reports the client
identity that the meta rate limit keys on, as the app sees it behind Caddy. With the packaged
preview (PO-011) the frontend shell routes (``aegis.web.shell``) come last."""

import os

from aegis.api.views import ApiMetaThrottle
from apidev.urls import handler404, handler500
from apidev.urls import urlpatterns as api_urlpatterns
from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.urls import path

__all__ = ["handler404", "handler500", "urlpatterns"]


def ident(request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        {
            "throttle_ident": ApiMetaThrottle().get_ident(request),  # type: ignore[arg-type]
            "remote_addr": request.META.get("REMOTE_ADDR"),
            "x_forwarded_for": request.META.get("HTTP_X_FORWARDED_FOR"),
            "worker_pid": os.getpid(),
        }
    )


urlpatterns = [*api_urlpatterns, path("__preview__/ident", ident)]
if getattr(settings, "AEGIS_FRONTEND_DIR", None):
    from aegis.web.shell import shell_urlpatterns

    urlpatterns += shell_urlpatterns()
