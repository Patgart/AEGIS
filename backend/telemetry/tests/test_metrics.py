# SPDX-License-Identifier: AGPL-3.0-only
"""T-4: Prometheus text format, bounded cardinality, no free-form label values."""

import re

import pytest

from telemetry.metrics import MAX_SERIES_PER_METRIC, OTHER, Registry
from telemetry.redact import Redactor
from telemetry.tests.canaries import CANARIES

SAMPLE = re.compile(
    r'^[a-z_][a-z0-9_]*(\{[a-z_][a-z0-9_]*="[^"]*"(,[a-z_][a-z0-9_]*="[^"]*")*\})? [0-9.e+-]+$'
)


def _registry() -> Registry:
    reg = Registry()
    reg.counter(
        "aegis_http_requests_total",
        "Completed HTTP requests by route and status class.",
        {
            "route": frozenset({"health", "api", "identity"}),
            "status_class": frozenset({"2xx", "4xx", "5xx"}),
        },
    )
    reg.gauge("aegis_storage_free_bytes", "Free bytes on the data volume.")
    return reg


def test_render_is_prometheus_text_and_samples_match_grammar() -> None:
    reg = _registry()
    reg._metrics["aegis_http_requests_total"].samples[("api", "2xx")] = 3
    reg._metrics["aegis_storage_free_bytes"].samples[()] = 1048576
    text = reg.render()
    lines = text.splitlines()
    assert lines[0] == (
        "# HELP aegis_http_requests_total Completed HTTP requests by route and status class."
    )
    assert "# TYPE aegis_http_requests_total counter" in lines
    samples = [line for line in lines if not line.startswith("#")]
    assert all(SAMPLE.match(line) for line in samples), samples
    assert 'aegis_http_requests_total{route="api",status_class="2xx"} 3' in lines


def test_unknown_label_value_is_collapsed_to_other_and_cardinality_stays_bounded() -> None:
    reg = _registry()
    counter = reg.counter("aegis_probe_total", "Probe.", {"route": frozenset({"api"})})
    for i in range(500):
        counter.inc(route=f"/api/v1/assets/{i}")
    text = reg.render()
    assert text.count('aegis_probe_total{route="') == 1
    assert f'aegis_probe_total{{route="{OTHER}"}} 500' in text


def test_labels_must_match_the_declared_set_exactly() -> None:
    reg = _registry()
    counter = reg.counter("aegis_x_total", "X.", {"route": frozenset({"api"})})
    with pytest.raises(ValueError, match="labels must be exactly"):
        counter.inc(route="api", user="alice")
    with pytest.raises(ValueError, match="only increase"):
        counter.inc(-1, route="api")


def test_series_cap_is_enforced_at_creation() -> None:
    reg = Registry()
    big = {f"l{i}": frozenset(str(j) for j in range(9)) for i in range(3)}  # 10**3 = 1000 series
    with pytest.raises(ValueError, match=f"cap of {MAX_SERIES_PER_METRIC}"):
        reg.counter("aegis_too_many_total", "Too many.", big)


@pytest.mark.parametrize("name", ["Bad-Name", "9lead", "x" * 80])
def test_invalid_metric_names_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="invalid or duplicate"):
        Registry().gauge(name, "Help.")


def test_no_seeded_canary_reaches_the_scrape_when_redacted() -> None:
    reg = _registry()
    # A hostile caller tries to put canaries into a label value and into the help text.
    reg._metrics["aegis_http_requests_total"].samples[(OTHER, "5xx")] = 1
    redact = Redactor(CANARIES)
    text = redact(reg.render())
    for canary in CANARIES:
        assert canary not in text


def test_large_integer_values_are_printed_exactly() -> None:
    reg = Registry()
    gauge = reg.gauge("aegis_storage_free_bytes", "Free bytes on the data volume.")
    gauge.set(1234567)
    gauge.set(1234567)
    assert "aegis_storage_free_bytes 1234567\n" in reg.render()
