"""WP-003 evidence: identity, sessions, CSRF and tenant isolation (AC-02, AC-03).

Runs against real PostgreSQL with the runtime role. World: instance admin ``root``;
tenant A (admin alice, viewer carol); tenant B (admin bob, admin carol).
"""

from __future__ import annotations

import io
import json
import logging
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import cli
from app.api.deps import cookie_name
from app.core.config import Settings
from app.core.database import create_db_engine
from app.core.logging import JsonFormatter
from app.identity.credentials import PasswordService
from app.main import create_app
from tests.integration.conftest import Database, alembic

ORIGIN = "http://testserver"
PASSWORDS = {
    "root": "root-password-0001",
    "alice": "alice-password-0001",
    "bob": "bob-password-00001",
    "carol": "carol-password-0001",
    "dave": "dave-password-00001",
}


def settings_for(db: Database, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "public_origin": ORIGIN,
        "session_cookie_secure": False,
        "password_hash_time_cost": 1,
        "password_hash_memory_kib": 1024,
        "password_hash_parallelism": 1,
    }
    values.update(overrides)
    return db.settings(db.runtime, **values)


def run_cli(settings: Settings, monkeypatch: pytest.MonkeyPatch, stdin: str, *argv: str) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    return cli.main(list(argv), settings=settings)


@dataclass
class World:
    db: Database
    settings: Settings
    tenant_a: uuid.UUID
    tenant_b: uuid.UUID
    ids: dict[str, uuid.UUID]


@pytest.fixture
def world(database: Database, monkeypatch: pytest.MonkeyPatch) -> World:
    assert alembic(database, "upgrade", "head").returncode == 0
    s = settings_for(database)
    root = PASSWORDS["root"]
    assert run_cli(s, monkeypatch, root + "\n", "bootstrap", "--login", "Root") == 0
    for name in ("alice", "bob", "carol", "dave"):
        assert (
            run_cli(
                s,
                monkeypatch,
                f"{root}\n{PASSWORDS[name]}\n",
                "create-account",
                "--as",
                "root",
                "--login",
                name,
            )
            == 0
        )
    assert (
        run_cli(
            s,
            monkeypatch,
            root + "\n",
            "create-tenant",
            "--as",
            "root",
            "--name",
            "Tenant A",
            "--admin",
            "alice",
        )
        == 0
    )
    assert (
        run_cli(
            s,
            monkeypatch,
            root + "\n",
            "create-tenant",
            "--as",
            "root",
            "--name",
            "Tenant B",
            "--admin",
            "bob",
        )
        == 0
    )
    with superuser(database) as c:
        ids = {r[0]: r[1] for r in c.execute("SELECT login, id FROM aegis.accounts")}
        tenants = {r[0]: r[1] for r in c.execute("SELECT name, id FROM aegis.tenants")}
        c.execute(
            "INSERT INTO aegis.memberships VALUES (%s, %s, 'viewer')",
            (tenants["Tenant A"], ids["carol"]),
        )
        c.execute(
            "INSERT INTO aegis.memberships VALUES (%s, %s, 'tenant_admin')",
            (tenants["Tenant B"], ids["carol"]),
        )
    return World(database, s, tenants["Tenant A"], tenants["Tenant B"], ids)


def superuser(db: Database) -> psycopg.Connection:
    from tests.integration.conftest import ADMIN_URL

    assert ADMIN_URL
    info = psycopg.conninfo.conninfo_to_dict(ADMIN_URL)
    info["dbname"] = db.name
    return psycopg.connect(**info, autocommit=True)  # type: ignore[arg-type]


@pytest.fixture
def app_client(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings)) as client:
        yield client


def new_client(world: World) -> TestClient:
    return TestClient(create_app(world.settings))


def login(client: TestClient, name: str, password: str | None = None) -> str:
    r = client.post(
        "/api/v1/session",
        json={"login": name, "password": password or PASSWORDS[name]},
        headers={"Origin": ORIGIN},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["csrf_token"])


def unsafe(csrf: str) -> dict[str, str]:
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf}


def members_url(tenant: uuid.UUID) -> str:
    return f"/api/v1/tenants/{tenant}/memberships"


def audit_rows(world: World, action: str) -> list[tuple[object, ...]]:
    with superuser(world.db) as c:
        return c.execute(
            "SELECT outcome, actor_type, actor_id, tenant_id, details, request_id "
            "FROM aegis.audit_events WHERE action = %s ORDER BY id",
            (action,),
        ).fetchall()


# --- bootstrap ------------------------------------------------------------------------


