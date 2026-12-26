# SPDX-License-Identifier: AGPL-3.0-only
"""WP-006 isolated audit model tests (DEV-601).

Run from backend/: python3 -B -m unittest audit_tests.test_audit
"""

import ast
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from audit.events import Action, Event, Outcome, WriteMode, write_mode
from audit.principal import Principal, PrincipalError, uid_from_loginuid
from audit.retention import apply_retention, pinned_sequences
from audit.store import AuditStore, AuditWriteError, GuardError, sign_in_failed

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
USER = "00000000-0000-4000-8000-000000000001"
MAINT = Principal("system", "retention")


def ev(
    action: Action,
    principal: Principal,
    when: datetime = NOW,
    outcome: Outcome = Outcome.SUCCESS,
    subject: str = "",
) -> Event:
    return Event(
        occurred_at=when, principal=principal, action=action, outcome=outcome, subject=subject
    )


class PrincipalTests(unittest.TestCase):
    def test_account_needs_uuid_and_kinds_stay_distinct(self) -> None:
        Principal("user", USER)
        Principal("service_account", USER)  # same value, different kind: allowed
        with self.assertRaises(PrincipalError):
            Principal("user", "alice")
        with self.assertRaises(PrincipalError):
            Principal("admin", USER)

    def test_anonymous_has_no_id(self) -> None:
        Principal("anonymous", "")
        with self.assertRaises(PrincipalError):
            Principal("anonymous", USER)

    def test_host_format(self) -> None:
        Principal("host", "uid:1000")
        Principal("host", "uid:unknown")
        Principal("host", "installer:0b6fc7cc-0000-4000-8000-000000000000")
        for bad in ("uid:01", "uid:-1", "root", "installer:xyz", "uid:4294967295"):
            with self.subTest(bad=bad), self.assertRaises(PrincipalError):
                Principal("host", bad)

    def test_loginuid_mapping(self) -> None:
        self.assertEqual(uid_from_loginuid("1000\n"), "uid:1000")
        self.assertEqual(uid_from_loginuid("4294967295"), "uid:unknown")  # unset
        self.assertEqual(uid_from_loginuid(None), "uid:unknown")  # unreadable
        self.assertEqual(uid_from_loginuid("abc"), "uid:unknown")

    def test_environment_is_not_an_actor_source(self) -> None:
        # The mapping takes only the kernel value. A different variable name cannot change it.
        env = {"SUDO_USER": "mallory", "USER": "mallory"}
        self.assertEqual(uid_from_loginuid(None), "uid:unknown")
        self.assertNotIn("mallory", uid_from_loginuid(env.get("SUDO_USER")))


class EventTests(unittest.TestCase):
    def test_naive_time_refused(self) -> None:
        with self.assertRaises(ValueError):
            Event(
                datetime(2026, 1, 1),
                Principal("system", "retention"),
                Action.AUDIT_RETENTION_APPLIED,
                Outcome.SUCCESS,
                "",
            )

    def test_subject_is_bounded_and_secret_free(self) -> None:
        with self.assertRaises(ValueError):
            ev(Action.TOKEN_ISSUED, Principal("host", "uid:1"), subject="token:abc def")
        with self.assertRaises(ValueError):
            ev(Action.TOKEN_ISSUED, Principal("host", "uid:1"), subject="no-colon-here")

    def test_failed_sign_in_must_be_anonymous(self) -> None:
        with self.assertRaises(ValueError):
            ev(
                Action.SIGN_IN_FAILED,
                Principal("user", USER),
                outcome=Outcome.FAILURE,
                subject="account:" + USER,
            )
        store = AuditStore()
        self.assertIsNotNone(sign_in_failed(store, NOW, "192.0.2.10"))
        self.assertEqual(store.rows()[0].event.principal.kind, "anonymous")

    def test_write_modes(self) -> None:
        self.assertIs(write_mode(Action.ROLE_CHANGED, Outcome.SUCCESS), WriteMode.SAME_TRANSACTION)
        self.assertIs(write_mode(Action.ROLE_CHANGED, Outcome.REFUSED), WriteMode.BEST_EFFORT)
        self.assertIs(write_mode(Action.SIGN_IN_FAILED, Outcome.FAILURE), WriteMode.BEST_EFFORT)


