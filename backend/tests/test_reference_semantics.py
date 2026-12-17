# SPDX-License-Identifier: AGPL-3.0-only
"""Fixtures for F-025 (replay authorisation) and F-026 (live keyset paging), ADR-014 rev. 3.

The scenarios in the contract are executed against the reference models, so the contract
text, the models and (later) the runtime tests cannot drift apart silently.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests import contract_rules as rules
from tests.reference_models import CancelService, CursorError, Job, KeysetPager, StillOpenError

DAY = 24 * 3600


def jid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


# --------------------------------------------------------------------------- F-026 paging


def tied_jobs() -> list[Job]:
    # Seven jobs, with ties on created_at (10, 10, 10 and 20, 20) and on updated_at.
    times = [10, 10, 10, 20, 20, 30, 40]
    return [Job(jid(i), created_at=t, updated_at=100 + t % 20) for i, t in enumerate(times)]


def walk(pager: KeysetPager, jobs: list[Job], **kw: Any) -> list[str]:
    seen: list[str] = []
    page = pager.page(jobs, principal="alice", limit=2, **kw)
    seen += page.items
    while page.next_cursor:
        page = pager.page(jobs, principal="alice", limit=2, cursor=page.next_cursor, **kw)
        seen += page.items
    return seen


@pytest.mark.parametrize("sort", ["created_at", "-created_at", "updated_at", "-updated_at"])
def test_unchanged_data_visits_every_item_once_in_order_across_ties(sort: str) -> None:
    jobs = tied_jobs()
    seen = walk(KeysetPager(), jobs, sort=sort)
    attr, desc = sort.lstrip("-"), sort.startswith("-")
    expected = [j.id for j in sorted(jobs, key=lambda j: (getattr(j, attr), j.id), reverse=desc)]
    assert seen == expected


def test_previous_cursor_returns_the_page_before() -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    first = pager.page(jobs, principal="alice", limit=2)
    second = pager.page(jobs, principal="alice", limit=2, cursor=first.next_cursor)
    assert first.previous_cursor is None
    back = pager.page(jobs, principal="alice", limit=2, cursor=second.previous_cursor)
    assert back.items == first.items


def test_moved_sort_key_affects_only_the_moved_item() -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    by_id = {j.id: j for j in jobs}
    first = pager.page(jobs, principal="alice", sort="updated_at", limit=3)
    expected_rest = [
        j.id for j in sorted(jobs, key=lambda j: (j.updated_at, j.id)) if j.id not in first.items
    ]
    # One already-returned item moves ahead of the cursor; one pending item moves behind it.
    repeated, skipped = first.items[0], expected_rest[0]
    by_id[repeated].updated_at = 999
    by_id[skipped].updated_at = 0
    rest = walk_from(pager, jobs, first.next_cursor, sort="updated_at")
    assert rest.count(repeated) == 1  # repeated once more, at its new position
    assert skipped not in rest
    unchanged = [i for i in expected_rest if i != skipped]
    assert [i for i in rest if i != repeated] == unchanged


def walk_from(pager: KeysetPager, jobs: list[Job], cursor: str | None, **kw: Any) -> list[str]:
    seen: list[str] = []
    while cursor:
        page = pager.page(jobs, principal="alice", limit=2, cursor=cursor, **kw)
        seen += page.items
        cursor = page.next_cursor
    return seen


def test_filter_membership_changes_between_pages() -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    running = frozenset({"running"})
    first = pager.page(jobs, principal="alice", sort="created_at", status=running, limit=3)
    pending = [j for j in sorted(jobs, key=lambda j: (j.created_at, j.id))][3:]
    pending[0].status = "succeeded"  # leaves the filter
    jobs[0].status = "succeeded"  # already returned, leaves the filter: no effect
    rest = walk_from(pager, jobs, first.next_cursor, sort="created_at", status=running)
    assert pending[0].id not in rest
    assert rest == [j.id for j in pending[1:]]


def test_new_items_appear_only_after_the_position() -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    first = pager.page(jobs, principal="alice", limit=2)  # default -created_at
    jobs.append(Job(jid(100), created_at=50, updated_at=50))  # newer than page one
    rest = walk_from(pager, jobs, first.next_cursor)
    assert jid(100) not in rest
    assert pager.page(jobs, principal="alice", limit=2).items[0] == jid(100)


def test_lost_visibility_hides_the_item() -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    first = pager.page(jobs, principal="alice", sort="created_at", limit=2)
    hidden = sorted(jobs, key=lambda j: (j.created_at, j.id))[4]
    hidden.visible_to.discard("alice")
    assert hidden.id not in walk_from(pager, jobs, first.next_cursor, sort="created_at")


def test_position_item_may_disappear() -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    first = pager.page(jobs, principal="alice", sort="created_at", limit=2)
    jobs[:] = [j for j in jobs if j.id != first.items[-1]]
    rest = walk_from(pager, jobs, first.next_cursor, sort="created_at")
    assert rest == [j.id for j in sorted(jobs, key=lambda j: (j.created_at, j.id))][1:]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"sort": "created_at"}, "invalid-cursor"),
        ({"status": frozenset({"running"})}, "invalid-cursor"),
        ({"principal": "bob"}, "invalid-cursor"),
        ({"now": DAY + 1}, "cursor-expired"),
    ],
)
def test_cursor_bound_to_sort_filters_principal_and_age(change: dict[str, Any], code: str) -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    cursor = pager.page(jobs, principal="alice", limit=2).next_cursor
    args: dict[str, Any] = {"principal": "alice", "limit": 2, "cursor": cursor, **change}
    with pytest.raises(CursorError) as err:
        pager.page(jobs, **args)
    assert err.value.code == code


def test_altered_cursor_is_invalid() -> None:
    pager, jobs = KeysetPager(), tied_jobs()
    cursor = pager.page(jobs, principal="alice", limit=2).next_cursor
    assert cursor is not None
    altered = cursor[:-2] + ("AA" if not cursor.endswith("AA") else "BB")
    with pytest.raises(CursorError, match="invalid-cursor"):
        pager.page(jobs, principal="alice", limit=2, cursor=altered)


# ------------------------------------------------------------------------ F-025 replay

KEY = "synthetic-key-0001"
KEY2 = "synthetic-key-0002"


def service() -> tuple[CancelService, Job]:
    job = Job(jid(1), 0, 0, status="running")
    other = Job(jid(2), 0, 0, status="running")
    return CancelService({job.id: job, other.id: other}, can_cancel={"alice", "bob"}), job


def run_scenario(scenario: dict[str, Any]) -> tuple[int, str | None, bool, int | None]:
    """Run one contract scenario. Concurrent ones start with A's request (K for J) open."""
    name, ending = scenario["name"], scenario.get("first-request")
    svc, job = service()
    if name == "concurrent-accumulated-bound":
        svc.start("alice", jid(2), key=KEY)  # holds K (for J2)
        svc.start("bob", job.id, key=KEY2)  # holds the lock of J
        out = svc.cancel(
            "alice", job.id, key=KEY, first_ends=ending, other_ends=scenario["other-request"]
        )
        return out.status, out.code, out.replayed, out.retry_after
    if ending is None:
        first = svc.cancel("alice", job.id, key=KEY)
        assert (first.status, first.replayed) == (202, False)
    else:
        svc.start("alice", job.id, key=KEY)
    match name:
        case "allowed-replay":
            out = svc.cancel("alice", job.id, key=KEY, now=60)
        case "revoked-permission":
            svc.can_cancel.discard("alice")
            out = svc.cancel("alice", job.id, key=KEY)
        case "changed-scope":
            job.visible_to.discard("alice")
            out = svc.cancel("alice", job.id, key=KEY)
        case "unauthenticated":
            out = svc.cancel(None, job.id, key=KEY)
        case "csrf-failed":
            out = svc.cancel("alice", job.id, key=KEY, csrf_ok=False)
        case "separate-principal":
            out = svc.cancel("bob", job.id, key=KEY)
        case "separate-principal-denied":
            svc.can_cancel.discard("bob")
            out = svc.cancel("bob", job.id, key=KEY)
        case "key-reused-elsewhere":
            out = svc.cancel("alice", jid(2), key=KEY)
        case "restored-authorisation":
            svc.can_cancel.discard("alice")
            assert svc.cancel("alice", job.id, key=KEY).status == 403
            svc.can_cancel.add("alice")
            out = svc.cancel("alice", job.id, key=KEY, now=DAY - 1)
        case "concurrent-repeat-committed" | "concurrent-repeat-rolled-back":
            out = svc.cancel("alice", job.id, key=KEY, first_ends=ending)
        case "concurrent-repeat-bound":
            out = svc.cancel("alice", job.id, key=KEY, first_ends=ending)
        case "concurrent-other-target":
            out = svc.cancel("alice", jid(2), key=KEY, first_ends=ending)
        case "concurrent-other-principal":
            out = svc.cancel("bob", jid(2), key=KEY, first_ends=ending)
        case "concurrent-job-lock-bound":
            out = svc.cancel("alice", job.id, key=KEY2, first_ends=ending)
        case "expired-record":
            out = svc.cancel("alice", job.id, key=KEY, now=DAY + 1)
        case _:
            raise AssertionError(name)
    return out.status, out.code, out.replayed, out.retry_after


