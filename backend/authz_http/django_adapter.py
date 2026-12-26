"""DRAFT (COORD-20261226-PO-057): the adapter from the identity app's real sources to ``Caller``.

Not wired, not routed, not run against Django in this stream. It imports nothing from Django:
the CSRF check (``CsrfViewMiddleware``) and the session lookup are passed in as callables, so the
module stays testable without the product settings.

Sources it maps:
- the signed-in account: Django's ``request.user`` (AuthenticationMiddleware);
- the bearer token of a service account: the ``Authorization: Bearer`` header;
- CSRF for unsafe methods: the caller's check, which must be the Django CSRF check;
- the second factor age: the creation time of the ``SessionRecord`` of the current session. A
  session is created only after the second factor (identity/views.py ``start_session``).

Open (for the PO): rev6 ``verifySessionSecondFactor`` is a step-up on an existing session. It needs
a timestamp of its own on the session record; until then the creation time is the only source and
a step-up cannot refresh the 15 minutes. The adapter does not assume one.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from authz_http.service import Caller

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def caller_from_request(
    request: Any,
    *,
    csrf_ok: Callable[[Any], bool],
    session_created_at: Callable[[str], datetime | None],
    now: datetime,
) -> Caller:
    """Maps one request to the caller. ``request`` is a Django request (or a test double with the
    same attributes: ``method``, ``user``, ``session``, ``headers``)."""
    headers: Mapping[str, str] = getattr(request, "headers", {}) or {}
    auth = headers.get("Authorization", "")
    user = getattr(request, "user", None)
    user_id: uuid.UUID | None = None
    if user is not None and getattr(user, "is_authenticated", False):
        user_id = uuid.UUID(str(user.pk))
    bearer = auth[len("Bearer ") :] if auth.startswith("Bearer ") and user_id is None else None
    csrf = True if request.method in SAFE_METHODS else bool(csrf_ok(request))
    age: float | None = None
    session_key = getattr(getattr(request, "session", None), "session_key", None)
    if user_id is not None and session_key:
        created = session_created_at(session_key)
        if created is not None:
            age = (now - created).total_seconds()
    return Caller(user_id=user_id, bearer=bearer, csrf_ok=csrf, second_factor_age=age)
