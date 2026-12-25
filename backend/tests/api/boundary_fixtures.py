# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable protected-boundary fixtures (COORD-20261217-PO-009). Test-only.

Synthetic stand-ins for what WP-004 (sessions), WP-005 (permissions and scope) and
WP-008/015 (jobs) will provide, so that the shipped boundary and paging components
(``aegis.api.boundary``, ``aegis.api.pagination``) can be exercised end to end under the
production settings. None of this is production behaviour: sessions are a fixed in-memory
table of synthetic cookie values, permissions are fixed sets, and jobs are in-memory
records. The views are served only by ``tests.api.urls`` under ``/__test__/boundary/``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from django.middleware.csrf import get_token
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from aegis.api.boundary import SESSION_COOKIE, ProtectedAPIView, SessionBoundaryAuthentication
from aegis.api.pagination import (
    CursorCodec,
    Key,
    KeysetPaginator,
    SequenceSource,
    SortSpec,
    link_header,
)
from tests.api.views import LIST_JOBS_QUERY

TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


@dataclass(frozen=True)
class Principal:
    id: str
    display_name: str
    permissions: frozenset[str]
    is_authenticated: bool = True


# Synthetic session cookie values. Not secrets: they exist only in this test module.
PRINCIPALS = {
    "alice": Principal(
        "00000000-0000-4000-8000-00000000a11c",
        "Synthetic Alice",
        frozenset({"jobs.view", "jobs.cancel"}),
    ),
    "bob": Principal(
        "00000000-0000-4000-8000-000000000b0b", "Synthetic Bob", frozenset({"jobs.view"})
    ),
    "carol": Principal("00000000-0000-4000-8000-0000000ca201", "Synthetic Carol", frozenset()),
}
SESSIONS = {f"synthetic-session-{name}": p for name, p in PRINCIPALS.items()}


@dataclass
class FixtureJob:
    id: str
    kind: str
    status: str
    created_at: datetime
    updated_at: datetime
    visible_to: set[str] = field(default_factory=lambda: {"alice", "bob"})

    def representation(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "is_terminal": self.status in TERMINAL,
            "href": f"/api/v1/jobs/{self.id}",
            "created_at": self.created_at.isoformat().replace("+00:00", "Z"),
            "updated_at": self.updated_at.isoformat().replace("+00:00", "Z"),
            "progress": None,
            "result_href": None,
            "problem": None,
        }


@dataclass
class World:
    """Mutable fixture state, reset by the ``world`` pytest fixture."""

    jobs: dict[str, FixtureJob] = field(default_factory=dict)
    now: float | None = None  # None: the real clock

    def clock(self) -> float:
        return time.time() if self.now is None else self.now


WORLD = World()
BASE_TIME = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def synthetic_jobs(count: int, *, tie_every: int = 3) -> dict[str, FixtureJob]:
    """Deterministic jobs; every ``tie_every`` consecutive jobs share ``created_at`` and
    pairs share ``updated_at``, so ties cross page boundaries."""
    jobs = {}
    states = ("queued", "running", "succeeded", "failed", "cancelling", "cancelled")
    for n in range(count):
        job_id = str(uuid.UUID(int=0x5D0C9A8E_0000_4000_8000_000000000000 + n * 7919 % 9973))
        created = BASE_TIME + timedelta(seconds=n // tie_every)
        jobs[job_id] = FixtureJob(
            id=job_id,
            kind="example.synthetic",
            status=states[n % len(states)],
            created_at=created,
            updated_at=created + timedelta(seconds=(n * 5) % 7 // 2),
        )
    return jobs


class FixtureSessionAuthentication(SessionBoundaryAuthentication):
    def resolve_session(self, request: Request) -> Principal | None:
        return SESSIONS.get(request._request.COOKIES.get(SESSION_COOKIE, ""))


def principal_name(principal: Principal) -> str:
    return next(name for name, p in PRINCIPALS.items() if p is principal)


class RequiresPermission(BasePermission):
    """The view's ``required_permission`` must be in the synthetic principal's set."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        principal = request.user
        return isinstance(principal, Principal) and (
            getattr(view, "required_permission", None) in principal.permissions
        )


class FixtureProtectedView(ProtectedAPIView):
    authentication_classes = (FixtureSessionAuthentication,)
    permission_classes: tuple[type[BasePermission], ...] = (RequiresPermission,)
    required_permission: str | None = None


class FixtureSessionView(FixtureProtectedView):
    """getCurrentSession shape with a synthetic principal; any session may call it."""

    permission_classes: tuple[type[BasePermission], ...] = (IsAuthenticated,)

    def get(self, request: Request) -> Response:
        principal: Principal = request.user  # type: ignore[assignment]
        return Response(
            {
                "principal": {
                    "id": principal.id,
                    "display_name": principal.display_name,
                    "kind": "user",
                },
                "csrf_token": get_token(request._request),
                "expires_at": "2026-12-16T20:00:00Z",
            }
        )


def job_key(job: FixtureJob, sort: SortSpec) -> Key:
    return (getattr(job, sort.field), job.id)


class FixtureJobsView(FixtureProtectedView):
    """listJobs shape over the synthetic jobs: current visibility and filters, keyset paging."""

    required_permission = "jobs.view"
    query_parameters = LIST_JOBS_QUERY

    def get(self, request: Request) -> Response:
        principal: Principal = request.user  # type: ignore[assignment]
        name = principal_name(principal)
        q = self.query
        filters = {k: q[k] for k in ("status", "kind", "created_after", "created_before")}
        rows = [
            j
            for j in WORLD.jobs.values()
            if name in j.visible_to
            and (q["status"] is None or j.status in q["status"])
            and (q["kind"] is None or j.kind == q["kind"])
            and (q["created_after"] is None or j.created_at >= q["created_after"])
            and (q["created_before"] is None or j.created_at < q["created_before"])
        ]
        paginator = KeysetPaginator("listJobs", job_key, CursorCodec(clock=WORLD.clock))
        page = paginator.paginate(
            SequenceSource(rows, job_key),
            principal=principal.id,
            sort=q["sort"],
            filters=filters,
            limit=q["limit"],
            cursor=q["cursor"],
        )
        response = Response(
            {"data": [j.representation() for j in page.items], "page": page.page_object()}
        )
        query = [(k, v) for k, values in request.query_params.lists() for v in values]
        link = link_header(request.path, query, page)
        if link:
            response["Link"] = link
        return response


def visible_job(request: Request, job_id: uuid.UUID) -> FixtureJob:
    """Scope-safe lookup: a job that does not exist and one the caller cannot see are
    the same 404."""
    job = WORLD.jobs.get(str(job_id))
    if job is None or principal_name(request.user) not in job.visible_to:  # type: ignore[arg-type]
        raise NotFound()
    return job


class FixtureJobView(FixtureProtectedView):
    required_permission = "jobs.view"

    def get(self, request: Request, job_id: uuid.UUID) -> Response:
        return Response(visible_job(request, job_id).representation())


class FixtureCancelView(FixtureProtectedView):
    """Only the boundary order (authentication, csrf, permission, visibility); idempotency
    and contention are pinned by the reference model and the PostgreSQL tests."""

    required_permission = "jobs.cancel"

    def post(self, request: Request, job_id: uuid.UUID) -> Response:
        job = visible_job(request, job_id)
        job.status = {"queued": "cancelled", "running": "cancelling"}.get(job.status, job.status)
        body = {k: job.representation()[k] for k in ("id", "status", "is_terminal", "href")}
        return Response(body, status=202, headers={"Location": body["href"]})
