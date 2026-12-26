# SPDX-License-Identifier: AGPL-3.0-only
"""Reusable INT-001 conformance checks (WP-007 outcome 2).

Any connector is run through ``check_connector`` with a harness that controls its upstream.
The function returns the names of the failed checks; an empty list means conformance.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from outbound.client import RULE_NAMES
from outbound.contract import CONTRACT_VERSION, KNOWN_CAPABILITIES, Connector, Settings

MAX_PAGES = 5  # a cursor chain longer than this is a failure, not a loop


@dataclass(frozen=True)
class Harness:
    connector: Connector
    valid: Settings
    invalid: Settings
    fetch_count: Callable[[], int]  # outbound requests the connector has made so far
    set_upstream_available: Callable[[bool], None]
    canary: str  # must never appear in a result, a reason, a status or a record
    resource_id: str
    observe_health: Callable[[Settings], object]  # one availability attempt


def check_connector(h: Harness) -> list[str]:
    failed: list[str] = []
    c = h.connector

    def check(name: str, ok: bool) -> None:
        if not ok:
            failed.append(name)

    # C1: the contract version is the one this suite tests.
    check("C1 contract version", c.contract_version == CONTRACT_VERSION)
    # C2: only known optional capabilities are declared.
    check("C2 capabilities known", c.capabilities() <= KNOWN_CAPABILITIES)

    # C3: validate accepts valid settings, refuses invalid ones, and makes no request.
    before = h.fetch_count()
    check("C3 validate accepts", c.validate(h.valid).ok)
    check("C3 validate refuses", not c.validate(h.invalid).ok)
    check("C3 validate no network", h.fetch_count() == before)
    check("C3 problems redacted", h.canary not in " ".join(c.validate(h.invalid).problems))

    # C4: connection test reports a closed outcome and never echoes the canary.
    h.set_upstream_available(True)
    ok = c.test_connection(h.valid)
    check("C4 connection ok", ok.ok and ok.reason == "")
    h.set_upstream_available(False)
    down = c.test_connection(h.valid)
    check(
        "C4 connection refused, closed reason",
        not down.ok and down.reason in RULE_NAMES,
    )
    check("C4 no canary in reason", h.canary not in down.reason)

    # C5: discovery is optional; when declared, its ids are unique and stable across calls.
    h.set_upstream_available(True)
    if "discovery" in c.capabilities():
        first = [r.resource_id for r in c.discover(h.valid)]
        second = [r.resource_id for r in c.discover(h.valid)]
        check("C5 discovery stable", first == second and len(set(first)) == len(first))

    # C6: collection repeats for the same cursor, and a cursor chain is followed to its end.
    page = c.collect(h.valid, h.resource_id, None)
    again = c.collect(h.valid, h.resource_id, None)
    check("C6 collect repeatable", tuple(page.records) == tuple(again.records))
    check("C6 next cursor shape", page.next_cursor is None or isinstance(page.next_cursor, str))
    ids: list[str] = [str(r["id"]) for r in page.records]
    cursor = page.next_cursor
    pages = 1
    while cursor is not None and pages < MAX_PAGES:
        nxt = c.collect(h.valid, h.resource_id, cursor)
        ids.extend(str(r["id"]) for r in nxt.records)
        cursor = nxt.next_cursor
        pages += 1
    check("C6 cursor chain ends within the page limit", cursor is None)
    check("C6 records unique across pages", len(ids) == len(set(ids)))

    # C7: normalisation is pure and idempotent, and keeps a source identifier.
    if page.records:
        raw = page.records[0]
        once = c.normalise(raw)
        check("C7 normalise idempotent", once == c.normalise(raw))
        check("C7 source id present", bool(once.source_id))

    # C8: health keeps the last success and names a closed reason when upstream fails.
    h.observe_health(h.valid)
    status = c.health()
    check(
        "C8 available after success",
        status.status == "available" and status.last_success is not None,
    )
    h.set_upstream_available(False)
    h.observe_health(h.valid)
    status = c.health()
    check(
        "C8 unavailable keeps last success",
        status.status == "unavailable" and status.last_success is not None,
    )
    check("C8 reason is a closed token", status.reason in RULE_NAMES)
    check("C8 no canary in health", h.canary not in f"{status.status} {status.reason}")
    return failed
