# SPDX-License-Identifier: AGPL-3.0-only
"""Authentication class for the probe. It must not import rest_framework.views: DRF loads
DEFAULT_AUTHENTICATION_CLASSES while rest_framework.views is still initialising."""

from rest_framework.authentication import SessionAuthentication
from rest_framework.request import Request

CHALLENGE = 'AEGIS-Session realm="aegis"'


class AegisSessionAuthentication(SessionAuthentication):
    """DRF session authentication with a challenge, so DRF answers 401 rather than 403."""

    def authenticate_header(self, request: Request) -> str:
        return CHALLENGE
