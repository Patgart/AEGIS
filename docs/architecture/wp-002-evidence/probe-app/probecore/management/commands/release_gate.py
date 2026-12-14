# SPDX-License-Identifier: AGPL-3.0-only
# Release gate (F-011, F-014). Reads the installer's update record on stdin and the record's
# SHA-256 from the installer (--record-sha256). Runs with the runtime role. Two modes:
#   --mode update    after a failed migration job, in the TARGET release's image, against the
#                    database being updated, with all application writers stopped.
#   --mode recovery  before cutover, in the PREVIOUS release's image, against a freshly restored
#                    database that carries the installer's recovery attestation.
# First every piece of evidence is bound to this installation, database, update, artifact and
# backup; anything missing, stale, mismatched or unverifiable is STOP_UNVERIFIED. Only then is
# the state classified. Exit status: 0 = the named release may start, 3 = restore required,
# 4 = stop (evidence not usable; manual investigation).
import hashlib
import json
import re
import sys

from django.conf import settings
from django.core.management.base import BaseCommand

from deployprobe.releases import RELEASES
from probecore.schema import (INTEGRITY_TABLE, applied_migrations, artifact_migrations, data_fingerprints, dumps,
                              identity, integrity_rows, table_fingerprints)

FORMAT = "aegis-update-record/1"
META_TABLES = {"django_migrations", INTEGRITY_TABLE}
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class Command(BaseCommand):
    help = "Bind the update record to this database and classify the state."

    def add_arguments(self, parser):
        parser.add_argument("--mode", choices=["update", "recovery"], required=True)
        parser.add_argument("--record-sha256", required=True, help="digest of the record held by the installer")

    def finish(self, decision, code, reasons, extra=None):
        self.stdout.write(dumps({"mode": self.mode, "decision": decision, "reasons": reasons,
                                 "release": settings.RELEASE, **(extra or {})}))
        sys.exit(code)

    def stop(self, reasons):
        self.finish("STOP_UNVERIFIED", 4, reasons, {"action": "do not start any release; investigate"})

    def handle(self, *args, **opts):
        self.mode = mode = opts["mode"]
        raw = sys.stdin.buffer.read()
        if not raw:
            self.stop(["no update record supplied"])
        if hashlib.sha256(raw).hexdigest() != opts["record_sha256"]:
            self.stop(["update record does not match the installer's digest"])
        try:
            rec = json.loads(raw)
            need = (rec["format"], rec["update_id"], rec["installation_id"], rec["database"]["name"],
                    rec["database"]["oid"], rec["database"]["schema"], rec["previous"]["release"],
                    rec["previous"]["migrations"], rec["target"]["release"], rec["target"]["migrations"],
                    rec["state"]["applied"], rec["state"]["integrity"], rec["state"]["tables"], rec["state"]["data"],
                    rec["consistency"], rec["backup"]["sha256"])
        except (ValueError, KeyError, TypeError) as exc:
            self.stop([f"update record unreadable or incomplete: {type(exc).__name__} {exc}"])
        if need[0] != FORMAT:
            self.stop([f"unsupported record format {need[0]!r}"])

        # 1. Evidence binding.
        bad = []
        cons = rec["consistency"]
        if cons.get("writers_stopped") is not True or cons.get("runtime_sessions") != 0:
            bad.append("record was not captured with application writers stopped")
        if not HEX64.match(str(rec["backup"]["sha256"])):
            bad.append("record has no verified backup digest")
        live = identity()
        if live["installation_id"] is None or live["installation_id"] != rec["installation_id"]:
            bad.append(f"installation mismatch: database {live['installation_id']} record {rec['installation_id']}")
        if live["update_id"] != rec["update_id"]:
            bad.append(f"stale or foreign record: current update {live['update_id']}, record {rec['update_id']}")
        if live["schema"] != rec["database"]["schema"]:
            bad.append("schema mismatch")
        role = "target" if mode == "update" else "previous"
        art = rec[role]
        if settings.RELEASE != art["release"]:
            bad.append(f"this image is release {settings.RELEASE}, record expects {role} release {art['release']}")
        files = artifact_migrations()
        if set(files) != set(RELEASES[settings.RELEASE]["migrations"]):
            bad.append("this image's migration files differ from its release manifest")
        if files != art["migrations"]:
            bad.append(f"this image's migration files differ from the recorded {role} artifact")
        if mode == "update":
            if (live["database"], live["database_oid"]) != (rec["database"]["name"], rec["database"]["oid"]):
                bad.append(f"wrong database: {live['database']} (oid {live['database_oid']}), record "
                           f"{rec['database']['name']} (oid {rec['database']['oid']})")
        else:
            if live["database_oid"] == rec["database"]["oid"]:
                bad.append("recovery must use a newly restored database, not the updated one")
            att = {"update_id": rec["update_id"], "dump_sha256": rec["backup"]["sha256"]}
            if att not in live["recovery"]:
                bad.append("no recovery attestation for this update and verified backup")
        # Migration integrity: the record is self-consistent and every applied migration carries
        # the hash of a recorded artifact.
        prev, tgt = rec["previous"]["migrations"], rec["target"]["migrations"]
        for m in rec["state"]["applied"]:
            if rec["state"]["integrity"].get(m) is None or rec["state"]["integrity"][m] != prev.get(m):
                bad.append(f"record: applied {m} does not match the previous artifact")
        applied, integ = applied_migrations(), integrity_rows()
        for m in applied:
            expected = prev.get(m) if m in rec["state"]["applied"] else tgt.get(m)
            if integ.get(m) is None:
                bad.append(f"applied {m} has no integrity record")
            elif integ[m] != expected:
                bad.append(f"applied {m} does not match the recorded artifact")
        if bad:
            self.stop(bad)

        # 2. State classification.
        rec_tables = rec["state"]["tables"]
        shapes = table_fingerprints()
        changed_shape = sorted(t for t, fp in rec_tables.items() if shapes.get(t) != fp)
        data = data_fingerprints([t for t in rec_tables if t in shapes])
        if mode == "recovery":
            diffs = []
            if applied != rec["state"]["applied"] or integ != rec["state"]["integrity"]:
                diffs.append("migrations differ from the recovery point")
            if shapes != rec_tables:
                diffs.append("table shapes differ from the recovery point")
            if data != rec["state"]["data"]:
                diffs.append(f"data differs from the recovery point: {sorted(t for t in rec['state']['data'] if data.get(t) != rec['state']['data'][t])}")
            if diffs:
                self.stop(diffs)
            self.finish("RESTORED_VERIFIED", 0, [], {"action": f"cut over to {live['database']} and start release {settings.RELEASE}",
                                                    "update_id": rec["update_id"]})
        reasons = []
        missing = sorted(set(rec["state"]["applied"]) - set(applied))
        extra = sorted(set(applied) - set(rec["state"]["applied"]))
        if missing:
            reasons.append(f"recorded migrations missing: {missing}")
        if changed_shape:
            reasons.append(f"tables of the previous release changed shape: {changed_shape}")
        changed_data = sorted(t for t in rec_tables if t not in META_TABLES and t not in changed_shape
                              and data.get(t) != rec["state"]["data"].get(t))
        if changed_data:
            reasons.append(f"tables of the previous release changed content: {changed_data}")
        attempted = [m for m in rec["target"].get("non_atomic", []) if m not in applied]
        if attempted:
            reasons.append(f"non-atomic migrations may have left side effects: {attempted}")
        not_safe = [m for m in extra if m not in rec["target"].get("expand_safe", [])]
        if not_safe:
            reasons.append(f"applied migrations are not expand-safe for the previous release: {not_safe}")
        info = {"update_id": rec["update_id"], "applied_since_record": extra,
                "target_pending": [m for m in tgt if m not in applied]}
        if reasons:
            self.finish("RESTORE_REQUIRED", 3, reasons, {**info, "action": "keep all releases stopped; restore the "
                        "verified backup into a new database and pass the recovery gate before cutover"})
        if not extra:
            self.finish("PREVIOUS_EXACT", 0, [], {**info, "action": f"previous release {rec['previous']['release']} may start; "
                        "retry later with a corrected release"})
        self.finish("PREVIOUS_COMPATIBLE", 0, [], {**info, "action": f"previous release {rec['previous']['release']} may "
                    "start; resume with a corrected release that keeps the applied migration files unchanged"})
