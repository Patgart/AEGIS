#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Django management entry point for the WP-001 bootstrap scaffold."""

import os
import sys
from pathlib import Path


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "aegis.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
