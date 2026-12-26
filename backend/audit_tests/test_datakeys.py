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


class Amendment36Tests(unittest.TestCase):
    """ADR-036 amendments (DEC-092): active key source, lock, archived restore, reset."""

    def test_database_row_decides_and_file_copy_never_switches(self) -> None:
        from audit.datakeys import ActiveRow, checked_file_matches

        row = ActiveRow(active="new1")
        self.assertTrue(checked_file_matches(row, None))
        self.assertFalse(
            checked_file_matches(row, "old1")
        )  # a stale file refuses, it does not switch
        self.assertEqual(row.active, "new1")

    def test_switch_waits_for_open_writers(self) -> None:
        from audit.datakeys import ActiveRow

        row = ActiveRow(active="old1")
        key, _ = row.begin_write()
        self.assertEqual(key, "old1")
        with self.assertRaises(RefusedError):
            row.switch("new1")  # late writer still holds the lock
        row.end_write()
        row.switch("new1")
        self.assertEqual(row.epoch, 1)

    def test_writer_after_switch_uses_new_key(self) -> None:
        from audit.datakeys import ActiveRow

        row = ActiveRow(active="old1")
        row.begin_write()
        row.end_write()
        row.switch("new1")
        key, epoch = row.begin_write()
        self.assertEqual((key, epoch), ("new1", 1))  # no commit can use the old key after verified

    def test_restore_returns_only_custody_listed_archived_keys(self) -> None:
        from audit.datakeys import restore_plan

        returned, ok = restore_plan({"a", "old"}, {"a"}, {"old"}, {"a", "old"})
        self.assertEqual((returned, ok), ({"old"}, True))
        returned, ok = restore_plan({"a", "old"}, {"a"}, {"old"}, {"a"})  # old not in custody
        self.assertFalse(ok)
        returned, ok = restore_plan({"a", "gone"}, {"a"}, set(), {"a"})  # needed key nowhere
        self.assertFalse(ok)
        # F-137: dump key present, but the ring holds a key custody does not list
        returned, ok = restore_plan({"a"}, {"a", "foreign"}, set(), {"a"})
        self.assertFalse(ok)

    def test_restore_clears_counts_and_creates_new_active_key(self) -> None:
        from audit.datakeys import restore_ring

        ring = Ring(
            keys={"old1": "active"},
            custody={"old1"},
            installation="inst",
            usage={"old1": HARD_NONCE_LIMIT - 1},  # restored count must not block the new key
        )
        restore_ring(ring, "new1", set())
        self.assertEqual(ring.active(), "new1")
        self.assertEqual(ring.keys["old1"], "retired")
        self.assertEqual(ring.usage, {})
        self.assertIn("new1", ring.custody)
        self.assertEqual(encrypt_under(ring), "new1")
        with self.assertRaises(RefusedError):
            restore_ring(ring, "new1", set())  # the new key ID must not already exist
        with self.assertRaises(RefusedError):
            restore_ring(Ring(keys={"a": "active"}, custody={"a"}), "old9", {"old9"})  # in archive

    def test_reset_needs_matching_confirmation_and_no_worker(self) -> None:
        from audit.datakeys import ResetState, confirmed_reset

        state = ResetState(keys={"a": "active"})
        with self.assertRaises(RefusedError):
            confirmed_reset(
                state, typed_installation="x", installation="i", typed_rows=3, rows=3, in_use=False
            )
        with self.assertRaises(RefusedError):
            confirmed_reset(
                state, typed_installation="i", installation="i", typed_rows=2, rows=3, in_use=False
            )
        with self.assertRaises(RefusedError):
            confirmed_reset(
                state, typed_installation="i", installation="i", typed_rows=3, rows=3, in_use=True
            )
        self.assertEqual(state.keys, {"a": "active"})

    def test_interrupted_reset_stays_pending_until_repeated(self) -> None:
        from audit.datakeys import ResetState, confirmed_reset, resume_reset

        state = ResetState(keys={"a": "active"})
        with self.assertRaises(RuntimeError):
            confirmed_reset(
                state,
                typed_installation="i",
                installation="i",
                typed_rows=3,
                rows=3,
                in_use=False,
                interrupt_after_mark=True,
            )
        self.assertTrue(state.pending)
        with self.assertRaises(RefusedError):
            resume_reset(state)  # no automatic resume


if __name__ == "__main__":
    unittest.main()
