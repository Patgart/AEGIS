# SPDX-License-Identifier: AGPL-3.0-only
"""Identity problem codes of the revision 6 draft (design section 6), rendered like the product
problems (``aegis.api.problems``) without changing the product catalogue: the product image
must not change in the internal increments (COORD-20261221-PO-004)."""

from __future__ import annotations

from rest_framework.exceptions import APIException

TITLES = {
    "too-many-attempts": "Too many attempts",
    "invalid-credentials": "Sign-in failed",
    "setup-unavailable": "Setup is not available",
    "identity-unavailable": "Sign-in is not available",
    "source-not-allowed": "Not allowed from this address",
}


class IdentityProblemError(APIException):
    def __init__(self, status_code: int, code: str, *, retry_after: int | None = None) -> None:
        super().__init__(detail=TITLES[code], code=code)
        self.status_code = status_code
        self.problem_code = code
        self.retry_after = retry_after


def too_many_attempts(retry_after: int) -> IdentityProblemError:
    return IdentityProblemError(429, "too-many-attempts", retry_after=retry_after)


def invalid_credentials() -> IdentityProblemError:
    return IdentityProblemError(401, "invalid-credentials")


def setup_refused() -> IdentityProblemError:
    return IdentityProblemError(409, "setup-unavailable")


def identity_unavailable() -> IdentityProblemError:
    return IdentityProblemError(503, "identity-unavailable")


def source_not_allowed() -> IdentityProblemError:
    return IdentityProblemError(403, "source-not-allowed")
