# SPDX-License-Identifier: AGPL-3.0-only
"""PO-008 F-053 before-probe against the DEV-048 reconcile API (not committed as a test;
kept in the evidence as a patch). Each test asserts the CORRECT behaviour."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from django.db import connection

from identity import recover, recovery
from identity.models import SecurityEvent
from identity_tests.conftest import Clock
from identity_tests.support import Admin
from identity_tests.test_recovery import (
    _terminate_own_backend,
    admin,  # noqa: F401
    ready,
    run,
)

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")


def aborted() -> int:
    return SecurityEvent.objects.filter(action="host-recovery-aborted").count()


def test_unresolved_commit_is_not_reported_as_not_changed(admin: Admin, view_clock: Clock) -> None:  # noqa: F811
    prepared = ready(admin.username, view_clock)
    inside, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def hold() -> None:
        inside.set()
        assert release.wait(30)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", hold)
        thread = run(lambda: recovery.commit(prepared, clock=view_clock), outcome, "a")
        assert inside.wait(30)
        try:
            check = recovery.reconcile(
                admin.username, prepared.credential_version, since=prepared.started_at
            )
        finally:
            release.set()
            thread.join(30)
            connection.close()
    assert type(outcome["a"]).__name__ == "Result"  # A committed after the check
    assert check.status != "not-changed", "reported not changed while A was unresolved"


def test_cli_records_no_false_abort_while_unresolved(
    admin: Admin,  # noqa: F811
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prepared = ready(admin.username, view_clock)
    inside, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def hold() -> None:
        inside.set()
        assert release.wait(30)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", hold)
        thread = run(lambda: recovery.commit(prepared, clock=view_clock), outcome, "a")
        assert inside.wait(30)
        try:
            code = recover._reconcile(prepared, "commit-not-acknowledged")
        finally:
            release.set()
            thread.join(30)
            connection.close()
    out = capsys.readouterr().out
    assert type(outcome["a"]).__name__ == "Result"
    assert code != 1 and "not changed" not in out, "CLI reported not changed"
    assert aborted() == 0, "false host-recovery-aborted recorded"


def test_rolled_back_attempt_is_not_confirmed_by_another(admin: Admin, view_clock: Clock) -> None:  # noqa: F811
    a = ready(admin.username, view_clock)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", _terminate_own_backend)
        with pytest.raises(recovery.RecoveryUncertainError):
            recovery.commit(a, clock=view_clock)
    connection.close()
    view_clock.advance(seconds=1)
    b = ready(admin.username, view_clock)  # same starting version, after A began
    recovery.commit(b, clock=view_clock)
    check = recovery.reconcile(admin.username, a.credential_version, since=a.started_at)
    assert check.status != "recovered", "attempt B's commit confirmed rolled-back attempt A"
