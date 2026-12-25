# SPDX-License-Identifier: AGPL-3.0-only
"""Development URL configuration of WP-004 increments I1 and I2 (COORD-20261221-PO-001, PO-004).

The product URL configuration plus the internal identity operations of the revision 6 draft.
Not shipped in the image (``apidev`` and ``identity`` are outside ``src/aegis``) and not the
served set of the revision 5 parity test (``apidev.urls`` stays unchanged).
"""

from django.urls import path

from aegis.urls import handler404, handler500
from aegis.urls import urlpatterns as product_urlpatterns
from identity import readiness, views

urlpatterns = [
    path("readyz", readiness.identity_readyz, name="identity-readyz"),
    path("api/v1/auth/csrf", views.AuthCsrfView.as_view(), name="identity-auth-csrf"),
    path("api/v1/setup", views.SetupStateView.as_view(), name="identity-setup-state"),
    path("api/v1/setup/token", views.SetupTokenView.as_view(), name="identity-setup-token"),
    path(
        "api/v1/setup/complete", views.SetupCompleteView.as_view(), name="identity-setup-complete"
    ),
    path("api/v1/session", views.SessionView.as_view(), name="identity-session"),
    path(
        "api/v1/session/second_factor",
        views.SecondFactorView.as_view(),
        name="identity-second-factor",
    ),
    path("api/v1/session/totp", views.TotpEnrolmentView.as_view(), name="identity-totp-start"),
    path(
        "api/v1/session/totp/confirm",
        views.TotpConfirmView.as_view(),
        name="identity-totp-confirm",
    ),
    *product_urlpatterns,
]

__all__ = ["handler404", "handler500", "urlpatterns"]
