# SPDX-License-Identifier: AGPL-3.0-only
"""URL configuration of the identity tests: the product URL configuration (DEC-085).

Since DEC-085 ``aegis.urls`` routes the reviewed identity operations itself; this module stays
the name the identity tests and fixtures use.
"""

from aegis.urls import handler404, handler500, urlpatterns

__all__ = ["handler404", "handler500", "urlpatterns"]