def contract_scenarios() -> list[dict[str, Any]]:
    op = rules.load_contract()["paths"]["/api/v1/jobs/{job_id}/cancel"]["post"]
    scenarios: list[dict[str, Any]] = op["x-aegis-idempotency"]["scenarios"]
    return scenarios


@pytest.mark.parametrize("scenario", contract_scenarios(), ids=lambda s: s["name"])
def test_contract_replay_scenarios_hold_in_the_reference_model(scenario: dict[str, Any]) -> None:
    status, code, replayed, retry_after = run_scenario(scenario)
    assert status == scenario["status"]
    assert replayed == scenario["replayed"]
    assert code == scenario.get("code")
    assert retry_after == scenario.get("retry-after")


def test_denied_callers_cannot_learn_about_keys() -> None:
    """A denied caller gets the same answer whether or not a record exists for the key."""
    for prepare in (False, True):
        svc, job = service()
        if prepare:
            svc.cancel("alice", job.id, key=KEY)
        svc.can_cancel.discard("alice")
        assert svc.cancel("alice", job.id, key=KEY).status == 403
        assert svc.cancel("alice", jid(2), key=KEY).status == 403  # no 422 leak either


def test_only_202_is_stored_and_other_results_release_the_key() -> None:
    svc, job = service()
    job.status = "succeeded"
    assert svc.cancel("alice", job.id, key=KEY).code == "job-finished"
    assert ("alice", KEY) not in svc.records
    assert svc.transitions == []
    job.status = "running"
    assert (svc.cancel("alice", job.id, key=KEY).status, svc.records[("alice", KEY)].job_id) == (
        202,
        job.id,
    )