def test_bootstrap_is_one_time(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    code = run_cli(world.settings, monkeypatch, "another-password-1\n", "bootstrap", "--login", "x")
    assert code == cli.EXIT_ALREADY
    with superuser(world.db) as c:
        assert c.execute(
            "SELECT count(*) FROM aegis.accounts WHERE is_instance_admin"
        ).fetchone() == (1,)


def test_concurrent_bootstrap_creates_exactly_one_admin(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert alembic(database, "upgrade", "head").returncode == 0
    s = settings_for(database)

    # sys.stdin cannot differ per thread, so this calls the bootstrap function the CLI uses.
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda i: _bootstrap_direct(s, i), range(5)))
    assert sorted(results) == [0, 0, 0, 0, 1]
    with superuser(database) as c:
        assert c.execute("SELECT count(*) FROM aegis.accounts").fetchone() == (1,)


def _bootstrap_direct(s: Settings, i: int) -> int:
    engine = create_db_engine(s)
    try:
        with engine.connect() as conn, conn.begin():
            created = conn.execute(
                text("SELECT bootstrap_admin(:id, :l, 'x')"),
                {"id": uuid.uuid4(), "l": f"admin{i}"},
            ).scalar_one()
        return 1 if created else 0
    finally:
        engine.dispose()


# --- sign-in, sessions ----------------------------------------------------------------


def test_sign_in_returns_identity_memberships_and_capabilities(
    world: World, app_client: TestClient
) -> None:
    login(app_client, "carol")
    body = app_client.get("/api/v1/session").json()
    assert body["account"]["login"] == "carol"
    roles = {m["tenant_name"]: (m["role"], m["capabilities"]) for m in body["memberships"]}
    assert roles["Tenant A"] == (
        "viewer",
        ["analytics:read", "domains:read", "memberships:read", "reports:read"],
    )
    assert roles["Tenant B"][0] == "tenant_admin"
    assert "memberships:manage" in roles["Tenant B"][1]
    assert "password" not in json.dumps(body).lower()


def test_login_is_case_and_width_normalized(world: World, app_client: TestClient) -> None:
    login(app_client, "\uff21\uff2c\uff29\uff23\uff25", PASSWORDS["alice"])  # fullwidth ALICE


def test_wrong_password_and_unknown_login_are_indistinguishable(
    world: World, app_client: TestClient
) -> None:
    a = app_client.post(
        "/api/v1/session",
        json={"login": "alice", "password": "wrong-password-x"},
        headers={"Origin": ORIGIN},
    )
    b = app_client.post(
        "/api/v1/session",
        json={"login": "nobody", "password": "wrong-password-x"},
        headers={"Origin": ORIGIN},
    )
    assert a.status_code == b.status_code == 401
    strip = lambda r: {k: v for k, v in r.json()["error"].items() if k != "request_id"}  # noqa: E731
    assert (
        strip(a)
        == strip(b)
        == {"code": "invalid_credentials", "message": "Invalid login or password"}
    )
    assert "set-cookie" not in a.headers


def test_login_requires_same_origin(world: World, app_client: TestClient) -> None:
    for headers in ({}, {"Origin": "https://evil.example"}):
        r = app_client.post(
            "/api/v1/session",
            json={"login": "alice", "password": PASSWORDS["alice"]},
            headers=headers,
        )
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "csrf_failed"


def test_rejections_log_origin_and_cookie_presence_without_secrets(
    world: World, app_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="aegis.api.auth")
    for origin in ("http://localhost:8000", "not an origin\r\nx"):
        app_client.post(
            "/api/v1/session",
            json={"login": "alice", "password": PASSWORDS["alice"]},
            headers={"Origin": origin},
        )
    tenant_path = f"/api/v1/tenants/{world.tenant_a}/domains"
    app_client.get(tenant_path)  # no session cookie
    app_client.cookies.set(cookie_name(world.settings), "made-up-token")
    app_client.get(tenant_path)
    app_client.cookies.clear()
    # A signed-in mutation from the wrong origin on an identifier-bearing path.
    login = app_client.post(
        "/api/v1/session",
        json={"login": "alice", "password": PASSWORDS["alice"]},
        headers={"Origin": ORIGIN},
    )
    assert login.status_code == 200
    app_client.post(
        tenant_path,
        json={"name": "diag.example"},
        headers={"Origin": "http://localhost:8000", "X-CSRF-Token": login.json()["csrf_token"]},
    )
    app_client.cookies.clear()

    fields = [getattr(r, "fields", {}) for r in caplog.records]
    rejected = [f for f in fields if "observed_origin" in f]
    assert [f["observed_origin"] for f in rejected] == [
        "http://localhost:8000",
        "(malformed)",
        "http://localhost:8000",
    ]
    # Route templates only: identifiers in the path never reach the log (PO-018).
    assert {
        f["route"]
        for f in fields
        if "route" in f and ("observed_origin" in f or "session_presented" in f)
    } == {
        "/session",
        "/tenants/{tenant_id}/domains",
    }
    assert all(f["configured_origin"] == world.settings.public_origin for f in rejected)
    presence = [f["session_presented"] for f in fields if "session_presented" in f]
    assert presence == [False, True]
    # As written to stdout: the diagnostic fields survive redaction, secrets do not appear.
    lines = [JsonFormatter().format(r) for r in caplog.records if r.name.startswith("aegis.")]
    assert any('"observed_origin": "http://localhost:8000"' in line for line in lines)
    assert any('"session_presented": true' in line for line in lines)
    text = "\n".join(lines) + repr(fields)
    assert PASSWORDS["alice"] not in text and "made-up-token" not in text
    assert str(world.tenant_a) not in text


