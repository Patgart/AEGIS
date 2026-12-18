# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - not product code.
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpRequest, JsonResponse
from django.urls import path


def livez(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "alive"})


def readyz(request: HttpRequest) -> JsonResponse:
    """Ready only if the database answers and no migration is pending (failed or not yet run)."""
    try:
        conn = connections[DEFAULT_DB_ALIAS]
        conn.ensure_connection()
        executor = MigrationExecutor(conn)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except Exception as exc:  # noqa: BLE001 - probe reports the failure class only
        return JsonResponse({"status": "not-ready", "reason": type(exc).__name__}, status=503)
    if pending:
        names = [f"{m.app_label}.{m.name}" for m, _ in pending]
        return JsonResponse({"status": "not-ready", "pending_migrations": names}, status=503)
    return JsonResponse({"status": "ready", "secure_request": request.is_secure()})


def items(request: HttpRequest) -> JsonResponse:
    """A real read path of the previous release (uses probecore_item.name)."""
    from probecore.models import Item

    try:
        names = list(Item.objects.order_by("id").values_list("name", flat=True))
    except Exception as exc:  # noqa: BLE001
        return JsonResponse({"status": "error", "reason": type(exc).__name__}, status=500)
    return JsonResponse({"items": names})


FORWARDING_HEADERS = ("HTTP_X_FORWARDED_FOR", "HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST",
                      "HTTP_X_FORWARDED_PORT", "HTTP_FORWARDED", "HTTP_X_REAL_IP")


def whoami(request: HttpRequest) -> JsonResponse:
    """Probe only: what the app sees after the proxy chain (header sanitisation evidence)."""
    seen = {k: request.META.get(k) for k in FORWARDING_HEADERS}
    return JsonResponse({"remote_addr": request.META.get("REMOTE_ADDR"), "host": request.get_host(),
                         "secure_request": request.is_secure(), "headers": seen})


urlpatterns = [path("livez", livez), path("readyz", readyz), path("items", items), path("whoami", whoami)]
