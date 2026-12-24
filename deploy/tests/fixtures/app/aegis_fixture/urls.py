# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE endpoints: a real read path of the previous release and header evidence."""

from aegis.urls import urlpatterns as product_urls
from django.http import HttpRequest, JsonResponse
from django.urls import path

FORWARDING = (
    "HTTP_X_FORWARDED_FOR",
    "HTTP_X_FORWARDED_PROTO",
    "HTTP_X_FORWARDED_HOST",
    "HTTP_X_FORWARDED_PORT",
    "HTTP_FORWARDED",
    "HTTP_X_REAL_IP",
    # PO-006: the client address Caddy sets (ADR-034 D7); the suite checks it is Caddy's value
    "HTTP_X_AEGIS_CLIENT_IP",
)


def items(request: HttpRequest) -> JsonResponse:
    from aegis_fixture.fx_core.models import Item

    try:
        names = list(Item.objects.order_by("id").values_list("name", flat=True))
    except Exception as exc:
        return JsonResponse({"status": "error", "reason": type(exc).__name__}, status=500)
    return JsonResponse({"items": names})


def whoami(request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        {
            "remote_addr": request.META.get("REMOTE_ADDR"),
            "host": request.get_host(),
            "secure_request": request.is_secure(),
            "headers": {k: request.META.get(k) for k in FORWARDING},
        }
    )


# Fixture routes first: the product's shell navigation fallback (aegis.web.shell, present when the
# image sets AEGIS_FRONTEND_DIR) comes last in product_urls and would otherwise answer them.
urlpatterns = [path("items", items), path("whoami", whoami), *product_urls]