def test_repeated_failures_lock_the_login(world: World, app_client: TestClient) -> None:
    for _ in range(world.settings.login_lock_threshold):
        app_client.post(
            "/api/v1/session",
            json={"login": "dave", "password": "not-the-password"},
            headers={"Origin": ORIGIN},
        )
    r = app_client.post(
        "/api/v1/session",
        json={"login": "dave", "password": PASSWORDS["dave"]},
        headers={"Origin": ORIGIN},
    )
    assert r.status_code == 401
    # Other accounts are unaffected.
    login(app_client, "alice")
    reasons = [row[4]["reason"] for row in audit_rows(world, "session.login") if row[0] == "failed"]
    assert reasons[-1] == "locked"


def test_sign_out_revokes_session(world: World, app_client: TestClient) -> None:
    csrf = login(app_client, "alice")
    cookie = app_client.cookies.get("aegis_session")
    assert app_client.delete("/api/v1/session", headers=unsafe(csrf)).status_code == 204
    assert app_client.get("/api/v1/session").status_code == 401
    with new_client(world) as replay:
        replay.cookies.set("aegis_session", cookie)
        assert replay.get("/api/v1/session").status_code == 401


def test_new_token_on_every_sign_in(world: World, app_client: TestClient) -> None:
    login(app_client, "alice")
    first = app_client.cookies.get("aegis_session")
    login(app_client, "alice")
    assert app_client.cookies.get("aegis_session") != first


@pytest.mark.parametrize("column", ["last_seen_at", "expires_at"])
def test_idle_and_absolute_expiry(world: World, app_client: TestClient, column: str) -> None:
    login(app_client, "alice")
    with superuser(world.db) as c:
        c.execute(f"UPDATE aegis.sessions SET {column} = now() - interval '1 day'")
    assert app_client.get("/api/v1/session").status_code == 401


@pytest.mark.parametrize("command", ["set-password", "disable-account"])
def test_password_change_and_disable_revoke_sessions(
    world: World, app_client: TestClient, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    # carol shares Tenant B's administration with bob, so disabling her is allowed.
    login(app_client, "carol")
    stdin = PASSWORDS["root"] + "\n" + "brand-new-password-1\n"
    assert (
        run_cli(world.settings, monkeypatch, stdin, command, "--as", "root", "--login", "carol")
        == 0
    )
    assert app_client.get("/api/v1/session").status_code == 401


def test_cli_rejects_non_admin_operator(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    code = run_cli(
        world.settings,
        monkeypatch,
        PASSWORDS["alice"] + "\n",
        "create-tenant",
        "--as",
        "alice",
        "--name",
        "Sneaky",
        "--admin",
        "alice",
    )
    assert code == cli.EXIT_AUTH


def test_secure_cookie_attributes(world: World) -> None:
    secure = settings_for(world.db, session_cookie_secure=True)
    with TestClient(create_app(secure), base_url="https://testserver") as client:
        r = client.post(
            "/api/v1/session",
            json={"login": "alice", "password": PASSWORDS["alice"]},
            headers={"Origin": ORIGIN},
        )
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-aegis_session=")
    for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert attribute.lower() in cookie.lower()


# --- CSRF -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": ORIGIN},
        {"Origin": ORIGIN, "X-CSRF-Token": "forged"},
        {"Origin": "https://evil.example", "X-CSRF-Token": "VALID"},
    ],
)
def test_mutations_require_origin_and_csrf_token(
    world: World, app_client: TestClient, headers: dict[str, str]
) -> None:
    csrf = login(app_client, "alice")
    headers = {k: (csrf if v == "VALID" else v) for k, v in headers.items()}
    carol = f"{members_url(world.tenant_a)}/{world.ids['carol']}"
    r = app_client.patch(carol, json={"role": "viewer"}, headers=headers)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "csrf_failed"
    ok = app_client.patch(carol, json={"role": "viewer"}, headers=unsafe(csrf))
    assert ok.status_code == 200


