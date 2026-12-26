# SPDX-License-Identifier: AGPL-3.0-only
"""Round trip and negative cases for aegis-backup/1 (WP-009). Synthetic data only."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import backupset as bs

LIVE = "0123456789abcdef"
OLD = "fedcba9876543210"
KEYRING = {"active_id": LIVE, "live_ids": [LIVE], "historical": [{"key_id": OLD}]}
MEMBERS = {"db.dump": b"synthetic dump bytes", "keyring/" + LIVE + ".key": b"\x00" * 32}


class SetTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, name: str = "set", **overrides: object) -> Path:
        args: dict[str, object] = dict(
            kind="database",
            set_id="s-1",
            members=dict(MEMBERS),
            keyring=KEYRING,
            release="0.1.0.dev0",
            database={"migrations": 20},
        )
        args.update(overrides)
        target = self.root / name
        bs.write_set(target, **args)  # type: ignore[arg-type]
        return target

    def test_round_trip_verifies(self) -> None:
        manifest = bs.verify_set(self.write())
        self.assertEqual(manifest["format"], "aegis-backup/1")
        self.assertEqual({m["path"] for m in manifest["members"]}, set(MEMBERS))

    def test_changed_member_is_refused(self) -> None:
        target = self.write()
        (target / "db.dump").write_bytes(b"changed")
        with self.assertRaisesRegex(bs.BackupRefused, "changed"):
            bs.verify_set(target)

    def test_missing_member_is_refused(self) -> None:
        target = self.write()
        (target / "db.dump").unlink()
        with self.assertRaisesRegex(bs.BackupRefused, "missing"):
            bs.verify_set(target)

    def test_unlisted_file_is_refused(self) -> None:
        target = self.write()
        (target / "extra.txt").write_text("x")
        with self.assertRaisesRegex(bs.BackupRefused, "unlisted"):
            bs.verify_set(target)

    def test_foreign_format_is_refused(self) -> None:
        target = self.write()
        manifest = json.loads((target / bs.MANIFEST).read_text())
        manifest["format"] = "aegis-backup/2"
        (target / bs.MANIFEST).write_text(json.dumps(manifest))
        with self.assertRaisesRegex(bs.BackupRefused, "unknown format"):
            bs.verify_set(target)

    def test_mandatory_fields_are_required(self) -> None:
        for field in ("kind", "set_id"):
            target = self.write(name=f"no-{field}")
            manifest = json.loads((target / bs.MANIFEST).read_text())
            del manifest[field]
            (target / bs.MANIFEST).write_text(json.dumps(manifest))
            with self.assertRaisesRegex(bs.BackupRefused, field):
                bs.verify_set(target)

    def test_active_key_must_be_live(self) -> None:
        with self.assertRaisesRegex(bs.BackupRefused, "active key"):
            self.write(name="a", keyring={"active_id": OLD, "live_ids": [LIVE], "historical": []})

    def test_key_cannot_be_live_and_historical(self) -> None:
        with self.assertRaisesRegex(bs.BackupRefused, "both live and historical"):
            self.write(name="b", keyring={"active_id": LIVE, "live_ids": [LIVE], "historical": [{"key_id": LIVE}]})

    def test_key_id_format_is_checked(self) -> None:
        with self.assertRaisesRegex(bs.BackupRefused, "format"):
            self.write(name="c", keyring={"active_id": "XYZ", "live_ids": ["XYZ"], "historical": []})

    def test_path_escape_is_refused_on_write(self) -> None:
        with self.assertRaisesRegex(bs.BackupRefused, "not allowed"):
            self.write(name="d", members={"../evil": b"x"})

    def test_quarantine_moves_set_and_is_bounded(self) -> None:
        root = self.root / "quarantine"
        target = self.write(name="q")
        dest = bs.quarantine(target, root, "changed member")
        self.assertFalse(target.exists())
        self.assertEqual((dest / "reason.txt").read_text(), "changed member\n")
        for i in range(bs.QUARANTINE_LIMIT - 1):
            bs.quarantine(self.write(name=f"fill-{i}"), root, "fill")
        with self.assertRaisesRegex(bs.BackupRefused, "full"):
            bs.quarantine(self.write(name="overflow"), root, "x")

    def test_guarded_remove_refuses_non_set(self) -> None:
        plain = self.root / "plain"
        plain.mkdir()
        with self.assertRaisesRegex(bs.BackupRefused, "manifest"):
            bs.remove_tree_guarded(plain)
        self.assertTrue(plain.exists())


@unittest.skipUnless(os.environ.get(bs.AGE_ENV), "AEGIS_AGE_BIN not set (pinned age binary, test use only)")
class ArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.key = self.root / "identity.txt"
        self.keygen()
        self.recipient = next(
            line.split(": ", 1)[1] for line in self.key.read_text().splitlines() if line.startswith("# public key:")
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def keygen(self, path: Path | None = None) -> Path:
        path = path or self.key
        age = Path(os.environ[bs.AGE_ENV])
        subprocess.run([str(age.with_name("age-keygen")), "-o", str(path)], check=True, capture_output=True)
        return path

    def make(self) -> Path:
        target = self.root / "set"
        bs.write_set(
            target,
            kind="database",
            set_id="s-arch",
            members=dict(MEMBERS),
            keyring=KEYRING,
            release="0.1.0.dev0",
            database={"migrations": 20},
        )
        return target

    def test_round_trip_restores_the_same_verified_set(self) -> None:
        record = bs.archive_set(self.make(), self.root / "set.age", self.recipient)
        dest = self.root / "restored"
        manifest = bs.unarchive_set(self.root / "set.age", self.key, dest, record["archive_sha256"])
        self.assertEqual(manifest["set_id"], "s-arch")
        self.assertEqual((dest / "db.dump").read_bytes(), MEMBERS["db.dump"])
        self.assertEqual(record["format"], bs.OPERATOR_FORMAT)

    def test_changed_archive_is_refused_before_decryption(self) -> None:
        record = bs.archive_set(self.make(), self.root / "set.age", self.recipient)
        with (self.root / "set.age").open("ab") as handle:
            handle.write(b"x")
        with self.assertRaisesRegex(bs.BackupRefused, "digest"):
            bs.unarchive_set(self.root / "set.age", self.key, self.root / "r", record["archive_sha256"])

    def test_wrong_identity_is_refused(self) -> None:
        record = bs.archive_set(self.make(), self.root / "set.age", self.recipient)
        other = self.keygen(self.root / "other.txt")
        with self.assertRaisesRegex(bs.BackupRefused, "does not decrypt"):
            bs.unarchive_set(self.root / "set.age", other, self.root / "r", record["archive_sha256"])


if __name__ == "__main__":
    unittest.main()
