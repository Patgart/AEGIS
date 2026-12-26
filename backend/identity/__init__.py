# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 identity: accounts, first-administrator enrolment, sessions, MFA, host recovery and the
key ring (ADR-034).

Part of the product since DEC-085 (COORD-20261226-PO-004): the app image ships this package at
``/app/src/identity`` and ``aegis.settings`` installs it with ``aegis.urls`` routing the
reviewed revision 6 operations. It stays a top-level package (app label ``identity``) rather
than moving under ``aegis``: the migration names are unchanged either way, and the installer's
host commands (``python -m identity.enrol`` and the others) keep working against every
identity release an installation may have recorded.
"""
