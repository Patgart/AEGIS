"""PO-012: a mutation must be durable before its response starts.

A browser can send the next request as soon as it reads the response headers (for
sign-in: the Set-Cookie). If the request transaction committed only during cleanup
after the response, that next request could miss the session or the change. These
tests look at the database from a separate connection at the exact moment the
response starts (ASGI ``http.response.start``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from app.main import create_app
from tests.integration import test_identity
from tests.integration.test_identity import (
    ORIGIN,
    PASSWORDS,
    World,
    members_url,
    superuser,
    unsafe,
)

world = test_identity.world

Probe = Callable[[], object]


def _probing(app: Any, probe: Probe, seen: list[object]) -> Any:
    async def wrapped(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return

        async def probing_send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                seen.append(probe())
            await send(message)

        await app(scope, receive, probing_send)

    return wrapped


def _active_sessions(world: World) -> int:
    with superuser(world.db) as c:
        row = c.execute("SELECT count(*) FROM aegis.sessions WHERE revoked_at IS NULL").fetchone()
    assert row is not None
    return int(row[0])


def test_sign_in_session_is_committed_before_the_response_starts(world: World) -> None:
    seen: list[object] = []
    app = _probing(create_app(world.settings), lambda: _active_sessions(world), seen)
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/session",
            json={"login": "alice", "password": PASSWORDS["alice"]},
            headers={"Origin": ORIGIN},
        )
        assert r.status_code == 200
        assert seen == [1]
        # The cookie works on an immediate follow-up request.
        assert client.get("/api/v1/session").status_code == 200


def test_membership_change_is_committed_before_the_response_starts(world: World) -> None:
    def carol_role() -> object:
        with superuser(world.db) as c:
            row = c.execute(
                "SELECT role FROM aegis.memberships WHERE tenant_id = %s AND account_id = %s",
                (world.tenant_b, world.ids["carol"]),
            ).fetchone()
        return row[0] if row else None

    seen: list[object] = []
    app = _probing(create_app(world.settings), carol_role, seen)
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/session",
            json={"login": "bob", "password": PASSWORDS["bob"]},
            headers={"Origin": ORIGIN},
        )
        csrf = r.json()["csrf_token"]
        seen.clear()
        r = client.patch(
            f"{members_url(world.tenant_b)}/{world.ids['carol']}",
            json={"role": "viewer"},
            headers=unsafe(csrf),
        )
        assert r.status_code == 200
        assert seen == ["viewer"]


def test_sign_out_revocation_is_committed_before_the_response_starts(world: World) -> None:
    seen: list[object] = []
    app = _probing(create_app(world.settings), lambda: _active_sessions(world), seen)
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/session",
            json={"login": "alice", "password": PASSWORDS["alice"]},
            headers={"Origin": ORIGIN},
        )
        csrf = r.json()["csrf_token"]
        seen.clear()
        assert client.delete("/api/v1/session", headers=unsafe(csrf)).status_code == 204
        assert seen == [0]