def test_replay_returns_the_stored_reference_even_after_the_job_moved_on() -> None:
    svc, job = service()
    first = svc.cancel("alice", job.id, key=KEY)
    job.status = "cancelled"
    again = svc.cancel("alice", job.id, key=KEY)
    assert again.replayed and again.body == first.body
    fresh = svc.cancel("alice", job.id)
    assert fresh.body is not None and fresh.body["status"] == "cancelled"


def test_records_expire_after_retention() -> None:
    svc, job = service()
    svc.cancel("alice", job.id, key=KEY)
    late = svc.cancel("alice", job.id, key=KEY, now=DAY + 1)
    assert (late.status, late.replayed) == (202, False)


# ------------------------------------------------------------------- F-027 contention


def test_open_request_is_invisible_until_it_commits() -> None:
    svc, job = service()
    first = svc.start("alice", job.id, key=KEY)
    assert job.status == "running" and svc.records == {} and svc.transitions == []
    svc.commit(first)
    assert job.status == "cancelling" and svc.transitions == [(job.id, "cancelling")]
    assert svc.records[("alice", KEY)].job_id == job.id


def test_rollback_leaves_nothing_and_the_key_is_reusable() -> None:
    svc, job = service()
    svc.rollback(svc.start("alice", job.id, key=KEY))
    assert (job.status, svc.records, svc.transitions) == ("running", {}, [])
    again = svc.cancel("alice", job.id, key=KEY)
    assert (again.status, again.replayed) == (202, False)
    assert svc.transitions == [(job.id, "cancelling")]


def test_one_key_yields_one_committed_transition() -> None:
    svc, job = service()
    job.status = "queued"
    svc.start("alice", job.id, key=KEY)
    outcomes = [svc.cancel("alice", job.id, key=KEY, first_ends="commits") for _ in range(3)]
    assert [o.replayed for o in outcomes] == [True, True, True]
    assert svc.transitions == [(job.id, "cancelled")]


def test_rolled_back_first_use_lets_a_waiting_request_bind_another_target() -> None:
    svc, job = service()
    svc.start("alice", job.id, key=KEY)
    out = svc.cancel("alice", jid(2), key=KEY, first_ends="rolls-back")
    assert (out.status, out.replayed) == (202, False)
    assert svc.records[("alice", KEY)].job_id == jid(2)
    assert svc.cancel("alice", job.id, key=KEY).code == "idempotency-key-reused"


def test_a_waiting_request_needs_to_know_how_the_open_one_ends() -> None:
    svc, job = service()
    svc.start("alice", job.id, key=KEY)
    with pytest.raises(StillOpenError):
        svc.cancel("alice", job.id, key=KEY)


def test_denied_callers_never_wait_for_open_requests() -> None:
    svc, job = service()
    svc.start("alice", job.id, key=KEY)
    svc.can_cancel.discard("alice")
    assert svc.cancel("alice", job.id, key=KEY).status == 403  # no first_ends needed
