# SPDX-License-Identifier: AGPL-3.0-only
# Release gate (F-011). Run with the image of the release that was being installed, after its
# migration job ended. Reads the known-state record of the last good release on stdin and
# decides whether the previous release may keep running or be restarted, or whether a fresh
# restore of the verified pre-update dump is required. Exit 0 = previous release allowed,
# 3 = restore required, 2 = manifest/graph mismatch (release defect).
import json
import sys

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.loader import MigrationLoader

from deployprobe.releases import RELEASES
from probecore.schema import applied_migrations, dumps, table_fingerprints


class Command(BaseCommand):
    help = "Classify the database state after an update attempt."

    def add_arguments(self, parser):
        parser.add_argument("--after-failure", action="store_true",
                            help="the target release's migration job did not finish successfully")

    def handle(self, *args, **opts):
        target = RELEASES[settings.RELEASE]
        graph = {f"{a}.{n}" for a, n in MigrationLoader(connection, ignore_no_migrations=True).graph.nodes}
        if graph != set(target["migrations"]):
            self.stdout.write(dumps({"decision": "MANIFEST_MISMATCH", "graph": sorted(graph)}))
            sys.exit(2)
        record = json.load(sys.stdin)
        prev_applied, applied = set(record["applied"]), set(applied_migrations())
        missing, extra = sorted(prev_applied - applied), sorted(applied - prev_applied)
        live = table_fingerprints()
        changed = sorted(t for t, fp in record["tables"].items() if live.get(t) != fp)
        reasons = []
        if missing:
            reasons.append(f"recorded migrations missing: {missing}")
        unknown = [m for m in extra if m not in target["migrations"]]
        if unknown:
            reasons.append(f"migrations unknown to the target release: {unknown}")
        if changed:
            reasons.append(f"tables of the previous release changed shape: {changed}")
        attempted_non_atomic = [m for m in target["non_atomic"] if m not in applied]
        if opts["after_failure"] and attempted_non_atomic:
            reasons.append(f"non-atomic migrations may have left side effects: {attempted_non_atomic}")
        not_expand_safe = [m for m in extra if m not in target["expand_safe"]]
        if not reasons and not_expand_safe:
            reasons.append(f"applied migrations are not expand-safe for the previous release: {not_expand_safe}")
        if reasons:
            decision, action = "RESTORE_REQUIRED", ("stop the previous release; restore the verified pre-update dump "
                                                    "into a new database, verify it and switch to it")
        elif not extra:
            decision, action = "PREVIOUS_EXACT", "previous release may keep running or restart; retry with a corrected release"
        else:
            decision, action = "PREVIOUS_COMPATIBLE", ("previous release may keep running or restart; resume with a "
                                                       "corrected release that keeps the applied migrations unchanged")
        pending = [m for m in target["migrations"] if m not in applied]
        self.stdout.write(dumps({"decision": decision, "action": action, "reasons": reasons,
                                 "previous_release": record["release"], "target_release": settings.RELEASE,
                                 "applied_since_record": extra, "target_pending": pending}))
        sys.exit(3 if reasons else 0)
