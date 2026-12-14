# SPDX-License-Identifier: AGPL-3.0-only
# Print the live schema state (applied migrations and per-table shape fingerprints) as JSON.
# After a verified successful update this output is kept as the deployment's known-state record.
from django.conf import settings
from django.core.management.base import BaseCommand

from probecore.schema import dumps, state


class Command(BaseCommand):
    help = "Print the applied migrations and table fingerprints of the live database as JSON."

    def handle(self, *args, **opts):
        self.stdout.write(dumps(state(settings.RELEASE)))
