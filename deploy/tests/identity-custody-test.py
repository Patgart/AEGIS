#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-082 (COORD-20261226-PO-001 item 4): aegisctl's key ring custody checks, offline, on
synthetic throwaway keys in a temporary directory. Covers the strict ring description (links,
hard links, extra or missing entries, modes, owners, corrupt keys, selectors), key replacement
under identical ids, evidence copies, record pairing (legacy, identity-free, contradictory,
unknown format, malformed) and the bundle mount rule (only the app, read-only, the live ring).
Runs as root (like aegisctl, which gives files their consumers' UIDs): CI runs it with sudo. The
behaviour on real containers and UIDs is section 88 installation Z.
Usage: sudo python3 -I -B identity-custody-test.py (exit 0 when every case passes)."""

import copy
import hashlib
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_loader = importlib.machinery.SourceFileLoader("aegisctl", str(HERE.parent / "bundle" / "aegisctl"))
_spec = importlib.util.spec_from_loader("aegisctl", _loader)
if _spec is None:
    sys.exit("cannot load aegisctl")
ctl = importlib.util.module_from_spec(_spec)
sys.modules["aegisctl"] = ctl
_loader.exec_module(ctl)

if os.geteuid() != 0:
    sys.exit("identity-custody-test.py must run as root (sudo), as aegisctl does")
ME = 0


def new_key(ring: Path) -> str:
    key = os.urandom(32)
    kid = hashlib.sha256(key).hexdigest()[:16]
    ctl.write_new(ring / f"{kid}.key", key, 0o600)
    return kid


class Ring(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.owner = ME
        self.ring = self.tmp / "keyring"
        os.mkdir(self.ring, 0o700)
        self.kid = new_key(self.ring)

    def scan(self, path: Path | None = None) -> dict:
        return ctl.scan_ring(path or self.ring, self.owner)

    def refused(self, fragment: str, path: Path | None = None) -> None:
        with self.assertRaises(ctl.RingProblem) as caught:
            self.scan(path)
        self.assertIn(fragment, str(caught.exception))

    def test_single_key_description(self) -> None:
        found = self.scan()
        self.assertEqual(found["active"], self.kid)
        self.assertEqual(found["selector"], "single")
        self.assertIsNone(found["active_sha256"])
        self.assertEqual(
            found["keys"], {self.kid: hashlib.sha256((self.ring / f"{self.kid}.key").read_bytes()).hexdigest()}
        )
        self.assertEqual(found["format"], ctl.PAIRING_FORMAT)

    def test_selector_and_rotation(self) -> None:
        second = new_key(self.ring)
        self.refused("several keys and no active selector")
        ctl.write_new(self.ring / "active", second.encode() + b"\n", 0o600)
        found = self.scan()
        self.assertEqual((found["active"], found["selector"], len(found["keys"])), (second, "file", 2))
        (self.ring / "active").unlink()
        ctl.write_new(self.ring / "active", b"0123456789abcdef", 0o600)
        self.refused("names no key")

    def test_missing_and_linked_ring(self) -> None:
        self.refused("missing", self.tmp / "absent")
        link = self.tmp / "link"
        link.symlink_to(self.ring)
        self.refused("not a directory", link)

    def test_symlink_hardlink_and_extra_entries(self) -> None:
        outside = self.tmp / "outside.key"
        ctl.write_new(outside, os.urandom(32), 0o600)
        (self.ring / "0000000000000000.key").symlink_to(outside)
        self.refused("not a regular file")
        (self.ring / "0000000000000000.key").unlink()
        os.link(self.ring / f"{self.kid}.key", self.tmp / "hard")
        self.refused("another hard link")
        (self.tmp / "hard").unlink()
        ctl.write_new(self.ring / "notes.txt", b"x", 0o600)
        self.refused("unexpected entry")
        (self.ring / "notes.txt").unlink()
        os.mkdir(self.ring / "sub", 0o700)
        self.refused("not a regular file")

    def test_modes(self) -> None:
        os.chmod(self.ring, 0o750)  # noqa: S103 - the deviation under test
        self.refused("0700")
        os.chmod(self.ring, 0o700)
        os.chmod(self.ring / f"{self.kid}.key", 0o640)
        self.refused("0600 or 0400")
        os.chmod(self.ring / f"{self.kid}.key", 0o400)
        self.scan()

    def test_other_owner(self) -> None:
        with self.assertRaises(ctl.RingProblem):
            ctl.scan_ring(self.ring, ME + 1)

    def test_corrupt_and_replaced_key_under_the_same_id(self) -> None:
        """Replacing a key's content under its file name (identical id) is refused: the id must
        be the content's digest; and a pairing whose digests differ never matches."""
        pairing = self.scan()
        path = self.ring / f"{self.kid}.key"
        path.unlink()
        ctl.write_new(path, os.urandom(32), 0o600)
        self.refused("not a valid key for its id")
        path.unlink()
        ctl.write_new(path, os.urandom(31), 0o600)
        self.refused("not a valid key for its id")
        tampered = copy.deepcopy(pairing)
        tampered["keys"][self.kid] = self.kid + "0" * 48
        path.unlink()
        self.assertFalse(ctl.same_ring(pairing, tampered))

    def test_selector_bytes_are_bound(self) -> None:
        ctl.write_new(self.ring / "active", self.kid.encode(), 0o600)
        first = self.scan()
        (self.ring / "active").unlink()
        ctl.write_new(self.ring / "active", self.kid.encode() + b"\n", 0o600)
        second = self.scan()
        self.assertEqual(first["active"], second["active"])
        self.assertFalse(ctl.same_ring(first, second))

    def test_copy_is_private_verified_and_never_overwrites(self) -> None:
        dst = self.tmp / "evidence-copy"
        copied = ctl.copy_ring(self.ring, dst, ME, ME, 0o400)
        self.assertTrue(ctl.same_ring(copied, self.scan()))
        self.assertEqual(oct(os.stat(dst).st_mode & 0o777), "0o700")
        self.assertEqual({oct(p.stat().st_mode & 0o777) for p in dst.iterdir()}, {"0o400"})
        with self.assertRaises(FileExistsError):
            ctl.copy_ring(self.ring, dst, ME, ME, 0o400)
        self.assertTrue(ctl.same_ring(self.scan(dst), self.scan()))  # source untouched

    def test_staged_copy_for_the_runtime_user(self) -> None:
        """Evidence (root, 0400) to a staged live ring (runtime user, 0600) and back."""
        staged = self.tmp / "staged"
        ctl.copy_ring(self.ring, staged, ME, ctl.RUNTIME_UID, 0o600)
        st = os.stat(staged / f"{self.kid}.key")
        self.assertEqual((st.st_uid, st.st_gid, st.st_mode & 0o777), (ctl.RUNTIME_UID, ctl.RUNTIME_UID, 0o600))
        self.assertTrue(ctl.same_ring(ctl.scan_ring(staged, ctl.RUNTIME_UID), self.scan()))
        with self.assertRaises(ctl.RingProblem):
            ctl.scan_ring(staged, ME)


def record(applied: tuple[str, ...], **extra: object) -> dict:
    return {"state": {"applied": list(applied)}, **extra}


class Pairing(unittest.TestCase):
    IDENT = ("aegis.0001_initial", "identity.0001_initial")
    FREE = ("aegis.0001_initial",)

    def setUp(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        ring = tmp / "keyring"
        os.mkdir(ring, 0o700)
        new_key(ring)
        self.pairing = ctl.scan_ring(ring, ME)

    def stop(self, rec: dict, fragment: str) -> None:
        with self.assertRaises(ctl.Stop) as caught:
            ctl.record_pairing(rec)
        self.assertEqual(caught.exception.code, 4)
        self.assertIn(fragment, str(caught.exception))

    def test_current_records(self) -> None:
        self.assertEqual(ctl.record_pairing(record(self.IDENT, keyring=self.pairing)), self.pairing)
        free = {"format": ctl.PAIRING_FORMAT, "present": False}
        self.assertIsNone(ctl.record_pairing(record(self.FREE, keyring=free)))

    def test_legacy_records(self) -> None:
        self.assertIsNone(ctl.record_pairing(record(self.FREE)))
        self.stop(record(self.IDENT), "legacy update record")

    def test_never_infer_absence_of_identity(self) -> None:
        self.stop(record(self.IDENT, keyring={"format": ctl.PAIRING_FORMAT, "present": False}), "contradicts")
        self.stop(record(self.FREE, keyring=self.pairing), "contradicts")
        self.stop(record(self.IDENT, keyring={"format": ctl.PAIRING_FORMAT}), "contradicts")

    def test_compatible_reader_only(self) -> None:
        self.stop(record(self.IDENT, keyring={**self.pairing, "format": "aegis-keyring-pairing/2"}), "unsupported")
        self.stop(record(self.IDENT, keyring="yes"), "unsupported")

    def test_malformed_pairings(self) -> None:
        kid = self.pairing["active"]
        bad = [
            {**self.pairing, "keys": {}},
            {**self.pairing, "keys": {kid: "0" * 64}},
            {**self.pairing, "active": "0123456789abcdef"},
            {**self.pairing, "selector": "file"},
            {**self.pairing, "dir": "../keyring"},
        ]
        for pairing in bad:
            self.stop(record(self.IDENT, keyring=pairing), "malformed")


class BundleMount(unittest.TestCase):
    APP = "services:\n  app:\n    image: x\n    volumes:\n      - {line}\n  worker:\n    image: y\n"

    def needs(self, text: str, extra: str | None = None) -> bool:
        bundle = Path(tempfile.mkdtemp())
        (bundle / "compose.yaml").write_text(text)
        if extra is not None:
            (bundle / "compose.ipv6.yaml").write_text(extra)
        return ctl.Install(bundle).bundle_needs_ring(bundle)

    def test_product_and_fixture(self) -> None:
        product = (HERE.parent / "bundle" / "compose.yaml").read_text()
        self.assertFalse(self.needs(product))
        sys.path.insert(0, str(HERE / "fixtures" / "identity"))
        patch = HERE / "fixtures" / "identity" / "patch-bundle.py"
        bundle = Path(tempfile.mkdtemp())
        (bundle / "compose.yaml").write_text(product)
        loader = importlib.machinery.SourceFileLoader("patch_bundle", str(patch))
        spec = importlib.util.spec_from_loader("patch_bundle", loader)
        self.assertIsNotNone(spec)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        sys.argv = ["patch-bundle.py", str(bundle)]
        self.assertEqual(module.main(), 0)
        self.assertTrue(ctl.Install(bundle).bundle_needs_ring(bundle))
        self.assertTrue(self.needs(self.APP.format(line=ctl.RING_MOUNT)))

    def test_denied_mounts(self) -> None:
        home = "${AEGIS_HOME:?set by aegisctl}"
        denied = [
            self.APP.format(line=ctl.RING_MOUNT.replace(":ro", ":rw")),
            self.APP.format(line=ctl.RING_MOUNT[:-3]),
            self.APP.format(line=f"{home}/identity/store:/run/aegis-identity-store:rw"),
            self.APP.format(line=f"{home}/identity:/run/x:ro"),
            self.APP.format(line=ctl.RING_MOUNT) + f"    volumes:\n      - {ctl.RING_MOUNT}\n",  # worker too
            "services:\n  worker:\n    volumes:\n      - " + ctl.RING_MOUNT + "\n",
        ]
        for text in denied:
            with self.assertRaises(ctl.Refused, msg=text):
                self.needs(text)
        with self.assertRaises(ctl.Refused):
            self.needs(
                self.APP.format(line=ctl.RING_MOUNT),
                extra=f"services:\n  app:\n    volumes:\n      - {home}/identity/retained:/r:ro\n",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