# --- tenant isolation and authorization -----------------------------------------------


def test_foreign_and_unknown_tenants_are_indistinguishable(
    world: World, app_client: TestClient
) -> None:
    csrf = login(app_client, "alice")
    foreign = app_client.get(members_url(world.tenant_b))
    unknown = app_client.get(members_url(uuid.uuid4()))
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json()["error"]["code"] == unknown.json()["error"]["code"] == "not_found"
    bob = world.ids["bob"]
    for r in (
        app_client.patch(
            f"{members_url(world.tenant_b)}/{bob}", json={"role": "viewer"}, headers=unsafe(csrf)
        ),
        app_client.delete(f"{members_url(world.tenant_b)}/{bob}", headers=unsafe(csrf)),
    ):
        assert r.status_code == 404
    with superuser(world.db) as c:
        assert c.execute(
            "SELECT role FROM aegis.memberships WHERE tenant_id = %s AND account_id = %s",
            (world.tenant_b, bob),
        ).fetchone() == ("tenant_admin",)


def test_member_ids_of_other_tenant_are_not_found_in_own_tenant(
    world: World, app_client: TestClient
) -> None:
    csrf = login(app_client, "alice")
    r = app_client.patch(
        f"{members_url(world.tenant_a)}/{world.ids['bob']}",
        json={"role": "viewer"},
        headers=unsafe(csrf),
    )
    assert r.status_code == 404


def test_listing_is_tenant_scoped_and_paginated(world: World, app_client: TestClient) -> None:
    login(app_client, "carol")
    page = app_client.get(members_url(world.tenant_a), params={"limit": 1}).json()
    assert [m["login"] for m in page["items"]] == ["alice"]
    rest = app_client.get(
        members_url(world.tenant_a), params={"cursor": page["next_cursor"]}
    ).json()
    assert [m["login"] for m in rest["items"]] == ["carol"] and rest["next_cursor"] is None
    b = app_client.get(members_url(world.tenant_b)).json()
    assert sorted(m["login"] for m in b["items"]) == ["bob", "carol"]


