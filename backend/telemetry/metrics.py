# SPDX-License-Identifier: AGPL-3.0-only
"""Prometheus text exposition with bounded label cardinality (ADM-014, T-4).

Every label value must come from an allowlist declared when the metric is created. Any other
value is recorded as ``other``, so no request, user, host or secret value can become a label.
The number of series per metric is the product of the allowlist sizes and is capped.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

MAX_SERIES_PER_METRIC = 128
OTHER = "other"
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_LABEL = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
_LabelValues = Mapping[str, frozenset[str]]


def format_value(value: float) -> str:
    """Exact sample value: integers without a fraction, other floats in shortest round-trip form."""
    if float(value).is_integer() and abs(value) < 2**53:
        return str(int(value))
    return repr(float(value))


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


@dataclass
class _Metric:
    name: str
    help_text: str
    kind: Literal["counter", "gauge"]
    allowed: dict[str, frozenset[str]]
    samples: dict[tuple[str, ...], float] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def key(self, labels: Mapping[str, str]) -> tuple[str, ...]:
        if set(labels) != set(self.allowed):
            raise ValueError(f"{self.name}: labels must be exactly {sorted(self.allowed)}")
        return tuple(
            labels[label] if labels[label] in self.allowed[label] else OTHER
            for label in sorted(self.allowed)
        )

    def render(self) -> list[str]:
        lines = [f"# HELP {self.name} {self.help_text}", f"# TYPE {self.name} {self.kind}"]
        label_names = sorted(self.allowed)
        with self.lock:
            items = sorted(self.samples.items())
        for values, value in items:
            if label_names:
                pairs = ",".join(
                    f'{label}="{_escape(v)}"' for label, v in zip(label_names, values, strict=True)
                )
                lines.append(f"{self.name}{{{pairs}}} {format_value(value)}")
            else:
                lines.append(f"{self.name} {format_value(value)}")
        return lines


class Counter:
    def __init__(self, metric: _Metric) -> None:
        self._metric = metric

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        if amount < 0:
            raise ValueError("counters only increase")
        m = self._metric
        key = m.key(labels)
        with m.lock:
            m.samples[key] = m.samples.get(key, 0.0) + amount


class Gauge:
    def __init__(self, metric: _Metric) -> None:
        self._metric = metric

    def set(self, value: float, **labels: str) -> None:
        m = self._metric
        key = m.key(labels)
        with m.lock:
            m.samples[key] = float(value)


class Registry:
    def __init__(self) -> None:
        self._metrics: dict[str, _Metric] = {}

    def _create(
        self,
        name: str,
        help_text: str,
        kind: Literal["counter", "gauge"],
        labels: _LabelValues,
    ) -> _Metric:
        if not _NAME.match(name) or name in self._metrics:
            raise ValueError(f"invalid or duplicate metric name: {name}")
        if not help_text or "\n" in help_text:
            raise ValueError(f"{name}: help text must be one line")
        allowed: dict[str, frozenset[str]] = {}
        series = 1
        for label, values in labels.items():
            if not _LABEL.match(label) or label in {"le", "quantile"}:
                raise ValueError(f"{name}: invalid label {label}")
            allowed[label] = frozenset(values) - {OTHER}
            series *= len(allowed[label]) + 1
        if series > MAX_SERIES_PER_METRIC:
            raise ValueError(f"{name}: {series} series exceed the cap of {MAX_SERIES_PER_METRIC}")
        metric = _Metric(name, help_text, kind, allowed)
        self._metrics[name] = metric
        return metric

    def counter(self, name: str, help_text: str, labels: _LabelValues | None = None) -> Counter:
        return Counter(self._create(name, help_text, "counter", labels or {}))

    def gauge(self, name: str, help_text: str, labels: _LabelValues | None = None) -> Gauge:
        return Gauge(self._create(name, help_text, "gauge", labels or {}))

    def render(self) -> str:
        lines: list[str] = []
        for name in sorted(self._metrics):
            lines.extend(self._metrics[name].render())
        return "\n".join(lines) + "\n" if lines else ""
