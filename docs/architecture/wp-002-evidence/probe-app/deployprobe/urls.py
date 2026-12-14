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


urlpatterns = [path("livez", livez), path("readyz", readyz)]