def test_viewer_cannot_manage_and_denial_is_audited(world: World, app_client: TestClient) -> None:
    csrf = login(app_client, "carol")
    r = app_client.patch(
        f"{members_url(world.tenant_a)}/{world.ids['alice']}",
        json={"role": "viewer"},
        headers=unsafe(csrf),
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    denied = audit_rows(world, "membership.role_changed")
    assert denied[-1][0] == "denied" and denied[-1][3] == world.tenant_a
    assert denied[-1][4] == {"capability": "memberships:manage"}
    assert denied[-1][5]  # request correlation id recorded
    # Same account is admin in tenant B and may manage there.
    ok = app_client.patch(
        f"{members_url(world.tenant_b)}/{world.ids['bob']}",
        json={"role": "viewer"},
        headers=unsafe(csrf),
    )
    assert ok.status_code == 200


def test_instance_admin_has_no_implicit_tenant_access(world: World, app_client: TestClient) -> None:
    login(app_client, "root")
    assert app_client.get("/api/v1/session").json()["memberships"] == []
    assert app_client.get(members_url(world.tenant_a)).status_code == 404


def test_membership_removal_takes_effect_on_next_request(world: World) -> None:
    with new_client(world) as carol, new_client(world) as bob:
        login(carol, "carol")
        assert carol.get(members_url(world.tenant_b)).status_code == 200
        bob_csrf = login(bob, "bob")
        assert (
            bob.delete(
                f"{members_url(world.tenant_b)}/{world.ids['carol']}", headers=unsafe(bob_csrf)
            ).status_code
            == 204
        )
        assert carol.get(members_url(world.tenant_b)).status_code == 404
        names = [m["tenant_name"] for m in carol.get("/api/v1/session").json()["memberships"]]
        assert names == ["Tenant A"]


def test_last_admin_cannot_be_demoted_or_removed(world: World, app_client: TestClient) -> None:
    csrf = login(app_client, "alice")
    alice = world.ids["alice"]
    for r in (
        app_client.patch(
            f"{members_url(world.tenant_a)}/{alice}", json={"role": "viewer"}, headers=unsafe(csrf)
        ),
        app_client.delete(f"{members_url(world.tenant_a)}/{alice}", headers=unsafe(csrf)),
    ):
        assert r.status_code == 409 and r.json()["error"]["code"] == "last_admin"


def test_concurrent_mutual_removal_never_leaves_zero_admins(world: World) -> None:
    # Tenant B has two admins (bob, carol). Each removes the other at the same time.
    for _ in range(10):
        with superuser(world.db) as c:
            c.execute(
                "INSERT INTO aegis.memberships VALUES (%s, %s, 'tenant_admin') "
                "ON CONFLICT (tenant_id, account_id) DO UPDATE SET role = 'tenant_admin'",
                (world.tenant_b, world.ids["carol"]),
            )
            c.execute(
                "UPDATE aegis.memberships SET role = 'tenant_admin' WHERE tenant_id = %s",
                (world.tenant_b,),
            )
            c.execute(
                "INSERT INTO aegis.memberships VALUES (%s, %s, 'tenant_admin') "
                "ON CONFLICT DO NOTHING",
                (world.tenant_b, world.ids["bob"]),
            )
        with new_client(world) as b, new_client(world) as c2:
            b_csrf, c_csrf = login(b, "bob"), login(c2, "carol")
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(
                    b.delete,
                    f"{members_url(world.tenant_b)}/{world.ids['carol']}",
                    headers=unsafe(b_csrf),
                )
                f2 = pool.submit(
                    c2.delete,
                    f"{members_url(world.tenant_b)}/{world.ids['bob']}",
                    headers=unsafe(c_csrf),
                )
                codes = sorted([f1.result().status_code, f2.result().status_code])
        with superuser(world.db) as c:
            admins = c.execute(
                "SELECT count(*) FROM aegis.memberships WHERE tenant_id = %s "
                "AND role = 'tenant_admin'",
                (world.tenant_b,),
            ).fetchone()[0]
        assert admins >= 1, codes
        assert codes in ([204, 404], [204, 409]), codes


# --- member assignment (decision 2026-12-08: instance admin adds, Phase 1) ------------


def _add_member(
    world: World, monkeypatch: pytest.MonkeyPatch, tenant: uuid.UUID, name: str, role: str
) -> int:
    return run_cli(
        world.settings,
        monkeypatch,
        PASSWORDS["root"] + "\n",
        "add-member",
        "--as",
        "root",
        "--tenant",
        str(tenant),
        "--login",
        name,
        "--role",
        role,
    )


def test_api_cannot_add_members(world: World, app_client: TestClient) -> None:
    # No endpoint answers whether a login exists: a tenant admin cannot probe accounts.
    csrf = login(app_client, "alice")
    for name in ("dave", "no-such-login"):
        r = app_client.post(
            members_url(world.tenant_a),
            json={"login": name, "role": "viewer"},
            headers=unsafe(csrf),
        )
        assert r.status_code == 405
    assert (
        "post"
        not in app_client.get("/api/v1/openapi.json").json()["paths"][
            "/api/v1/tenants/{tenant_id}/memberships"
        ]
    )


def test_instance_admin_adds_members_with_the_cli(
    world: World, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _add_member(world, monkeypatch, world.tenant_a, "dave", "viewer") == cli.EXIT_OK
    login(app_client, "dave")
    names = [m["tenant_name"] for m in app_client.get("/api/v1/session").json()["memberships"]]
    assert names == ["Tenant A"]
    created = audit_rows(world, "membership.created")
    assert created[-1][:4] == ("success", "operator_cli", world.ids["root"], world.tenant_a)
    # Duplicates, unknown logins and unknown tenants are refused without changes.
    assert _add_member(world, monkeypatch, world.tenant_a, "dave", "viewer") == cli.EXIT_ERROR
    assert _add_member(world, monkeypatch, world.tenant_a, "nobody", "viewer") == cli.EXIT_ERROR
    assert _add_member(world, monkeypatch, uuid.uuid4(), "dave", "viewer") == cli.EXIT_ERROR


def test_only_instance_admins_can_add_members(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = run_cli(
        world.settings,
        monkeypatch,
        PASSWORDS["alice"] + "\n",
        "add-member",
        "--as",
        "alice",
        "--tenant",
        str(world.tenant_a),
        "--login",
        "dave",
        "--role",
        "tenant_admin",
    )
    assert code == cli.EXIT_AUTH


# --- active-admin invariant (PO-003) --------------------------------------------------


def _cli(world: World, monkeypatch: pytest.MonkeyPatch, command: str, target: str) -> int:
    stdin = PASSWORDS["root"] + "\n"
    return run_cli(world.settings, monkeypatch, stdin, command, "--as", "root", "--login", target)


def _active_admins(world: World, tenant: uuid.UUID) -> int:
    with superuser(world.db) as c:
        row = c.execute(
            "SELECT count(*) FROM aegis.memberships m JOIN aegis.accounts a "
            "ON a.id = m.account_id WHERE m.tenant_id = %s AND m.role = 'tenant_admin' "
            "AND a.disabled_at IS NULL",
            (tenant,),
        ).fetchone()
    assert row is not None
    return int(row[0])


def test_disabling_last_active_tenant_admin_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _cli(world, monkeypatch, "disable-account", "alice") == cli.EXIT_ERROR
    assert "last active tenant admin" in capsys.readouterr().err
    assert _active_admins(world, world.tenant_a) == 1
    assert audit_rows(world, "account.disabled") == []


def test_disabled_peer_admin_does_not_count(
    world: World, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Tenant B: bob and carol are admins. Disabling carol is allowed (bob remains) ...
    assert _cli(world, monkeypatch, "disable-account", "carol") == cli.EXIT_OK
    # ... but afterwards bob is the last *active* admin and cannot step down.
    csrf = login(app_client, "bob")
    bob = world.ids["bob"]
    for r in (
        app_client.patch(
            f"{members_url(world.tenant_b)}/{bob}", json={"role": "viewer"}, headers=unsafe(csrf)
        ),
        app_client.delete(f"{members_url(world.tenant_b)}/{bob}", headers=unsafe(csrf)),
    ):
        assert r.status_code == 409 and r.json()["error"]["code"] == "last_admin"
    # The disabled admin itself may still be demoted or removed.
    carol = world.ids["carol"]
    r = app_client.delete(f"{members_url(world.tenant_b)}/{carol}", headers=unsafe(csrf))
    assert r.status_code == 204
    # And bob cannot be disabled either.
    assert _cli(world, monkeypatch, "disable-account", "bob") == cli.EXIT_ERROR
    assert _active_admins(world, world.tenant_b) == 1


def test_last_active_instance_admin_cannot_disable_itself(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _cli(world, monkeypatch, "disable-account", "root") == cli.EXIT_ERROR
    assert "last active instance administrator" in capsys.readouterr().err
    stdin = PASSWORDS["root"] + "\n" + "second-admin-password\n"
    assert (
        run_cli(
            world.settings,
            monkeypatch,
            stdin,
            "create-account",
            "--as",
            "root",
            "--login",
            "root2",
            "--instance-admin",
        )
        == cli.EXIT_OK
    )
    assert _cli(world, monkeypatch, "disable-account", "root") == cli.EXIT_OK


def test_concurrent_disable_and_removal_keep_an_active_admin(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Tenant B: root disables carol while carol removes bob. Whatever the interleaving,
    # Tenant B must keep at least one active admin.
    for _ in range(10):
        monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORDS["root"] + "\n"))
        with superuser(world.db) as c:
            c.execute("UPDATE aegis.accounts SET disabled_at = NULL")
            c.execute(
                "INSERT INTO aegis.memberships VALUES (%s, %s, 'tenant_admin') "
                "ON CONFLICT (tenant_id, account_id) DO UPDATE SET role = 'tenant_admin'",
                (world.tenant_b, world.ids["bob"]),
            )
        with new_client(world) as carol:
            csrf = login(carol, "carol")
            with ThreadPoolExecutor(max_workers=2) as pool:
                removal = pool.submit(
                    carol.delete,
                    f"{members_url(world.tenant_b)}/{world.ids['bob']}",
                    headers=unsafe(csrf),
                )
                disable = pool.submit(
                    cli.main,
                    ["disable-account", "--as", "root", "--login", "carol"],
                    world.settings,
                )
                outcome = (removal.result().status_code, disable.result())
        assert _active_admins(world, world.tenant_b) >= 1, outcome
        # Exactly one of the two operations can win.
        assert outcome in ((204, cli.EXIT_ERROR), (401, cli.EXIT_OK), (409, cli.EXIT_OK)), outcome


def _create_tenant(world: World, name: str, admin: str) -> int:
    """CLI create-tenant; the caller provides root's password on sys.stdin."""
    return cli.main(
        ["create-tenant", "--as", "root", "--name", name, "--admin", admin], world.settings
    )


def _stranded_tenants(world: World) -> list[str]:
    with superuser(world.db) as c:
        return [
            r[0]
            for r in c.execute(
                "SELECT t.name FROM aegis.tenants t WHERE NOT EXISTS ("
                " SELECT 1 FROM aegis.memberships m JOIN aegis.accounts a ON a.id = m.account_id"
                " WHERE m.tenant_id = t.id AND m.role = 'tenant_admin' AND a.disabled_at IS NULL)"
            )
        ]


def test_tenant_creation_waits_for_a_concurrent_disable(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An uncommitted disable holds dave's row; tenant creation must wait and then refuse.
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORDS["root"] + "\n"))
    with superuser(world.db) as c:
        c.autocommit = False
        c.execute("UPDATE aegis.accounts SET disabled_at = now() WHERE login = 'dave'")
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(_create_tenant, world, "Raced", "dave")
            time.sleep(0.5)
            assert not pending.done(), "tenant creation did not wait for the account row lock"
            c.commit()
            assert pending.result() == cli.EXIT_ERROR
    assert _stranded_tenants(world) == []


def test_concurrent_tenant_creation_and_disable_never_strand_a_tenant(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Root nominates dave as first admin of a new tenant while root disables dave.
    for i in range(10):
        with superuser(world.db) as c:
            c.execute("UPDATE aegis.accounts SET disabled_at = NULL WHERE login = 'dave'")
        # One password line per CLI invocation; both threads read from the same stdin.
        monkeypatch.setattr("sys.stdin", io.StringIO((PASSWORDS["root"] + "\n") * 2))
        with ThreadPoolExecutor(max_workers=2) as pool:
            create = pool.submit(_create_tenant, world, f"Race {i}", "dave")
            disable = pool.submit(
                cli.main, ["disable-account", "--as", "root", "--login", "dave"], world.settings
            )
            outcome = (create.result(), disable.result())
        assert _stranded_tenants(world) == [], outcome
        # Either the tenant exists and the disable was refused, or the reverse.
        assert outcome in ((cli.EXIT_OK, cli.EXIT_ERROR), (cli.EXIT_ERROR, cli.EXIT_OK)), outcome


# --- login throttling (PO-003) --------------------------------------------------------


def _attempt(client: TestClient, password: str) -> int:
    r = client.post(
        "/api/v1/session",
        json={"login": "dave", "password": password},
        headers={"Origin": ORIGIN},
    )
    return r.status_code


def _attempt_row(world: World) -> tuple[int, object]:
    with superuser(world.db) as c:
        row = c.execute(
            "SELECT failures, locked_until FROM aegis.login_attempts WHERE login = 'dave'"
        ).fetchone()
    assert row is not None
    return int(row[0]), row[1]


def test_locked_login_does_no_hashing_and_does_not_extend_the_lock(
    world: World, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(world.settings.login_lock_threshold):
        assert _attempt(app_client, "not-the-password") == 401
    failures, until = _attempt_row(world)
    assert until is not None

    calls: list[object] = []
    original = PasswordService.verify

    def counting(self: PasswordService, password_hash: str | None, password: str) -> bool:
        calls.append(password_hash)
        return original(self, password_hash, password)

    monkeypatch.setattr(PasswordService, "verify", counting)
    for password in ("not-the-password", PASSWORDS["dave"], "again-wrong"):
        assert _attempt(app_client, password) == 401
    assert calls == []
    assert _attempt_row(world) == (failures, until)


def test_failures_outside_the_window_stop_counting(world: World, app_client: TestClient) -> None:
    for _ in range(world.settings.login_lock_threshold - 1):
        assert _attempt(app_client, "not-the-password") == 401
    with superuser(world.db) as c:
        c.execute(
            "UPDATE aegis.login_attempts SET updated_at = now() - make_interval(secs => %s) "
            "WHERE login = 'dave'",
            (world.settings.login_failure_window_seconds + 1,),
        )
    assert _attempt(app_client, "not-the-password") == 401
    assert _attempt_row(world) == (1, None)
    login(app_client, "dave")


# --- database-level isolation (runtime role) ------------------------------------------


@pytest.fixture
def runtime_engine(world: World):  # type: ignore[no-untyped-def]
    engine = create_db_engine(
        world.settings.model_copy(update={"db_pool_size": 1, "db_max_overflow": 0})
    )
    yield engine
    engine.dispose()


def _ctx(conn, account: uuid.UUID | None = None, tenant: uuid.UUID | None = None) -> None:  # type: ignore[no-untyped-def]
    if account:
        conn.execute(text("SELECT set_config('aegis.account_id', :v, true)"), {"v": str(account)})
    if tenant:
        conn.execute(text("SELECT set_config('aegis.tenant_id', :v, true)"), {"v": str(tenant)})


def test_rls_without_context_returns_nothing(world: World, runtime_engine) -> None:  # type: ignore[no-untyped-def]
    with runtime_engine.connect() as conn, conn.begin():
        for table in ("memberships", "tenants", "audit_events"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0


def test_rls_tenant_context_hides_other_tenant(world: World, runtime_engine) -> None:  # type: ignore[no-untyped-def]
    with runtime_engine.connect() as conn, conn.begin():
        _ctx(conn, tenant=world.tenant_a)
        tenants = {r[0] for r in conn.execute(text("SELECT tenant_id FROM memberships"))}
        assert tenants == {world.tenant_a}
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 1
        assert (
            conn.execute(
                text("SELECT count(*) FROM audit_events WHERE tenant_id = :b"),
                {"b": world.tenant_b},
            ).scalar_one()
            == 0
        )


def test_rls_blocks_cross_tenant_writes(world: World, runtime_engine) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy.exc import ProgrammingError

    with runtime_engine.connect() as conn, conn.begin():
        _ctx(conn, tenant=world.tenant_a)
        with pytest.raises(ProgrammingError, match="row-level security"):
            conn.execute(
                text("INSERT INTO memberships VALUES (:t, :a, 'tenant_admin')"),
                {"t": world.tenant_b, "a": world.ids["alice"]},
            )
    with runtime_engine.connect() as conn, conn.begin():
        _ctx(conn, tenant=world.tenant_a)
        changed = conn.execute(
            text("UPDATE memberships SET role = 'viewer' WHERE tenant_id = :b"),
            {"b": world.tenant_b},
        ).rowcount
        deleted = conn.execute(
            text("DELETE FROM memberships WHERE tenant_id = :b"), {"b": world.tenant_b}
        ).rowcount
        assert changed == deleted == 0


def test_context_does_not_survive_on_pooled_connection(world: World, runtime_engine) -> None:  # type: ignore[no-untyped-def]
    with runtime_engine.connect() as conn, conn.begin():
        pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
        _ctx(conn, account=world.ids["alice"], tenant=world.tenant_a)
        assert conn.execute(text("SELECT count(*) FROM memberships")).scalar_one() > 0
    with runtime_engine.connect() as conn, conn.begin():
        assert conn.execute(text("SELECT pg_backend_pid()")).scalar_one() == pid  # same connection
        assert conn.execute(text("SELECT count(*) FROM memberships")).scalar_one() == 0
        assert conn.execute(
            text("SELECT ctx_tenant() IS NULL AND ctx_account() IS NULL")
        ).scalar_one()


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM sessions",
        "SELECT * FROM login_attempts",
        "SELECT * FROM instance_state",
        "SELECT password_hash FROM accounts",
        "INSERT INTO tenants (id, name) VALUES (gen_random_uuid(), 'x')",
        "UPDATE accounts SET is_instance_admin = true",
        "UPDATE audit_events SET outcome = 'success'",
        "DELETE FROM audit_events",
        "SELECT _require_instance_admin(gen_random_uuid())",
    ],
)
def test_runtime_role_cannot_reach_credentials_or_rewrite_audit(
    world: World,
    runtime_engine,
    statement: str,  # type: ignore[no-untyped-def]
) -> None:
    from sqlalchemy.exc import ProgrammingError

    with (
        runtime_engine.connect() as conn,
        conn.begin(),
        pytest.raises(ProgrammingError, match="permission denied"),
    ):
        conn.execute(text(statement))


def test_audit_trail_is_complete_and_free_of_secrets(
    world: World, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _add_member(world, monkeypatch, world.tenant_a, "dave", "viewer") == cli.EXIT_OK
    csrf = login(app_client, "alice")
    app_client.patch(
        f"{members_url(world.tenant_a)}/{world.ids['dave']}",
        json={"role": "tenant_admin"},
        headers=unsafe(csrf),
    )
    app_client.delete(f"{members_url(world.tenant_a)}/{world.ids['dave']}", headers=unsafe(csrf))
    app_client.delete("/api/v1/session", headers=unsafe(csrf))
    with superuser(world.db) as c:
        actions = [r[0] for r in c.execute("SELECT action FROM aegis.audit_events ORDER BY id")]
        dump = json.dumps(
            [list(map(str, r)) for r in c.execute("SELECT * FROM aegis.audit_events")]
        )
    for expected in (
        "instance.bootstrapped",
        "account.created",
        "tenant.created",
        "session.login",
        "membership.created",
        "membership.role_changed",
        "membership.removed",
        "session.logout",
    ):
        assert expected in actions
    for secret in PASSWORDS.values():
        assert secret not in dump
    assert csrf not in dump
