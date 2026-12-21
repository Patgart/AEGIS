# SPDX-License-Identifier: AGPL-3.0-only
"""Development URL configuration of WP-004 increment I1 (COORD-20261221-PO-001).

The product URL configuration plus the internal ``getSetupState`` view. Not shipped in the
image (``apidev`` and ``identity`` are outside ``src/aegis``) and not the served set of the
revision 5 parity test (``apidev.urls`` stays unchanged).
"""

from django.urls import path

from aegis.urls import handler404, handler500
from aegis.urls import urlpatterns as product_urlpatterns
from identity.views import SetupStateView

urlpatterns = [
    path("api/v1/setup", SetupStateView.as_view(), name="identity-setup-state"),
    *product_urlpatterns,
]

__all__ = ["handler404", "handler500", "urlpatterns"]
