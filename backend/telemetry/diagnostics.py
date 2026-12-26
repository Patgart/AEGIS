# SPDX-License-Identifier: AGPL-3.0-only
"""Sanitised diagnostic bundle (ADM-014, SEC-003, T-1).

The bundle is built from an explicit allowlist of fields. Nothing is copied from settings,
requests or the environment by default, so a new setting or header cannot leak into it. Every
string that remains is passed through the Redactor, and request data is reduced to a route
template, a status class and a count.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from telemetry.redact import Redactor

BUNDLE_SCHEMA = "aegis-diagnostics/1"
ALLOWED_SETTINGS = frozenset({"product_version", "migration_state", "worker_mode"})
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


@dataclass(frozen=True)
class RequestSample:
    method: str
    route_template: str  # for example "/api/v1/assets/{id}", never the concrete URL
    status: int
    duration_ms: int


def _status_class(status: int) -> str:
    return f"{status // 100}xx" if 100 <= status <= 599 else "other"


def build_bundle(
    *,
    settings: Mapping[str, Any],
    readiness_reasons: Sequence[str],
    storage: Mapping[str, Any],
    metrics_text: str,
    requests: Sequence[RequestSample],
    log_lines: Sequence[str],
    redactor: Redactor,
    known_routes: frozenset[str],
    now: datetime | None = None,
) -> str:
    stamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    counts: dict[str, int] = {}
    for sample in requests:
        # Only templates from the caller's route table and standard methods are kept. A concrete
        # URL, a query string or an unknown method is reported as a fixed placeholder.
        route = sample.route_template if sample.route_template in known_routes else "unknown_route"
        method = sample.method if sample.method in HTTP_METHODS else "OTHER"
        key = redactor(f"{method} {route} {_status_class(sample.status)}")
        counts[key] = counts.get(key, 0) + 1
    bundle = {
        "schema": BUNDLE_SCHEMA,
        "generated_at": stamp,
        "settings": {
            k: redactor(str(v)) for k, v in sorted(settings.items()) if k in ALLOWED_SETTINGS
        },
        "readiness_reasons": sorted({redactor(r) for r in readiness_reasons}),
        "storage": {
            k: storage[k] for k in sorted(storage) if isinstance(storage[k], int | bool | None)
        },
        "metrics": redactor(metrics_text).splitlines(),
        "requests": {"count": len(requests), "by_route_status": dict(sorted(counts.items()))},
        "log_lines": [redactor(line) for line in log_lines[-200:]],
    }
    return json.dumps(bundle, indent=2, sort_keys=True) + "\n"
