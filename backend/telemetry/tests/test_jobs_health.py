# SPDX-License-Identifier: AGPL-3.0-only
"""Job health scrape: bounded labels, fixed states, no job content (T-4)."""

from telemetry.jobs_health import JOB_STATES, render_job_health
from telemetry.redact import Redactor
from telemetry.tests.canaries import CANARIES


def test_scrape_exports_fixed_states_and_no_job_content() -> None:
    snapshot = {f"status_{s}": float(i) for i, s in enumerate(JOB_STATES)}
    snapshot |= {"oldest_due_seconds": 12.5, "expired_leases": 2.0}
    text = render_job_health(snapshot)
    for state in JOB_STATES:
        assert f'aegis_jobs{{state="{state}"}}' in text
    assert "aegis_jobs_oldest_due_seconds 12.5" in text
    assert "aegis_jobs_expired_leases 2" in text
    assert text.count('aegis_jobs{state="') == len(JOB_STATES)


def test_unknown_state_labels_collapse_and_canaries_never_appear() -> None:
    text = render_job_health({"status_queued": 1.0, "expired_leases": 0.0})
    assert 'state="other"' not in text
    assert Redactor(CANARIES)(text) == text
