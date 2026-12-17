# SPDX-License-Identifier: AGPL-3.0-only
"""Strict query parsing (ADR-014: requests are strict, responses are open).

Each operation declares its query parameters. A request is rejected with 400 when it
carries an undeclared parameter (``unknown-parameter``), repeats a parameter, or gives a
value outside the declaration (``validation-error``). Every error names the parameter as
``#/query/<name>``. Unknown parameters are reported first, because a misspelt name
would otherwise also produce misleading value errors.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from aegis_api.problems import FieldError, ProblemError

Kind = Literal["integer", "string", "enum", "enum-list", "date-time"]

_INTEGER = re.compile(r"-?[0-9]{1,12}")
# RFC 3339 date-time with a mandatory offset (Z or +hh:mm).
_RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?(Z|[+-][0-9]{2}:[0-9]{2})"
)


@dataclass(frozen=True)
class QueryParam:
    name: str
    kind: Kind
    minimum: int | None = None
    maximum: int | None = None
    min_length: int | None = None
    max_length: int | None = None
    pattern: str | None = None
    choices: tuple[str, ...] = ()
    default: Any = None


def _error(name: str, code: str, detail: str) -> FieldError:
    return FieldError(f"#/query/{name}", code, detail)


def _parse_one(param: QueryParam, raw: str) -> tuple[Any, FieldError | None]:
    name = param.name
    if raw == "":
        return None, _error(name, "empty-value", "A value is required.")
    match param.kind:
        case "integer":
            if not _INTEGER.fullmatch(raw):
                return None, _error(name, "invalid-integer", "Must be a whole number.")
            value = int(raw)
            low, high = param.minimum, param.maximum
            if (low is not None and value < low) or (high is not None and value > high):
                return None, _error(name, "out-of-range", f"Must be between {low} and {high}.")
            return value, None
        case "string":
            if param.max_length is not None and len(raw) > param.max_length:
                return None, _error(name, "too-long", f"At most {param.max_length} characters.")
            if param.min_length is not None and len(raw) < param.min_length:
                return None, _error(name, "too-short", f"At least {param.min_length} characters.")
            if param.pattern is not None and not re.fullmatch(param.pattern, raw):
                return None, _error(name, "invalid-format", "The value has an invalid format.")
            return raw, None
        case "enum":
            if raw not in param.choices:
                return None, _error(name, "invalid-choice", _choices(param))
            return raw, None
        case "enum-list":
            items = raw.split(",")
            if any(item not in param.choices for item in items):
                return None, _error(name, "invalid-choice", _choices(param))
            if len(set(items)) != len(items):
                return None, _error(name, "duplicate-value", "Each value may appear once.")
            return tuple(items), None
        case "date-time":
            if not _RFC3339.fullmatch(raw):
                return None, _error(name, "invalid-date-time", "Use RFC 3339 with an offset.")
            try:
                return datetime.fromisoformat(raw), None
            except ValueError:
                return None, _error(name, "invalid-date-time", "Use RFC 3339 with an offset.")
    raise AssertionError(param.kind)


def _choices(param: QueryParam) -> str:
    return "Allowed values: " + ", ".join(param.choices) + "."


def parse_query(query: Mapping[str, Sequence[str]], params: Sequence[QueryParam]) -> dict[str, Any]:
    """Return the declared parameters with defaults, or raise a 400 problem.

    ``query`` maps each name to all of its values (Django's ``QueryDict.lists()``).
    """
    declared = {p.name: p for p in params}
    unknown = sorted(name for name in query if name not in declared)
    if unknown:
        raise ProblemError(
            400,
            "unknown-parameter",
            errors=[
                _error(n, "unknown-parameter", "This operation has no parameter of that name.")
                for n in unknown
            ],
        )
    values: dict[str, Any] = {}
    errors: list[FieldError] = []
    for param in params:
        raw_values = list(query.get(param.name, []))
        if not raw_values:
            values[param.name] = param.default
            continue
        if len(raw_values) > 1:
            errors.append(_error(param.name, "repeated", "Give this parameter once."))
            continue
        value, error = _parse_one(param, raw_values[0])
        if error is not None:
            errors.append(error)
        else:
            values[param.name] = value
    if errors:
        raise ProblemError(400, "validation-error", "One or more parameters are not valid.", errors)
    return values
