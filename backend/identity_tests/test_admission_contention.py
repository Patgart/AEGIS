# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I2, F-050 (COORD-20261221-PO-005): first allocation of a new admission key under
contention, on PostgreSQL, deterministic.

Two reservations of the same new key (a repeated new client address, or a repeated unknown
name) both find no counter row. Reservation A is held at that point (the ``before_allocation``
test hook) while reservation B allocates the key, spends a budget unit and commits on its own
connection; then A continues. ADR-034 r3 D6 requires one effective counter per key and window:

- at the last budget slot, A must use B's dedicated key, not the overflow key (else the key
  is split across two counters and more than 30 / 10 verifications start);
- with budget to spare, the key must cost one budget unit, not two;
- the limit, the 429 answer with ``Retry-After`` and existing accounts' own keys are
  unaffected.

Synthetic data only; each test uses its own connections (one per thread).
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from pytest_django import Settings

from identity import admission
from identity.models import AdmissionBudget, AdmissionCounter
from identity_tests.conftest import Clock
from identity_tests.support import Browser, make_account

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

T0 = datetime(2026, 12, 21, 11, 0, tzinfo=UTC)  # a window start
MOMENT = T0 + timedelta(minutes=5)
BUDGET = 50
ADDRESS = "203.0.113.77"
GHOST = "ghost-operator"  # an unknown name


@dataclass(frozen=True)
class Case:
    kind: str
    key: str
    limit: int


CASES = {
    "address": Case("address", admission.address_key(ADDRESS), admission.ADDRESS_LIMIT),
    "unknown-name": Case("account", admission.account_key(GHOST), admission.ACCOUNT_LIMIT),
}


@pytest.fixture
def budget(settings: Settings) -> int:
    settings.AEGIS_IDENTITY_KEY_BUDGET = BUDGET
    return BUDGET


@pytest.fixture
def held() -> Iterator[None]:
    yield
    admission.before_allocation = None


def window() -> datetime:
    return admission.window_start(MOMENT)


def set_used(kind: str, used: int) -> None:
    AdmissionBudget.objects.create(kind=kind, window_start=window(), used=used)


def used(kind: str) -> int:
    row = AdmissionBudget.objects.filter(kind=kind, window_start=window()).first()
    return row.used if row else 0


def attempts(kind: str, key: str) -> int:
    row = AdmissionCounter.objects.filter(kind=kind, key_digest=key, window_start=window()).first()
    return row.attempts if row else 0


def reserve(case: Case, own_key: bool = False) -> bool:
    try:
        return admission.reserve(case.kind, case.key, case.limit, MOMENT, own_key=own_key)
    finally:
        connection.close()


def interleave(case: Case, own_key: bool = False) -> tuple[bool, bool, int]:
    """A finds no row and is held; B reserves and commits; A continues.

    Returns (A admitted, B admitted, number of times the hook held a reservation).
    """
    paused = threading.Event()
    release = threading.Event()
    holder: list[str] = []

    def hook(kind: str, key: str) -> None:
        if threading.current_thread().name == "A" and not holder:
            holder.append(key)
            paused.set()
            assert release.wait(30), "reservation A was never released"

    admission.before_allocation = hook
    results: dict[str, bool] = {}

    def run(name: str) -> None:
        results[name] = reserve(case, own_key)

    a = threading.Thread(target=run, args=("A",), name="A")
    a.start()
    if not paused.wait(30):  # A found an existing row: no first allocation to race
        a.join(30)
        return results.get("A", False), False, 0
    b = threading.Thread(target=run, args=("B",), name="B")
    b.start()
    b.join(30)
    assert not b.is_alive(), "reservation B waited for A (the race was not exercised)"
    release.set()
    a.join(30)
    assert not a.is_alive()
    return results["A"], results["B"], len(holder)


def drain(case: Case) -> int:
    """Reserve the key until refused; return how many more were admitted."""
    admitted = 0
    for _ in range(case.limit + 5):
        if not reserve(case):
            break
        admitted += 1
    return admitted


