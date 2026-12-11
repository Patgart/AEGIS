"""WP-006 evidence: refusal audit records and the recover-admin break-glass command.

Reuses the WP-003 world (instance admin ``root``; tenant A admin alice, viewer carol;
tenant B admins bob and carol). Backup and isolated restore are exercised end to end by
scripts/restore-rehearsal.sh against the Compose stack.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import cli
from tests.integration import test_identity
from tests.integration.conftest import Database, alembic
from tests.integration.test_identity import (
    World,
    audit_rows,
    login,
    members_url,
    new_client,
    run_cli,
    settings_for,
    superuser,
    unsafe,
)

world = test_identity.world
app_client = test_identity.app_client

NEW_PASSWORD = "recovered-password-0001"


def _migrator(world: World):  # type: ignore[no-untyped-def]
    return settings_for(world.db).model_copy(
        update={
            "db_user": world.db.migrator,
            "db_password_file": world.db.migrator_password_file,
        }
    )


def _recover(world: World, monkeypatch: pytest.MonkeyPatch, login_name: str, settings=None) -> int:  # type: ignore[no-untyped-def]
    return run_cli(
        settings or _migrator(world),
        monkeypatch,
        NEW_PASSWORD + "\n",
        "recover-admin",
        "--login",
        login_name,
    )


# --- refusals leave audit evidence ----------------------------------------------------


def test_last_admin_refusals_are_audited_as_failed(world: World, app_client: TestClient) -> None:
    csrf = login(app_client, "alice")
    alice = world.ids["alice"]
    patch = app_client.patch(
        f"{members_url(world.tenant_a)}/{alice}", json={"role": "viewer"}, headers=unsafe(csrf)
    )
    delete = app_client.delete(f"{members_url(world.tenant_a)}/{alice}", headers=unsafe(csrf))
    assert patch.status_code == delete.status_code == 409
    for action in ("membership.role_changed", "membership.removed"):
        outcome, actor_type, actor_id, tenant_id, details, request_id = audit_rows(world, action)[
            -1
        ]
        assert (outcome, actor_type, actor_id, tenant_id) == (
            "failed",
            "account",
            alice,
            world.tenant_a,
        )
        assert details == {"reason": "last_admin"} and request_id
    # The refusal changed nothing.
    assert app_client.get(members_url(world.tenant_a)).json()["items"][0]["role"] == "tenant_admin"


# --- recover-admin --------------------------------------------------------------------


def test_recover_admin_refuses_runtime_credentials(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _recover(world, monkeypatch, "root", world.settings) == cli.EXIT_ERROR
    assert audit_rows(world, "instance.admin_recovered") == []


def test_recover_admin_restores_a_disabled_locked_out_admin(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    with new_client(world) as old:
        login(old, "root")
        # Simulate the lost-administrator state: disabled, locked out, active session.
        with superuser(world.db) as c:
            c.execute("UPDATE aegis.accounts SET disabled_at = now() WHERE login = 'root'")
            c.execute(
                "INSERT INTO aegis.login_attempts (login, source, failures, locked_until) "
                "VALUES ('root', 'testclient', 99, now() + interval '1 hour')"
            )
        assert _recover(world, monkeypatch, "Root") == cli.EXIT_OK
        assert old.get("/api/v1/session").status_code == 401  # earlier sessions revoked
    with new_client(world) as fresh:
        login(fresh, "root", NEW_PASSWORD)
        assert fresh.get("/api/v1/session").json()["account"]["is_instance_admin"] is True
    rows = audit_rows(world, "instance.admin_recovered")
    assert len(rows) == 1
    outcome, actor_type, actor_id, tenant_id, details, _ = rows[0]
    assert (outcome, actor_type, actor_id, tenant_id) == ("success", "operator_cli", None, None)
    assert details == {"login": "root", "reason": "existing_account"}
    # The recovered admin can operate the CLI again.
    assert (
        run_cli(
            world.settings,
            monkeypatch,
            NEW_PASSWORD + "\n",
            "enable-account",
            "--as",
            "root",
            "--login",
            "dave",
        )
        == cli.EXIT_OK
    )


def test_recover_admin_can_create_a_new_admin(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _recover(world, monkeypatch, "rescue") == cli.EXIT_OK
    with new_client(world) as client:
        login(client, "rescue", NEW_PASSWORD)
        assert client.get("/api/v1/session").json()["memberships"] == []
    assert audit_rows(world, "instance.admin_recovered")[0][4] == {
        "login": "rescue",
        "reason": "new_account",
    }
    with superuser(world.db) as c:
        dump = json.dumps(
            [list(map(str, r)) for r in c.execute("SELECT * FROM aegis.audit_events")]
        )
    assert NEW_PASSWORD not in dump and "$argon2" not in dump


def test_recover_admin_requires_a_bootstrapped_instance(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert alembic(database, "upgrade", "head").returncode == 0
    s = settings_for(database).model_copy(
        update={"db_user": database.migrator, "db_password_file": database.migrator_password_file}
    )
    code = run_cli(s, monkeypatch, NEW_PASSWORD + "\n", "recover-admin", "--login", "x")
    assert code == cli.EXIT_ERROR
    with superuser(database) as c:
        assert c.execute("SELECT count(*) FROM aegis.accounts").fetchone() == (0,)
