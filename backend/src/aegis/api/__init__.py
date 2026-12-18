# SPDX-License-Identifier: AGPL-3.0-only
"""API v1 (ADR-014, contract locked in COORD-20261217-PO-004).

Runtime code: Django and Django REST framework only. The OpenAPI declarations of these
views live outside the shipped source, in ``backend/apidev/`` (development/CI, F-028).
The operations are not registered in the production URL configuration (``aegis.urls``)
until packaged integration is authorised (WP-002 gate); ``apidev.urls`` serves them in
development and CI with the production settings and middleware.
"""
