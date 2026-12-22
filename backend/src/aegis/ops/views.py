# SPDX-License-Identifier: AGPL-3.0-only
"""Liveness and readiness endpoints.

``/readyz`` is ready only when the database answers with the runtime principal, the
installation record exists, no update is open (maintenance) and no migration of this release is
pending. It reports the failing condition by name only, never connection details.

Readiness changes are logged once per change and worker process (DEC-033): a
``readiness.changed`` event with the new and previous state and fixed reason classes. Repeated
probes in the same state log nothing beyond their access event.
"""

import logging
import threading

from django.conf import settings
from django.http import HttpRequest, JsonResponse

from aegis.ops.logs import event
from aegis.ops.readiness import not_ready_reasons

_DUMMY = "django.db.backends.dummy"
log = logging.getLogger("aegis.readiness")
_lock = threading.Lock()
_last: dict[str, object] = {"state": "unknown", "reasons": ()}

_CLASSES = (
    ("no database configured", "no-database"),
    ("database unavailable", "database-unavailable"),
    ("installation record missing", "installation-missing"),
    ("update ", "update-open"),
    ("pending migrations", "migrations-pending"),
    ("applied migrations do not match", "migrations-mismatch"),
)


def reason_class(reason: str) -> str:
    return next((code for prefix, code in _CLASSES if reason.startswith(prefix)), "other")


def _observe(reasons: list[str]) -> None:
    state = "not-ready" if reasons else "ready"
    classes = tuple(sorted({reason_class(r) for r in reasons}))
    with _lock:
        previous = str(_last["state"])
        if (previous, _last["reasons"]) == (state, classes):
            return
        _last["state"], _last["reasons"] = state, classes
    event(
        log,
        logging.WARNING if reasons else logging.INFO,
        "readiness.changed",
        state=state,
        previous=previous,
        reasons=list(classes),
    )


def livez(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "alive"})


def readyz(request: HttpRequest) -> JsonResponse:
    if settings.DATABASES.get("default", {}).get("ENGINE", _DUMMY) == _DUMMY:
        reasons = ["no database configured"]
    else:
        reasons = not_ready_reasons()
    _observe(reasons)
    if reasons:
        response = JsonResponse({"status": "not-ready", "reasons": reasons}, status=503)
        # Django would log every 503 ("Service Unavailable") on each probe; the change event
        # above is the only readiness diagnostic.
        response._has_been_logged = True  # type: ignore[attr-defined]
        return response
    return JsonResponse({"status": "ready"})
