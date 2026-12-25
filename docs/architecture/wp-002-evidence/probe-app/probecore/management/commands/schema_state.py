# SPDX-License-Identifier: AGPL-3.0-only
# Print the live database state as JSON (identity, applied migrations, integrity hashes, table
# shapes and data digests), or with --artifact the migration set of this image's release with
# file hashes (no database access). The installer composes its update record from both.
from django.conf import settings
from django.core.management.base import BaseCommand

from deployprobe.releases import RELEASES
from probecore.schema import artifact_migrations, dumps, state


class Command(BaseCommand):
    help = "Print database state or this release's migration artifact as JSON."

    def add_arguments(self, parser):
        parser.add_argument("--artifact", action="store_true", help="print this release's migration files and hashes")

    def handle(self, *args, **opts):
        if opts["artifact"]:
            m = RELEASES[settings.RELEASE]
            self.stdout.write(dumps({"release": settings.RELEASE, "migrations": artifact_migrations(),
                                     "expand_safe": m["expand_safe"], "non_atomic": m["non_atomic"]}))
            return
        self.stdout.write(dumps(state(settings.RELEASE)))
