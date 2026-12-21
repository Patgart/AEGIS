# SPDX-License-Identifier: AGPL-3.0-only
"""Deliberately failing probes for ``test_terminal_diagnostics.py`` (PO-007 F-052).

Not collected by default (the file name does not start with ``test_``) and skipped unless
``AEGIS_TEST_DIAGNOSTICS_CANARY`` is set. Each probe fails while synthetic canary values are
held where earlier failure reports printed them: function arguments, helper arguments, the
terminal transcript, dataclass fields and assertion explanations. The calling test scans the
complete pytest output for the canaries.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime

import pytest

from identity_tests.support import Admin
from identity_tests.terminal import Terminal, start

CANARY = os.environ.get("AEGIS_TEST_DIAGNOSTICS_CANARY", "")
pytestmark = pytest.mark.skipif(not CANARY, reason="diagnostics probe only")

PRINT_SECRETS = (
    "import sys, time; print('secret: ' + sys.argv[1]); print('  ' + sys.argv[1]); time.sleep(3)"
)


def shows_canary() -> Terminal:
    return start(dict(os.environ), [sys.executable, "-c", PRINT_SECRETS, CANARY])


@pytest.fixture
def enrolled() -> Admin:
    return Admin("probe", CANARY, CANARY.encode(), [CANARY], {"recovery_codes": [CANARY]})


def test_probe_terminal_marker_timeout() -> None:
    term = shows_canary()
    term.expect("secret: ")
    term.expect("a marker that never appears", timeout=1.0)


def test_probe_leak_check(enrolled: Admin) -> None:
    from identity_tests.test_recovery_terminal import assert_no_leak

    term = shows_canary()
    term.expect("secret: ")
    assert_no_leak(term, enrolled.password)


def test_probe_helper_argument(enrolled: Admin) -> None:
    from identity_tests.test_recovery_terminal import type_password

    term = start(dict(os.environ), [sys.executable, "-c", "import time; time.sleep(2)"])
    type_password(term, enrolled.password, CANARY)


def test_probe_fixture_argument(enrolled: Admin) -> None:
    assert enrolled.username == "someone else"


def test_probe_prepared_object(enrolled: Admin) -> None:
    from identity.recovery import Prepared

    prepared = Prepared(
        username="probe",
        display_name="Probe",
        new_admin=False,
        account_id="00000000-0000-0000-0000-000000000000",
        credential_version=1,
        started_at=datetime(2026, 12, 21, tzinfo=UTC),
        attempt="hr1-" + "0" * 32,
        ring=None,  # type: ignore[arg-type]
        secret=CANARY.encode(),
        recovery_codes=[CANARY],
        password=CANARY,
    )
    assert prepared is None
