# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I2: the hard admission window (ADR-034 r3 D6, design section 5) on PostgreSQL,
through the production services, with several processes (each with its own connections, like
gunicorn workers) and threads. The 2-worker HTTP case is in ``test_workers.py``.

CC-1 account bound with a completion in flight; CC-2 address bound; CC-3 context bound;
CC-5 completion changes no admission row; CC-7 exact key bound; CC-8 window and retention;
AC-12 identical answers; failure streak separate from admission. Synthetic data only.
"""

from __future__ import annotations

import multiprocessing as mp
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.db import connection, connections

from identity import admission, signin
from identity.enrolment import Origin
from identity.models import Account, AdmissionBudget, AdmissionCounter, SecurityEvent
from identity_tests.conftest import Clock
from identity_tests.support import Browser, code_at, make_account, other_code, parity_errors

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

PASSWORD = "synthetic-admission-pass"  # noqa: S105 - synthetic
T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)  # a window start


@pytest.fixture
def account(view_clock: Clock) -> tuple[Account, bytes]:
    view_clock.now = T0 + timedelta(minutes=1)
    return make_account("operator", PASSWORD, view_clock())


def attempt(username: str, password: str, address: str, clock: Callable[[], datetime]) -> str:
    try:
        signin.password_step(username, password, address=address, clock=clock, origin=Origin())
    except admission.TooManyAttemptsError:
        return "refused"
    except signin.InvalidCredentialsError:
        return "failed"
    except Exception as exc:  # reported, never swallowed: the tests assert there is none
        return f"error:{type(exc).__name__}:{exc}"
    return "verified"


def _process(jobs: list[tuple[str, str, str]], moment: datetime, queue: Any) -> None:
    """One worker-like process: its own connections, 8 threads."""
    results: list[str] = []
    lock = threading.Lock()

    def run(job: tuple[str, str, str]) -> None:
        outcome = attempt(*job, clock=lambda: moment)
        with lock:
            results.append(outcome)
        connection.close()

    threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    queue.put(results)


def run_processes(
    jobs: list[tuple[str, str, str]],
    moment: datetime,
    processes: int = 4,
    alongside: Callable[[], None] | None = None,
) -> list[str]:
    """Run ``jobs`` in worker-like processes; ``alongside`` runs in this process meanwhile
    (started after the fork, so no thread is copied into a child)."""
    connections.close_all()  # nothing shared over fork
    ctx = mp.get_context("fork")
    queue = ctx.Queue()
    chunks = [jobs[i::processes] for i in range(processes)]
    procs = [ctx.Process(target=_process, args=(chunk, moment, queue)) for chunk in chunks]
    for p in procs:
        p.start()
    if alongside is not None:
        alongside()
    results: list[str] = []
    for _ in procs:
        results += queue.get(timeout=300)
    for p in procs:
        p.join(timeout=60)
        assert p.exitcode == 0
    return results


def counter(kind: str, key: str, moment: datetime) -> int:
    row = AdmissionCounter.objects.filter(
        kind=kind, key_digest=key, window_start=admission.window_start(moment)
    ).first()
    return row.attempts if row else 0


def test_cc1_account_bound_holds_across_processes_with_a_completion(
    account: tuple[Account, bytes], view_clock: Clock
) -> None:
    _acct, secret = account
    moment = view_clock()
    legit: list[str] = []

    def legitimate() -> None:
        try:
            pending = signin.password_step(
                "operator", PASSWORD, address="198.51.100.1", clock=lambda: moment, origin=Origin()
            )
            legit.append("verified")
            signin.second_factor_step(
                str(pending.id),
                totp_code=code_at(secret, moment),
                recovery_code=None,
                address="198.51.100.1",
                clock=lambda: moment,
                origin=Origin(),
                create_session=lambda verified: None,
            )
            legit.append("completed")
        except admission.TooManyAttemptsError:
            legit.append("refused")

    jobs = [("operator", f"wrong-{i}", f"203.0.113.{i}") for i in range(32)]
    attack = run_processes(jobs, moment, alongside=legitimate)
    assert len(attack) == 32 and not [r for r in attack if r.startswith("error")]
    starts = attack.count("failed") + legit.count("verified") + legit.count("completed")
    assert starts == admission.ACCOUNT_LIMIT  # exactly the limit, completion included
    assert counter("account", admission.account_key("operator"), moment) == admission.ACCOUNT_LIMIT
    assert attempt("operator", PASSWORD, "198.51.100.2", lambda: moment) == "refused"


def test_cc5_completed_sign_in_changes_no_admission_row(
    account: tuple[Account, bytes], view_clock: Clock
) -> None:
    _acct, secret = account
    moment = view_clock()
    for i in range(3):
        assert attempt("operator", "wrong", f"203.0.113.{i}", lambda: moment) == "failed"
    assert Account.objects.get().failed_streak == 3
    pending = signin.password_step(
        "operator", PASSWORD, address="198.51.100.3", clock=lambda: moment, origin=Origin()
    )
    rows_before = sorted(AdmissionCounter.objects.values_list("kind", "key_digest", "attempts"))
    signin.second_factor_step(
        str(pending.id),
        totp_code=code_at(secret, moment),
        recovery_code=None,
        address="198.51.100.3",
        clock=lambda: moment,
        origin=Origin(),
        create_session=lambda verified: None,
    )
    rows_after = sorted(AdmissionCounter.objects.values_list("kind", "key_digest", "attempts"))
    account_key = admission.account_key("operator")
    # The code step reserved one more slot on its address and account; nothing was reset.
    assert {(k, d): a for k, d, a in rows_after}[("account", account_key)] == 5
    assert {(k, d): a for k, d, a in rows_before}[("account", account_key)] == 4
    assert Account.objects.get().failed_streak == 0  # only the streak resets


def test_cc2_address_bound_over_many_names(view_clock: Clock) -> None:
    moment = T0 + timedelta(minutes=2)
    jobs = [(f"unknown{i % 20}", "wrong", "198.51.100.7") for i in range(64)]
    results = run_processes(jobs, moment)
    assert len(results) == 64 and not [r for r in results if r.startswith("error")]
    assert results.count("failed") == admission.ADDRESS_LIMIT
    assert counter("address", admission.address_key("198.51.100.7"), moment) == 30
    assert attempt("unknown1", "wrong", "198.51.100.8", lambda: moment) == "failed"  # other address


def test_cc3_at_most_five_codes_per_context_each_taking_one_account_slot(
    account: tuple[Account, bytes], view_clock: Clock
) -> None:
    _acct, secret = account
    moment = view_clock()
    pending = signin.password_step(
        "operator", PASSWORD, address="198.51.100.9", clock=lambda: moment, origin=Origin()
    )
    wrong = other_code(code_at(secret, moment))
    barrier = threading.Barrier(32)

    def submit(i: int) -> None:
        barrier.wait()
        try:
            signin.second_factor_step(
                str(pending.id),
                totp_code=wrong,
                recovery_code=None,
                address=f"192.0.2.{i}",
                clock=lambda: moment,
                origin=Origin(),
                create_session=lambda verified: None,
            )
        except signin.InvalidCredentialsError, admission.TooManyAttemptsError:
            pass
        finally:
            connection.close()

    threads = [threading.Thread(target=submit, args=(i,)) for i in range(32)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert counter("account", admission.account_key("operator"), moment) == 1 + 5
    addresses = AdmissionCounter.objects.filter(kind="address").exclude(
        key_digest=admission.address_key("198.51.100.9")
    )
    assert sum(addresses.values_list("attempts", flat=True)) == 5  # refused codes took none


def test_cc7_distinct_keys_are_bounded_exactly(
    account: tuple[Account, bytes], view_clock: Clock, settings: Any
) -> None:
    settings.AEGIS_IDENTITY_KEY_BUDGET = 20
    moment = view_clock()
    jobs = [(f"spray{i}", "wrong", f"10.{i // 250}.{i % 250}.1") for i in range(96)]
    sprayed = run_processes(jobs, moment)
    assert len(sprayed) == 96 and not [r for r in sprayed if r.startswith("error")]
    window = admission.window_start(moment)
    for kind in ("account", "address"):
        keys = AdmissionCounter.objects.filter(kind=kind, window_start=window)
        assert keys.count() == 20 + 1  # budget + the overflow key
        assert keys.filter(key_digest=admission.OVERFLOW_KEY).exists()
        assert AdmissionBudget.objects.get(kind=kind, window_start=window).used == 20
    # The address budget is spent (a new address would share the full overflow key), so the
    # account kind is checked directly: an existing account still gets its own key.
    found = admission.keys_for("198.51.100.10", "operator")
    assert found.account_exists
    assert admission.reserve("account", found.account, 10, moment, own_key=True)
    own = AdmissionCounter.objects.filter(
        kind="account", key_digest=admission.account_key("operator"), window_start=window
    )
    assert own.get().attempts == 1  # the existing account keeps its own key


def test_cc8_window_limit_boundary_and_retention(account: tuple[Account, bytes]) -> None:
    last_second = T0 + timedelta(minutes=14, seconds=59)
    for i in range(10):
        assert attempt("operator", "wrong", f"203.0.113.{i}", lambda: last_second) == "failed"
    try:
        signin.password_step(
            "operator", "wrong", address="203.0.113.99", clock=lambda: last_second, origin=Origin()
        )
    except admission.TooManyAttemptsError as refused:
        assert refused.retry_after == 1
    else:
        pytest.fail("the eleventh attempt was admitted")
    first_second = T0 + timedelta(minutes=15)
    for i in range(10):
        assert attempt("operator", "wrong", f"203.0.114.{i}", lambda: first_second) == "failed"
    assert attempt("operator", "wrong", "203.0.114.99", lambda: first_second) == "refused"
    later = T0 + timedelta(minutes=30)
    attempt("operator", "wrong", "203.0.115.1", lambda: later)
    windows = set(AdmissionCounter.objects.values_list("window_start", flat=True))
    assert windows == {T0 + timedelta(minutes=15), T0 + timedelta(minutes=30)}  # T0 deleted


def test_failure_streak_raises_events_and_is_not_admission(account: tuple[Account, bytes]) -> None:
    moment = T0 + timedelta(minutes=3)
    for i in range(10):
        attempt("operator", "wrong", f"203.0.113.{i}", lambda: moment)
    assert Account.objects.get().failed_streak == 10
    streaks = SecurityEvent.objects.filter(action="sign-in-failure-streak")
    assert sorted(streaks.values_list("target", flat=True)) == ["streak:10", "streak:5"]
    Account.objects.update(failed_streak=0)
    assert attempt("operator", PASSWORD, "203.0.113.50", lambda: moment) == "refused"


def test_http_refusal_is_identical_for_unknown_and_existing_accounts(
    account: tuple[Account, bytes], view_clock: Clock
) -> None:
    view_clock.now = T0 + timedelta(minutes=10)
    answers = []
    for name in ("operator", "nobody"):
        for i in range(10):
            attempt(name, "wrong", f"203.0.113.{i}", view_clock)
        response = Browser("198.51.100.20").send(
            "POST", "/api/v1/session", {"username": name, "password": "wrong"}
        )
        assert response.status_code == 429
        assert response["Retry-After"] == str(5 * 60)
        assert parity_errors("/api/v1/session", "post", response) == []
        answers.append({k: v for k, v in response.json().items() if k != "request_id"})
    assert (
        answers[0]
        == answers[1]
        == {
            "type": "urn:aegis:problem:too-many-attempts",
            "title": "Too many attempts",
            "status": 429,
            "code": "too-many-attempts",
        }
    )


@pytest.mark.parametrize(
    ("address", "same_as"),
    [("2001:db8:1:2::1", "2001:db8:1:2:ffff::9"), ("::ffff:192.0.2.7", "192.0.2.7")],
)
def test_ipv6_is_keyed_by_64_and_mapped_addresses_by_ipv4(address: str, same_as: str) -> None:
    assert admission.address_key(address) == admission.address_key(same_as)
    assert admission.address_key("2001:db8:1:2::1") != admission.address_key("2001:db8:1:3::1")
    with pytest.raises(admission.InvalidAddressError):
        admission.address_key("not-an-address")