@pytest.mark.parametrize("name", CASES)
def test_last_budget_slot_is_not_split_into_the_overflow_key(
    name: str, budget: int, held: None
) -> None:
    case = CASES[name]
    set_used(case.kind, budget - 1)  # one budget unit left
    a, b, holds = interleave(case)
    assert (a, b, holds) == (True, True, 1)
    admission.before_allocation = None
    started = int(a) + int(b) + drain(case)
    assert started == case.limit  # at most 30 / 10 verifications start for one key
    assert attempts(case.kind, case.key) == case.limit
    assert attempts(case.kind, admission.OVERFLOW_KEY) == 0  # not split
    assert used(case.kind) == budget


@pytest.mark.parametrize("name", CASES)
def test_budget_to_spare_charges_one_unit_per_new_key(name: str, budget: int, held: None) -> None:
    case = CASES[name]
    a, b, holds = interleave(case)
    assert (a, b, holds) == (True, True, 1)
    assert used(case.kind) == 1
    assert attempts(case.kind, case.key) == 2
    assert AdmissionCounter.objects.filter(kind=case.kind).count() == 1
    admission.before_allocation = None
    assert 2 + drain(case) == case.limit


@pytest.mark.parametrize("name", CASES)
def test_spent_budget_still_uses_the_overflow_key_once(name: str, budget: int, held: None) -> None:
    case = CASES[name]
    set_used(case.kind, budget)
    a, b, holds = interleave(case)
    assert (a, b, holds) == (True, True, 1)
    assert attempts(case.kind, case.key) == 0
    assert attempts(case.kind, admission.OVERFLOW_KEY) == 2
    assert used(case.kind) == budget


def test_http_answers_429_with_retry_after_once_the_contended_address_is_spent(
    budget: int, held: None, view_clock: Clock
) -> None:
    case = CASES["address"]
    set_used("address", budget - 1)
    assert interleave(case)[:2] == (True, True)
    admission.before_allocation = None
    drain(case)
    view_clock.now = MOMENT
    response = Browser(ADDRESS).send(
        "POST", "/api/v1/session", {"username": GHOST, "password": "wrong-synthetic"}
    )
    assert response.status_code == 429
    assert response["Retry-After"] == str(10 * 60)
    assert response.json()["code"] == "too-many-attempts"
    assert attempts("address", case.key) == case.limit
    assert attempts("address", admission.OVERFLOW_KEY) == 0


def test_http_answers_429_once_the_contended_unknown_name_is_spent(
    budget: int, held: None, view_clock: Clock
) -> None:
    case = CASES["unknown-name"]
    set_used("account", budget - 1)
    assert interleave(case)[:2] == (True, True)
    admission.before_allocation = None
    drain(case)
    view_clock.now = MOMENT
    response = Browser("198.51.100.31").send(
        "POST", "/api/v1/session", {"username": GHOST, "password": "wrong-synthetic"}
    )
    assert response.status_code == 429
    assert response["Retry-After"] == str(10 * 60)
    assert attempts("account", case.key) == case.limit
    assert attempts("account", admission.OVERFLOW_KEY) == 0


def test_existing_accounts_keep_their_own_key_when_budget_and_overflow_are_spent(
    budget: int, held: None, view_clock: Clock
) -> None:
    view_clock.now = MOMENT
    make_account("operator", "synthetic-existing-pass", MOMENT)
    set_used("account", budget)
    AdmissionCounter.objects.create(
        kind="account",
        key_digest=admission.OVERFLOW_KEY,
        window_start=window(),
        attempts=admission.ACCOUNT_LIMIT,
    )
    own = Case("account", admission.account_key("operator"), admission.ACCOUNT_LIMIT)
    a, b, _holds = interleave(own, own_key=True)
    assert (a, b) == (True, True)
    assert attempts("account", own.key) == 2
    assert used("account") == budget
    admission.before_allocation = None
    for i in range(admission.ACCOUNT_LIMIT - 2):
        admission.admit(f"198.51.100.{100 + i}", "operator", MOMENT)
    with pytest.raises(admission.TooManyAttemptsError) as refused:
        admission.admit("198.51.100.200", "operator", MOMENT)
    assert refused.value.retry_after == 10 * 60
    with pytest.raises(admission.TooManyAttemptsError):
        admission.admit("198.51.100.201", GHOST, MOMENT)  # unknown names share the overflow
    assert attempts("account", own.key) == admission.ACCOUNT_LIMIT
