# SPDX-License-Identifier: AGPL-3.0-only
"""Sealing of integration credential values (WP-007, DEC-097, ADR-036 D3 to D6).

This package imports neither identity nor connector code, so that report data can use it later.
It seals a value with AES-256-GCM under a key from the data ring, a random 96-bit nonce per value,
and the key ID in the record. Nothing here logs, prints or returns a value except to its caller.
"""
