# SPDX-License-Identifier: AGPL-3.0-only
# WP-008 PO-021 (DEC-090, WP-015 model at 670340c): PostgreSQL-only job runner. Isolated draft:
# no product settings, URLs, Compose, image, contracts or activation. Standard library and the
# installed psycopg driver only. The database row is the job; nothing else holds state.
"""Durable jobs: bounded enqueue, leases with fencing tokens, retries, cancellation, scheduler."""
