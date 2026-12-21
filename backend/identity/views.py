# SPDX-License-Identifier: AGPL-3.0-only
"""Internal I1 view: ``getSetupState`` (contract revision 6 draft, not locked).

Registered only in the development URL configuration ``apidev.identity_urls``; the product
``aegis.urls`` does not route to it (COORD-20261221-PO-001). 200 ``{"state": "open"}`` while
no administrator exists; 404 ``setup-unavailable`` afterwards, also after restarts. Both
answers carry ``Cache-Control: no-store``. Admission (429, D6) arrives with I2.
"""

from __future__ import annotations

from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from aegis.api.problems import PROBLEM_MEDIA_TYPE
from aegis.api.request_id import request_id_of
from aegis.api.views import StrictAPIView
from identity import enrolment

SETUP_UNAVAILABLE_TITLE = "Setup is not available"


class SetupStateView(StrictAPIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        if enrolment.state() == "open":
            response = Response({"state": "open"})
        else:
            response = Response(
                {
                    "type": "urn:aegis:problem:setup-unavailable",
                    "title": SETUP_UNAVAILABLE_TITLE,
                    "status": 404,
                    "code": "setup-unavailable",
                    "request_id": request_id_of(request),
                },
                status=404,
            )
            response.content_type = PROBLEM_MEDIA_TYPE
        response["Cache-Control"] = "no-store"
        return response
