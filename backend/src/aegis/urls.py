# SPDX-License-Identifier: AGPL-3.0-only
"""URL configuration: health (WP-002), the public API v1 operations and the frontend shell.

Development candidate integration (COORD-20261219-PO-002): ``getApiMeta`` from
``aegis.api.urls``. WP-004 (DEC-085): the reviewed identity operations of the staged revision 6
contract (CSRF, setup state, setup token, setup completion, session create/read/delete, second
factor, TOTP enrolment and confirmation) and the readiness answer with its ``identity`` member.
Jobs stay unregistered; there is no protected business operation. The shell
routes (``aegis.web.shell``) come last and only when ``AEGIS_FRONTEND_DIR`` is configured;
their navigation fallback never covers ``api``, ``assets``, health, ``__*`` or dotted paths.
Unknown URLs are RFC 9457 ``not-found`` problems.
"""

from django.conf import settings
from django.urls import URLPattern, URLResolver, path

from aegis.api.problems import not_found, server_error
from aegis.api.urls import urlpatterns as api_urlpatterns
from aegis.ops import views
from identity import readiness
from identity import views as identity_views

urlpatterns: list[URLPattern | URLResolver] = [
    path("livez", views.livez),
    path("readyz", readiness.identity_readyz, name="identity-readyz"),
    path("api/v1/auth/csrf", identity_views.AuthCsrfView.as_view(), name="identity-auth-csrf"),
    path("api/v1/setup", identity_views.SetupStateView.as_view(), name="identity-setup-state"),
    path(
        "api/v1/setup/token", identity_views.SetupTokenView.as_view(), name="identity-setup-token"
    ),
    path(
        "api/v1/setup/complete",
        identity_views.SetupCompleteView.as_view(),
        name="identity-setup-complete",
    ),
    path("api/v1/session", identity_views.SessionView.as_view(), name="identity-session"),
    path(
        "api/v1/session/second_factor",
        identity_views.SecondFactorView.as_view(),
        name="identity-second-factor",
    ),
    path(
        "api/v1/session/totp",
        identity_views.TotpEnrolmentView.as_view(),
        name="identity-totp-start",
    ),
    path(
        "api/v1/session/totp/confirm",
        identity_views.TotpConfirmView.as_view(),
        name="identity-totp-confirm",
    ),
    *api_urlpatterns,
]

if getattr(settings, "AEGIS_FRONTEND_DIR", None):
    from aegis.web.shell import shell_urlpatterns

    urlpatterns += shell_urlpatterns()

handler404 = not_found
handler500 = server_error
