#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - not product code.
import os
import sys

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "deployprobe.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