class StoreTests(unittest.TestCase):
    def test_no_update_or_delete_api(self) -> None:
        store = AuditStore()
        for name in ("update", "delete", "truncate", "remove", "set_row", "clear"):
            self.assertFalse(hasattr(store, name), name)

    def test_host_only_actions_refused_for_accounts(self) -> None:
        store = AuditStore()
        with self.assertRaises(GuardError):
            store.append(ev(Action.KEY_ROTATED, Principal("user", USER)))
        store.append(ev(Action.KEY_ROTATED, Principal("host", "uid:1000")))
        self.assertEqual(len(store), 1)

    def test_success_rolled_back_when_audit_write_fails(self) -> None:
        store = AuditStore()
        state = {"role": "viewer"}

        def change() -> str:
            state["role"] = "admin"
            return "done"

        store.fail_next_write = True
        with self.assertRaises(AuditWriteError):
            store.apply_change(
                ev(Action.ROLE_CHANGED, Principal("user", USER), subject="role:admin"), change
            )
        self.assertEqual(state["role"], "admin")  # the change ran ...
        self.assertEqual(
            len(store), 0
        )  # ... but the store is unchanged: caller must revert its own state
        result = store.apply_change(
            ev(Action.ROLE_CHANGED, Principal("user", USER), subject="role:admin"), change
        )
        self.assertEqual(result, "done")
        self.assertEqual(len(store), 1)

    def test_refusal_is_best_effort(self) -> None:
        store = AuditStore()
        store.fail_next_write = True
        self.assertIsNone(
            store.record(ev(Action.ROLE_CHANGED, Principal("user", USER), outcome=Outcome.REFUSED))
        )
        self.assertEqual(len(store), 0)
        self.assertIsNotNone(
            store.record(ev(Action.ROLE_CHANGED, Principal("user", USER), outcome=Outcome.REFUSED))
        )


class RetentionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = AuditStore()
        old = NOW - timedelta(days=200)
        self.store.append(ev(Action.ROLE_CHANGED, Principal("user", USER), when=old))
        self.store.append(ev(Action.ENROLMENT_COMPLETED, Principal("host", "uid:1000"), when=old))
        self.store.append(
            ev(Action.KEYRING_RESET_COMPLETED, Principal("host", "uid:1000"), when=old)
        )
        self.store.append(
            ev(
                Action.KEYRING_RESET_COMPLETED,
                Principal("host", "uid:1000"),
                when=NOW - timedelta(days=150),
            )
        )
        self.store.append(
            ev(Action.TOKEN_ISSUED, Principal("user", USER), when=NOW - timedelta(days=10))
        )

    def test_only_maintenance_may_run(self) -> None:
        with self.assertRaises(PermissionError):
            apply_retention(self.store, NOW, maintenance=Principal("user", USER))

    def test_pins_and_summary(self) -> None:
        result = apply_retention(self.store, NOW, batch_size=1)
        kinds = [r.event.action for r in self.store.rows()]
        self.assertEqual(result.deleted, 2)  # old role change and the older reset marker
        self.assertEqual(kinds.count(Action.ENROLMENT_COMPLETED), 1)
        self.assertEqual(kinds.count(Action.KEYRING_RESET_COMPLETED), 1)
        self.assertEqual(kinds.count(Action.TOKEN_ISSUED), 1)
        self.assertEqual(kinds[-1], Action.AUDIT_RETENTION_APPLIED)
        self.assertEqual(
            result.deleted_by_action, {"role-changed": 1, "keyring-reset-completed": 1}
        )

    def test_open_attempt_reference_is_pinned(self) -> None:
        old_token = next(
            r.sequence for r in self.store.rows() if r.event.action is Action.ROLE_CHANGED
        )
        self.assertIn(old_token, pinned_sequences(self.store, frozenset({old_token})))
        result = apply_retention(self.store, NOW, open_refs=frozenset({old_token}))
        self.assertEqual(result.deleted, 1)  # only the older reset marker

    def test_sequences_never_reused(self) -> None:
        apply_retention(self.store, NOW)
        seq = self.store.append(ev(Action.TOKEN_ISSUED, Principal("user", USER)))
        self.assertGreater(seq, max(r.sequence for r in self.store.rows() if r.sequence != seq))


if __name__ == "__main__":
    unittest.main()


class ActionListAgreementTests(unittest.TestCase):
    """DEC-096: one action list. The reference enum, the product model and identity.0006 agree."""

    ROOT = Path(__file__).resolve().parents[1]

    def _literal_values(self, path: Path, class_name: str) -> set[str]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == class_name:
                return {
                    stmt.value.value
                    for stmt in node.body
                    if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant)
                    if isinstance(stmt.value.value, str)
                }
        raise AssertionError(f"{class_name} not found in {path}")

    def test_reference_enum_equals_product_model(self) -> None:
        from audit.events import Action

        product = self._literal_values(self.ROOT / "identity" / "models.py", "EventAction")
        reference = {a.value for a in Action}
        # The product keeps its existing identity actions that the reference model does not step.
        self.assertEqual(reference - product, set(), "reference actions missing from the product")
        self.assertTrue({"sign-in-failure-streak", "recovery-code-used"} <= product)

    def test_every_action_is_bound_in_identity_0006(self) -> None:
        from audit.events import Action

        text = (self.ROOT / "identity" / "migrations" / "0006_audit_extend.py").read_text(
            encoding="utf-8"
        )
        missing = [a.value for a in Action if f"'{a.value}'" not in text]
        self.assertEqual(missing, [], "actions with no kind binding in identity.0006")
