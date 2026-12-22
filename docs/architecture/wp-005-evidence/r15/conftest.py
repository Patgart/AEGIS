# SPDX-License-Identifier: AGPL-3.0-only
"""R15 real-event probe fixtures. Run from ``backend/`` with the identity test fixtures loaded
as a plugin (``run.sh``). Design evidence only (COORD-20261222-PO-007)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
