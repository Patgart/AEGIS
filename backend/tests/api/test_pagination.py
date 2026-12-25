# SPDX-License-Identifier: AGPL-3.0-only
"""The shipped keyset pager (``aegis.api.pagination``) against the reference model.

The executable reference pager (``tests/reference_models.py``, ADR-014 F-026) is the oracle:
for deterministic synthetic data, every walk and every change between requests must give
the same pages and the same presence of ``next_cursor`` and ``previous_cursor``. Cursor
integrity, binding, expiry and the ``Link`` header are tested directly.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from aegis.api.pagination import (
    CURSOR_MAX_LENGTH,
    CURSOR_TTL_SECONDS,
    CursorCodec,
    Key,
    KeysetPaginator,
    Page,
    SequenceSource,
    SortSpec,
    link_header,
)
from aegis.api.problems import ProblemError
from tests.reference_models import CursorError, Job, KeysetPager

SORTS = ("created_at", "-created_at", "updated_at", "-updated_at")
SECRET = "synthetic-pagination-test-secret-" + "x" * 40  # not a real secret
OTHER_SECRET = "synthetic-other-pagination-secret-" + "y" * 40
T0 = 1_800_000_000
CURSOR_SHAPE = re.compile(r"[A-Za-z0-9_-]{1,512}")


class Clock:
    def __init__(self, now: int = T0) -> None:
        self.now = now

    def __call__(self) -> float:
        return float(self.now)


def key(job: Job, sort: SortSpec) -> Key:
    return (getattr(job, sort.field), job.id)


def fixture_jobs(count: int = 13) -> list[Job]:
    """Ties in both sort fields, including across page boundaries for small limits."""
    states = ("queued", "running", "succeeded", "failed")
    return [
        Job(
            id=f"job-{(n * 7) % count:02d}",
            created_at=n // 3,
            updated_at=(n * 5) % 4,
            status=states[n % 4],
        )
        for n in range(count)
    ]


class Both:
    """The shipped pager and the reference pager on the same data and requests."""

    def __init__(self, jobs: list[Job], clock: Clock | None = None) -> None:
        self.jobs = jobs
        self.clock = clock or Clock()
        self.codec = CursorCodec(secret=SECRET, fallbacks=[], clock=self.clock)
        self.ours = KeysetPaginator("listJobs", key, self.codec)
        self.ref = KeysetPager()

    def our_page(
        self,
        principal: str = "alice",
        sort: str = "-created_at",
        status: frozenset[str] | None = None,
        limit: int = 3,
        cursor: str | None = None,
        operation: str | None = None,
    ) -> Page[Job]:
        rows = [
            j
            for j in self.jobs
            if principal in j.visible_to and (status is None or j.status in status)
        ]
        pager = self.ours if operation is None else KeysetPaginator(operation, key, self.codec)
        return pager.paginate(
            SequenceSource(rows, key),
            principal=principal,
            sort=sort,
            filters={"status": status},
            limit=limit,
            cursor=cursor,
        )

    def ref_page(self, **kw: Any) -> Any:
        return self.ref.page(self.jobs, **{"principal": "alice", **kw})


def shape(page: Any) -> tuple[list[str], bool, bool]:
    items = [j.id if isinstance(j, Job) else j for j in page.items]
    return items, page.next_cursor is not None, page.previous_cursor is not None


def walk(first: Any, step: Callable[[str], Any], attr: str) -> list[Any]:
    pages = [first]
    while getattr(pages[-1], attr) is not None:
        pages.append(step(getattr(pages[-1], attr)))
        assert len(pages) < 100
    return pages


@pytest.mark.parametrize("sort", SORTS)
@pytest.mark.parametrize("limit", [1, 2, 3, 4, 5, 13, 200])
@pytest.mark.parametrize("status", [None, frozenset({"queued", "failed"})])
def test_walks_match_the_reference_in_both_directions(
    sort: str, limit: int, status: frozenset[str] | None
) -> None:
    both = Both(fixture_jobs())
    kw: dict[str, Any] = {"principal": "alice", "sort": sort, "status": status, "limit": limit}
    ours = walk(both.our_page(**kw), lambda c: both.our_page(**kw, cursor=c), "next_cursor")
    ref = walk(both.ref_page(**kw), lambda c: both.ref_page(**kw, cursor=c), "next_cursor")
    assert [shape(p) for p in ours] == [shape(p) for p in ref]
    # Every matching item exactly once, in the total order (sort value, then id).
    seen = [j.id for p in ours for j in p.items]
    expected = sorted(
        (j for j in both.jobs if status is None or j.status in status),
        key=lambda j: key(j, SortSpec.parse(sort)),
        reverse=sort.startswith("-"),
    )
    assert seen == [j.id for j in expected]
    # Back from the last page with previous_cursor: the same pages in reverse.
    back = walk(ours[-1], lambda c: both.our_page(**kw, cursor=c), "previous_cursor")
    ref_back = walk(ref[-1], lambda c: both.ref_page(**kw, cursor=c), "previous_cursor")
    assert [shape(p)[0] for p in back] == [shape(p)[0] for p in ref_back]
    assert [shape(p)[0] for p in back] == [shape(p)[0] for p in reversed(ours)]


def test_empty_collection_and_first_page_have_no_previous_cursor() -> None:
    both = Both([])
    assert shape(both.our_page()) == ([], False, False)
    both = Both(fixture_jobs(4))
    assert shape(both.our_page(limit=10)) == (shape(both.ref_page(limit=10))[0], False, False)


def mutate_move_ahead(jobs: list[Job], page1: list[str]) -> None:
    next(j for j in jobs if j.id == page1[0]).updated_at = -5  # moved behind (ascending)


def mutate_move_behind(jobs: list[Job], page1: list[str]) -> None:
    later = [j for j in jobs if j.id not in page1]
    later[0].updated_at = -5


def mutate_delete_position(jobs: list[Job], page1: list[str]) -> None:
    jobs[:] = [j for j in jobs if j.id != page1[-1]]


def mutate_hide_later_item(jobs: list[Job], page1: list[str]) -> None:
    later = [j for j in jobs if j.id not in page1]
    later[1].visible_to = {"bob"}


def mutate_hide_position(jobs: list[Job], page1: list[str]) -> None:
    next(j for j in jobs if j.id == page1[-1]).visible_to = {"bob"}


def mutate_leave_filter(jobs: list[Job], page1: list[str]) -> None:
    later = [j for j in jobs if j.id not in page1 and j.status == "queued"]
    later[0].status = "running"


def mutate_enter_filter(jobs: list[Job], page1: list[str]) -> None:
    for j in jobs:
        if j.status == "succeeded":
            j.status = "queued"


def mutate_new_items(jobs: list[Job], page1: list[str]) -> None:
    jobs.append(Job(id="job-new-late", created_at=99, updated_at=99))
    jobs.append(Job(id="job-new-early", created_at=-1, updated_at=-1))


def mutate_delete_first_page(jobs: list[Job], page1: list[str]) -> None:
    jobs[:] = [j for j in jobs if j.id not in page1]  # nothing sorts before page 2 now


MUTATIONS = [
    mutate_delete_first_page,
    mutate_move_ahead,
    mutate_move_behind,
    mutate_delete_position,
    mutate_hide_later_item,
    mutate_hide_position,
    mutate_leave_filter,
    mutate_enter_filter,
    mutate_new_items,
]


@pytest.mark.parametrize("mutation", MUTATIONS, ids=lambda m: m.__name__)
@pytest.mark.parametrize("sort", SORTS)
@pytest.mark.parametrize("status", [None, frozenset({"queued", "running"})])
def test_changes_between_requests_match_the_reference(
    mutation: Callable[[list[Job], list[str]], None], sort: str, status: frozenset[str] | None
) -> None:
    both = Both(fixture_jobs())
    kw: dict[str, Any] = {"principal": "alice", "sort": sort, "status": status, "limit": 3}
    ours1, ref1 = both.our_page(**kw), both.ref_page(**kw)
    assert shape(ours1) == shape(ref1)
    try:
        mutation(both.jobs, shape(ours1)[0])
    except StopIteration, IndexError:
        pytest.skip("no item of this kind under these filters")
    assert ours1.next_cursor is not None and ref1.next_cursor is not None
    ours = walk(
        both.our_page(**kw, cursor=ours1.next_cursor),
        lambda c: both.our_page(**kw, cursor=c),
        "next_cursor",
    )
    ref = walk(
        both.ref_page(**kw, cursor=ref1.next_cursor),
        lambda c: both.ref_page(**kw, cursor=c),
        "next_cursor",
    )
    assert [shape(p) for p in ours] == [shape(p) for p in ref]
    # Previous from the second page reflects current data too.
    if ours[0].previous_cursor is not None:
        prev_ours = both.our_page(**kw, cursor=ours[0].previous_cursor)
        prev_ref = both.ref_page(**kw, cursor=ref[0].previous_cursor)
        assert shape(prev_ours) == shape(prev_ref)


@pytest.mark.parametrize("sort", SORTS)
def test_previous_page_after_everything_later_left(sort: str) -> None:
    """``next_cursor`` of a page read backwards reflects current data after it."""
    both = Both(fixture_jobs())
    kw: dict[str, Any] = {"sort": sort, "limit": 3}
    ours1, ref1 = both.our_page(**kw), both.ref_page(**kw)
    ours2 = both.our_page(**kw, cursor=ours1.next_cursor)
    ref2 = both.ref_page(**kw, cursor=ref1.next_cursor)
    assert ours2.previous_cursor is not None and ref2.previous_cursor is not None
    first = set(shape(ours1)[0])
    for j in both.jobs:
        if j.id not in first:
            j.visible_to = {"bob"}
    back = both.our_page(**kw, cursor=ours2.previous_cursor)
    ref_back = both.ref_page(**kw, cursor=ref2.previous_cursor)
    assert shape(back) == shape(ref_back) == (shape(ours1)[0], False, False)


def test_lost_visibility_is_never_returned_again() -> None:
    both = Both(fixture_jobs())
    first = both.our_page(limit=4)
    hidden = [j for j in both.jobs if j.id not in shape(first)[0]]
    for j in hidden[::2]:
        j.visible_to = {"bob"}
    rest = walk(
        both.our_page(limit=4, cursor=first.next_cursor),
        lambda c: both.our_page(limit=4, cursor=c),
        "next_cursor",
    )
    returned = {j.id for p in rest for j in p.items}
    assert returned.isdisjoint({j.id for j in hidden[::2]})
    assert returned == {j.id for j in hidden[1::2]}


# --- cursor integrity, binding and expiry ------------------------------------------------


def problem_of(call: Callable[[], Any]) -> tuple[int, str, list[dict[str, str]]]:
    with pytest.raises(ProblemError) as info:
        call()
    exc = info.value
    return exc.status_code, exc.problem_code, [e.as_dict() for e in exc.errors]


def invalid(code: str = "invalid-cursor") -> tuple[int, str, list[dict[str, str]]]:
    return (
        400,
        code,
        [{"pointer": "#/query/cursor", "code": code, "detail": "Request the first page again."}],
    )


@pytest.fixture
def both() -> Both:
    return Both(fixture_jobs())


def test_cursor_is_opaque_bounded_url_safe_and_reveals_no_binding(both: Both) -> None:
    page = both.our_page(status=frozenset({"queued", "running"}), limit=2)
    second = both.our_page(
        status=frozenset({"queued", "running"}), limit=2, cursor=page.next_cursor
    )
    for cursor in (page.next_cursor, second.previous_cursor):
        assert cursor is not None and CURSOR_SHAPE.fullmatch(cursor)
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        body = raw[32:].decode()
        assert "alice" not in body and "queued" not in body and "created_at" not in body
        assert set(json.loads(body)) == {"v", "b", "k", "d", "t"}


@pytest.mark.parametrize(
    "change",
    [
        {"principal": "bob"},
        {"sort": "created_at"},
        {"sort": "-updated_at"},
        {"status": frozenset({"queued"})},
        {"operation": "listOtherThings"},
    ],
    ids=lambda c: next(iter(c)),
)
def test_cursor_bound_to_principal_sort_filters_and_operation(
    both: Both, change: dict[str, Any]
) -> None:
    cursor = both.our_page(limit=2).next_cursor
    assert cursor is not None
    assert shape(both.our_page(limit=5, cursor=cursor))[0]  # limit is not bound
    request = {"limit": 2, "cursor": cursor, **change}
    assert problem_of(lambda: both.our_page(**request)) == invalid()


def test_filter_values_are_bound_as_sets(both: Both) -> None:
    status = frozenset({"queued", "running"})
    cursor = both.our_page(status=status).next_cursor
    assert both.our_page(status=frozenset(["running", "queued"]), cursor=cursor)


def tampered(cursor: str) -> list[str]:
    raw = bytearray(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    out = []
    for index in (0, 31, 32, len(raw) - 1):  # MAC start and end, body start and end
        flipped = bytearray(raw)
        flipped[index] ^= 0x01
        out.append(base64.urlsafe_b64encode(bytes(flipped)).decode().rstrip("="))
    return out


def forged(both: Both, payload: dict[str, Any], secret: str = OTHER_SECRET) -> str:
    codec = CursorCodec(secret=secret, fallbacks=[], clock=both.clock)
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(codec._mac(secret, body) + body).decode().rstrip("=")


def test_malformed_altered_and_foreign_cursors_are_invalid(both: Both) -> None:
    good = both.our_page(limit=2).next_cursor
    assert good is not None
    binding = both.codec.binding(
        "listJobs", "alice", SortSpec.parse("-created_at"), {"status": None}
    )
    payload = {"v": 1, "b": binding, "k": [["i", 1], "job-01"], "d": "n", "t": T0}
    candidates = [
        "A",
        "AAAA",
        good[:-1],
        good[:-4],
        good + "A",
        good[:40],
        "A" * 512,
        *tampered(good),
        forged(both, payload),  # right shape, other key
        forged(both, {**payload, "v": 2}, SECRET),  # our key, unknown version
        forged(both, {**payload, "k": [["x", 1], "job-01"]}, SECRET),
        forged(both, {**payload, "k": [["i", True], "job-01"]}, SECRET),
        forged(both, {**payload, "k": [["i", 1], 7]}, SECRET),
        forged(both, {**payload, "d": "sideways"}, SECRET),
        forged(both, {**payload, "t": "yesterday"}, SECRET),
        forged(both, {**payload, "t": T0 + 3600}, SECRET),  # issued in the future
        forged(both, [1, 2, 3], SECRET),  # type: ignore[arg-type]
    ]
    for cursor in candidates:

        def request(c: str = cursor) -> Page[Job]:
            return both.our_page(limit=2, cursor=c)

        assert problem_of(request) == invalid(), cursor
    # The forged well-formed payload with our key is accepted: the check is the MAC.
    assert both.our_page(limit=2, cursor=forged(both, payload, SECRET))


def test_cursor_expires_after_24_hours(both: Both) -> None:
    cursor = both.our_page(limit=2).next_cursor
    both.clock.now = T0 + CURSOR_TTL_SECONDS
    assert both.our_page(limit=2, cursor=cursor)
    both.clock.now = T0 + CURSOR_TTL_SECONDS + 1
    assert problem_of(lambda: both.our_page(limit=2, cursor=cursor)) == invalid("cursor-expired")
    # Binding is checked first: an expired cursor of someone else stays invalid-cursor.
    assert problem_of(lambda: both.our_page(principal="bob", limit=2, cursor=cursor)) == invalid()


def test_cursors_survive_secret_key_rotation(both: Both) -> None:
    cursor = both.our_page(limit=2).next_cursor
    assert cursor is not None
    rotated = CursorCodec(secret=OTHER_SECRET, fallbacks=[SECRET], clock=both.clock)
    pager = KeysetPaginator("listJobs", key, rotated)
    rows = SequenceSource(both.jobs, key)
    page = pager.paginate(
        rows,
        principal="alice",
        sort="-created_at",
        filters={"status": None},
        limit=2,
        cursor=cursor,
    )
    assert shape(page)[0] == shape(both.our_page(limit=2, cursor=cursor))[0]
    dropped = CursorCodec(secret=OTHER_SECRET, fallbacks=[], clock=both.clock)
    pager = KeysetPaginator("listJobs", key, dropped)
    assert (
        problem_of(
            lambda: pager.paginate(
                rows,
                principal="alice",
                sort="-created_at",
                filters={"status": None},
                limit=2,
                cursor=cursor,
            )
        )
        == invalid()
    )


def test_default_codec_uses_the_django_secret_key(settings: Any) -> None:
    settings.SECRET_KEY = SECRET
    settings.SECRET_KEY_FALLBACKS = []
    ours = CursorCodec(clock=Clock())
    explicit = CursorCodec(secret=SECRET, fallbacks=[], clock=Clock())
    spec = SortSpec.parse("-created_at")
    assert ours.binding("listJobs", "a", spec, {}) == explicit.binding("listJobs", "a", spec, {})
    assert ours.sign("b", (1, "x"), "next") == explicit.sign("b", (1, "x"), "next")


def test_datetime_positions_round_trip_exactly() -> None:
    base = datetime(2026, 12, 17, 9, 30, 0, 123456, tzinfo=UTC)
    rows = [Job(id=f"j{n}", created_at=0, updated_at=0) for n in range(6)]
    stamps = {r.id: base + timedelta(microseconds=n // 2) for n, r in enumerate(rows)}

    def dt_key(job: Job, sort: SortSpec) -> Key:
        return (stamps[job.id], job.id)

    pager = KeysetPaginator(
        "listJobs", dt_key, CursorCodec(secret=SECRET, fallbacks=[], clock=Clock())
    )
    source = SequenceSource(rows, dt_key)
    seen: list[str] = []
    cursor = None
    while True:
        page = pager.paginate(
            source, principal="p", sort="created_at", filters={}, limit=1, cursor=cursor
        )
        seen += [j.id for j in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert seen == [f"j{n}" for n in range(6)]
    with pytest.raises(ValueError, match="aware"):
        pager.codec.sign("b", (datetime(2026, 1, 1), "x"), "next")


def test_unbounded_sort_values_cannot_produce_overlong_cursors() -> None:
    codec = CursorCodec(secret=SECRET, fallbacks=[], clock=Clock())
    assert len(codec.sign("b" * 22, ("v" * 200, "x" * 36), "next")) <= CURSOR_MAX_LENGTH
    with pytest.raises(ValueError, match="too long"):
        codec.sign("b" * 22, ("v" * 400, "x"), "next")


# --- Link header ---------------------------------------------------------------------------


def test_link_header_replaces_only_the_cursor() -> None:
    page = Page(items=[1], limit=2, next_cursor="NEXT_c-1", previous_cursor="PREV_c-2")
    query = [
        ("status", "queued,running"),
        ("cursor", "OLD"),
        ("limit", "2"),
        ("created_after", "2026-12-01T00:00:00+01:00"),
    ]
    assert link_header("/api/v1/jobs", query, page) == (
        "</api/v1/jobs?status=queued%2Crunning&limit=2"
        '&created_after=2026-12-01T00%3A00%3A00%2B01%3A00&cursor=NEXT_c-1>; rel="next", '
        "</api/v1/jobs?status=queued%2Crunning&limit=2"
        '&created_after=2026-12-01T00%3A00%3A00%2B01%3A00&cursor=PREV_c-2>; rel="prev"'
    )
    assert link_header("/api/v1/jobs", [], replace(page, previous_cursor=None)) == (
        '</api/v1/jobs?cursor=NEXT_c-1>; rel="next"'
    )
    assert (
        link_header("/api/v1/jobs", query, replace(page, next_cursor=None, previous_cursor=None))
        is None
    )


def test_reference_rejections_have_the_same_codes(both: Both) -> None:
    """Sanity check of the oracle itself for the same situations."""
    cursor = both.ref_page(limit=2).next_cursor
    for kw in ({"principal": "bob"}, {"sort": "created_at"}, {"status": frozenset({"queued"})}):
        with pytest.raises(CursorError, match="invalid-cursor"):
            both.ref_page(**{"limit": 2, "cursor": cursor, **kw})
    with pytest.raises(CursorError, match="cursor-expired"):
        both.ref_page(limit=2, cursor=cursor, now=CURSOR_TTL_SECONDS + 1)
