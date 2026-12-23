# SPDX-License-Identifier: AGPL-3.0-only
"""Readiness of the internal identity profile (I3b, ADR-034 D7/D8).

The product readiness answer (``aegis.ops.views.readyz``: status and reasons) plus an
``identity`` member: ``available`` or ``unavailable`` with the reason (relay mode without the
client-address attestation), the proxy mode and whether the admin source policy is enforced or
explicitly unset. Identity being unavailable does not make the service not-ready: the rest of
the application and host recovery (D9) stay usable.

The configured proxy peer addresses and the unexpected-peer counter are only reported to a
loopback caller (the container's own health check), never through the proxy (DEC-029/060).
"""

from __future__ import annotations

import json

from django.http import HttpRequest, JsonResponse

from aegis.ops.views import readyz
from identity import boundary, edge


def _loopback(request: HttpRequest) -> bool:
    address = edge.canonical_remote(request.META.get("REMOTE_ADDR"))
    return address is not None and address.is_loopback


def identity_readyz(request: HttpRequest) -> JsonResponse:
    product = readyz(request)
    body = json.loads(product.content)
    body["identity"] = boundary.current().readiness(internal=_loopback(request))
    return JsonResponse(body, status=product.status_code)
