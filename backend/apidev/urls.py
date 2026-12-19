# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI URL configuration: the production URL configuration.

Since the development candidate integration (COORD-20261219-PO-002) ``aegis.urls`` itself
serves ``getApiMeta``; this module stays the served set that the schema parity test compares
with the locked contract (without ``AEGIS_FRONTEND_DIR``, so without shell routes).
"""

from aegis.urls import handler404, handler500, urlpatterns

__all__ = ["handler404", "handler500", "urlpatterns"]
