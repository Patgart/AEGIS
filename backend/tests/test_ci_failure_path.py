# SPDX-License-Identifier: AGPL-3.0-only
"""Deliberate, harmless CI failure (COORD-20261214-PO-004 evidenced failure path).

This file is committed once to prove that a failing check turns CI red, then reverted.
"""


def test_deliberate_ci_failure_path() -> None:
    raise AssertionError("deliberate WP-001 failure-path demonstration; reverted next commit")
