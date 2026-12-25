# SPDX-License-Identifier: AGPL-3.0-only
"""API v1 (ADR-014, contract locked in COORD-20261217-PO-004).

Runtime code: Django and Django REST framework only. The OpenAPI declarations of these
views live outside the shipped source, in ``backend/apidev/`` (development/CI, F-028).
``aegis.urls`` registers exactly ``getApiMeta`` (development candidate integration,
COORD-20261219-PO-002); protected operations stay unregistered until their work packages.
"""
