# SPDX-License-Identifier: AGPL-3.0-only
"""WP-006 isolated audit store model (DEV-601..DEV-699).

Isolated: not in product settings, URLs, contracts, image or bundle. It holds the
principal format, the event contract, the write-failure policy and the retention
rule as pure Python so that the rules can be tested without a database. The
PostgreSQL DDL for the same rules is in sql/ and is proven only on disposable
databases.
"""
