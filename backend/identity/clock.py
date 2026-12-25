# SPDX-License-Identifier: AGPL-3.0-only
"""The identity clock. Views read time only through ``now`` so that tests can control it
(expiry of contexts and sessions, admission windows, TOTP steps)."""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone


def now() -> datetime:
    return timezone.now()
