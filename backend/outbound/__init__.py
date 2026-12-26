# SPDX-License-Identifier: AGPL-3.0-only
"""Central outbound HTTPS client for AEGIS (WP-007, DEC-032 policy P1-P9).

Isolated implementation under COORD-20261226-PO-014. The package is not imported by the
product: it is absent from the settings, URLs, release manifest, image and locked API
contract, and it never makes a network call on import. Standard library only.
"""
