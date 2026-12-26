# SPDX-License-Identifier: AGPL-3.0-only
"""Job health for the metrics scrape (WP-008 PO-021, ADM-013, T-4).

Takes the snapshot of jobs.store.snapshot and renders gauges with bounded labels. Only the six
fixed job states are label values; no job id, kind, payload or error text is ever exported.
"""

from __future__ import annotations

from collections.abc import Mapping

from telemetry.metrics import Registry

JOB_STATES = ("queued", "running", "cancelling", "succeeded", "failed", "cancelled")


def render_job_health(snapshot: Mapping[str, float]) -> str:
    registry = Registry()
    by_state = registry.gauge(
        "aegis_jobs",
        "Jobs by state from the job table.",
        {"state": frozenset(JOB_STATES)},
    )
    oldest = registry.gauge(
        "aegis_jobs_oldest_due_seconds", "Age in seconds of the oldest due queued job."
    )
    expired = registry.gauge(
        "aegis_jobs_expired_leases", "Running or cancelling jobs whose lease has expired."
    )
    for state in JOB_STATES:
        by_state.set(float(snapshot.get(f"status_{state}", 0.0)), state=state)
    oldest.set(float(snapshot.get("oldest_due_seconds", 0.0)))
    expired.set(float(snapshot.get("expired_leases", 0.0)))
    return registry.render()
