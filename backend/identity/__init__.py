# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 identity, internal increment I1: accounts and first-administrator enrolment.

Internal and disposable until O1 (COORD-20261221-PO-001, ADR-034 r3 D1/D2): this package is
not under ``src/aegis``, so the app image does not contain it; ``aegis.settings`` does not
install it and ``aegis.urls`` does not route to it. Only the development settings
``apidev.identity_settings`` (with ``apidev.identity_urls``) and the tests use it. At O1 the
package moves to ``aegis.identity`` with the same app label (``identity``), so the migration
names stay the same.
"""
