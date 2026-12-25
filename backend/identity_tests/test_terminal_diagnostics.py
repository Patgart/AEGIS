# SPDX-License-Identifier: AGPL-3.0-only
"""PO-007 F-052: failure reports of the recovery tests never print synthetic secrets.

Runs the deliberately failing probes of ``diagnostics_probe.py`` in a separate pytest, with
the CI options and with ``--tb=long`` requested explicitly, and scans the complete output
(stdout and stderr) for the canary. The probes need no database.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys

import pytest

from identity_tests.terminal import BACKEND

PROBES = 5


@pytest.mark.parametrize("extra", [[], ["--tb=long"]], ids=["ci-options", "tb-long"])
def test_failure_reports_carry_no_synthetic_secret(extra: list[str]) -> None:
    canary = "synthetic-canary-" + secrets.token_hex(12)
    env = {**os.environ, "AEGIS_TEST_DIAGNOSTICS_CANARY": canary}
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-v",
            "-rA",
            "-p",
            "no:cacheprovider",
            "identity_tests/diagnostics_probe.py",
            "--ds=apidev.identity_settings",
            *extra,
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=BACKEND,
        timeout=300,
        check=False,
    )
    output = run.stdout + run.stderr
    assert run.returncode == 1
    assert f"{PROBES} failed" in output  # every probe really failed and was reported
    leaked = canary in output
    assert not leaked, "a synthetic canary appears in the failure report"
