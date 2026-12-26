# SPDX-License-Identifier: AGPL-3.0-only
"""Offline data key state tests (WP-006 ADR revision 2, DEV-603). No key bytes, no primitive."""

import unittest

from audit.datakeys import (
    HARD_NONCE_LIMIT,
    SOFT_NONCE_LIMIT,
    BootstrapError,
    Journal,
    RefusedError,
    Ring,
    Step,
    bootstrap,
    encrypt_under,
    interrupted_after_key,
    key_id_for,
    restore_decision,
    rotation_due,
    verify_pending,
)


class BootstrapTests(unittest.TestCase):
    def test_key_id_rule(self) -> None:
        self.assertEqual(len(key_id_for(bytes(32))), 16)
        with self.assertRaises(ValueError):
            key_id_for(bytes(16))

    def test_bootstrap_once(self) -> None:
        ring = Ring()
        bootstrap(ring, "aaaa", "inst-1")
        self.assertEqual(ring.custody, {"aaaa"})
        with self.assertRaises(BootstrapError):
            bootstrap(ring, "bbbb", "inst-1")  # second bootstrap refused

    def test_older_installation_with_rows_refused(self) -> None:
        ring = Ring(rows_present=True)
        with self.assertRaises(BootstrapError):
            bootstrap(ring, "aaaa", "inst-1")
        self.assertEqual(ring.keys, {})

    def test_interrupted_bootstrap_is_pending_and_refused(self) -> None:
        ring = Ring()
        interrupted_after_key(ring, "aaaa")
        with self.assertRaises(BootstrapError):
            bootstrap(ring, "bbbb", "inst-1")  # ordinary bootstrap refused while pending
        with self.assertRaises(BootstrapError):
            verify_pending(ring, "bbbb")  # marker and file disagree: operator decides
        verify_pending(ring, "aaaa")
        self.assertEqual(ring.custody, {"aaaa"})
        self.assertIsNone(ring.pending)

    def test_marker_without_key_file_is_not_completed(self) -> None:
        ring = Ring(pending="cccc")
        with self.assertRaises(BootstrapError):
            verify_pending(ring, "cccc")


class NonceTests(unittest.TestCase):
    def test_soft_and_hard_bounds(self) -> None:
        ring = Ring(keys={"aaaa": "active"})
        ring.usage["aaaa"] = SOFT_NONCE_LIMIT
        self.assertTrue(rotation_due(ring))
        ring.usage["aaaa"] = HARD_NONCE_LIMIT - 1
        self.assertEqual(encrypt_under(ring), "aaaa")
        with self.assertRaises(RefusedError):
            encrypt_under(ring)  # fails closed at 2^32

    def test_exactly_one_active_key(self) -> None:
        ring = Ring(keys={"aaaa": "active", "bbbb": "active"})
        with self.assertRaises(RefusedError):
            encrypt_under(ring)


class JournalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ring = Ring(keys={"old1": "active", "new1": "prepared"}, custody={"old1"})
        self.ring.keys["new1"] = "prepared"
        self.journal = Journal(old="old1", new="new1", rows_under_old=5)

    def test_steps_run_in_order(self) -> None:
        with self.assertRaises(RefusedError):
            self.journal.advance(Step.REWRAPPING, self.ring)  # cannot skip key-written
        self.journal.advance(Step.KEY_WRITTEN, self.ring)
        self.journal.rewrap_batch(3)  # interrupted here: resume from recorded step
        self.assertEqual(self.journal.step, Step.REWRAPPING)
        self.journal.rewrap_batch(2)
        self.assertEqual(self.journal.rows_under_old, 0)

    def test_verified_requires_no_old_rows(self) -> None:
        self.journal.advance(Step.KEY_WRITTEN, self.ring)
        with self.assertRaises(RefusedError):
            self.journal.advance(Step.VERIFIED, self.ring)

    def test_retirement_refused_while_referenced(self) -> None:
        self.journal.advance(Step.KEY_WRITTEN, self.ring)
        self.journal.rewrap_batch(5)
        self.journal.advance(Step.VERIFIED, self.ring)
        self.journal.rows_under_old = 1  # a new reference appears before retirement
        with self.assertRaises(RefusedError):
            self.journal.advance(Step.RETIRED, self.ring)
        self.assertEqual(self.ring.keys["old1"], "active")

    def test_full_rotation(self) -> None:
        self.journal.advance(Step.KEY_WRITTEN, self.ring)
        self.journal.rewrap_batch(5)
        self.journal.advance(Step.VERIFIED, self.ring)
        self.journal.advance(Step.RETIRED, self.ring)
        self.assertEqual(self.ring.keys, {"old1": "retired", "new1": "active"})


class RestoreTests(unittest.TestCase):
    def test_matrix(self) -> None:
        self.assertTrue(restore_decision({"a"}, {"a", "b"}, {"a", "b"}))  # older dump, full ring
        self.assertFalse(restore_decision({"a"}, {"a", "b"}, {"a"}))  # ring != custody
        self.assertTrue(restore_decision({"a"}, {"a"}, {"a"}))
        self.assertFalse(restore_decision({"a", "c"}, {"a"}, {"a"}))  # dump needs missing key
        self.assertFalse(restore_decision({"a"}, {"a", "x"}, {"a"}))  # unlisted key in ring


if __name__ == "__main__":
    unittest.main()
