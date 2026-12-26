"""HTTP semantics of the WP-005 admin fragment on the accepted store (PO-031)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from authz import store
from authz_http.service import Caller, Request, handle
from authz_tests.conftest import bind_admin, new_user


def _admin(conn: Any) -> uuid.UUID:
    admin = new_user(conn, "http-admin")
    bind_admin(conn, admin)
    return admin


def _caller(user: uuid.UUID, *, csrf: bool = True, age: float | None = 60) -> Caller:
    return Caller(user_id=user, csrf_ok=csrf, second_factor_age=age)


def _future(days: int = 30) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def test_no_caller_is_401(app: Any) -> None:
    resp = handle(
        app, "createCustomRole", Request(Caller(), {"name": "x", "permissions": ["reports.view"]})
    )
    assert resp.status == 401


def test_unknown_bearer_is_401(app: Any) -> None:
    resp = handle(app, "createCustomRole", Request(Caller(bearer="aegis_sa_nope"), {}))
    assert resp.status == 401


def test_a_service_account_token_is_refused_for_every_admin_change(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    sa = store.create_service_account(
        app, editor=admin, name="svc", expires_at=datetime.now(UTC) + timedelta(days=300)
    )
    token = store.issue_token(
        app, editor=admin, service_account=sa, expires_at=datetime.now(UTC) + timedelta(days=30)
    )
    before = conn.execute("SELECT count(*) FROM authz.role").fetchone()[0]
    for op in ("createCustomRole", "issueToken", "revokeTokenByValue"):
        resp = handle(
            app,
            op,
            Request(
                Caller(bearer=token),
                {"name": "x", "permissions": ["reports.view"], "token": token},
                {"serviceAccountId": str(sa)},
            ),
        )
        assert (resp.status, resp.body and resp.body["code"]) == (
            403,
            "service-account-not-permitted",
        ), op
    assert conn.execute("SELECT count(*) FROM authz.role").fetchone()[0] == before


def test_a_session_without_csrf_is_403_and_changes_nothing(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    resp = handle(
        app,
        "createCustomRole",
        Request(_caller(admin, csrf=False), {"name": "x", "permissions": ["reports.view"]}),
    )
    assert (resp.status, resp.body and resp.body["code"]) == (403, "csrf-failed")
    assert conn.execute("SELECT count(*) FROM authz.role WHERE name = 'x'").fetchone()[0] == 0


def test_a_stale_second_factor_is_403(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    for age in (None, 901):
        resp = handle(
            app,
            "createCustomRole",
            Request(_caller(admin, age=age), {"name": "x", "permissions": ["reports.view"]}),
        )
        assert (resp.status, resp.body and resp.body["code"]) == (403, "second-factor-stale")


def test_create_role_status_codes(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    ok = handle(
        app,
        "createCustomRole",
        Request(_caller(admin), {"name": "reporters", "permissions": ["reports.view"]}),
    )
    assert ok.status == 201 and "id" in (ok.body or {})
    empty = handle(
        app, "createCustomRole", Request(_caller(admin), {"name": "none", "permissions": []})
    )
    assert empty.status == 422


def test_role_edit_needs_if_match_and_refuses_a_stale_version(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    role = handle(
        app,
        "createCustomRole",
        Request(_caller(admin), {"name": "edit-me", "permissions": ["reports.view"]}),
    ).body
    assert role is not None
    path = {"roleId": role["id"]}
    body = {"permissions": ["reports.view"]}
    assert handle(app, "editCustomRole", Request(_caller(admin), body, path)).status == 428
    assert (
        handle(app, "editCustomRole", Request(_caller(admin), body, path, if_match="99")).status
        == 409
    )
    assert (
        handle(app, "editCustomRole", Request(_caller(admin), body, path, if_match="1")).status
        == 204
    )
    # Narrowing to an empty set is accepted on update (VAL-17); the version is now 2.
    empty = handle(
        app, "editCustomRole", Request(_caller(admin), {"permissions": []}, path, if_match='"2"')
    )
    assert empty.status == 204


def test_unknown_and_out_of_scope_bindings_get_the_same_404(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    editor = new_user(conn, "http-editor")
    victim = new_user(conn, "http-victim")
    # The editor may manage roles and nothing else: no authority over the victim's binding.
    editor_role = store.create_custom_role(
        app, editor=admin, name="roles-only", permissions=["roles.manage"]
    )
    store.grant_binding(
        app, editor=admin, kind="user", principal=editor, role_id=editor_role, groups=None
    )
    jobs = store.create_custom_role(app, editor=admin, name="jobs-only", permissions=["jobs.view"])
    victim_binding = store.grant_binding(
        app, editor=admin, kind="user", principal=victim, role_id=jobs, groups=None
    )
    out_of_scope = handle(
        app, "revokeBinding", Request(_caller(editor), {}, {"bindingId": str(victim_binding)})
    )
    unknown = handle(
        app, "revokeBinding", Request(_caller(editor), {}, {"bindingId": str(uuid.uuid4())})
    )
    assert out_of_scope.status == unknown.status == 404
    assert out_of_scope.body == unknown.body


def test_a_second_organisation_grant_is_422_already_bound_and_audited(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    target = new_user(conn, "http-twice")
    role = str(store.builtin_role_id(store.ADMIN_ROLE))
    body = {"principalKind": "user", "principalId": str(target), "roleId": role, "groupIds": None}
    assert handle(app, "grantBinding", Request(_caller(admin), body)).status == 201
    again = handle(app, "grantBinding", Request(_caller(admin), body))
    assert (again.status, again.body and again.body["code"]) == (422, "already-bound")
    audited = conn.execute(
        "SELECT count(*) FROM authz.audit_draft"
        " WHERE action = 'authz.binding.refused' AND detail = 'already-bound'"
    ).fetchone()[0]
    assert audited == 1


def test_issue_list_and_revoke_by_id_over_http(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    sa = handle(
        app,
        "createServiceAccount",
        Request(_caller(admin), {"name": "svc-http", "expiresAt": _future(300)}),
    )
    assert sa.status == 201 and sa.body is not None
    path = {"serviceAccountId": sa.body["id"]}
    issued = handle(app, "issueToken", Request(_caller(admin), {"expiresAt": _future(30)}, path))
    assert issued.status == 201 and issued.headers == {"Cache-Control": "no-store"}
    assert issued.body is not None and issued.body["token"].startswith("aegis_sa_")
    listed = handle(app, "listTokens", Request(_caller(admin), {}, path))
    assert listed.status == 200 and listed.headers == {"Cache-Control": "no-store"}
    items = (listed.body or {})["items"]
    assert len(items) == 1 and "token" not in items[0] and "digest" not in str(items[0])
    revoked = handle(
        app, "revokeTokenById", Request(_caller(admin), {}, {"tokenId": items[0]["id"]})
    )
    assert revoked.status == 204
    after = handle(app, "listTokens", Request(_caller(admin), {}, path)).body
    assert after is not None and after["items"][0]["state"] == "revoked"


def test_unknown_account_and_unknown_token_get_the_same_404(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    list_unknown = handle(
        app, "listTokens", Request(_caller(admin), {}, {"serviceAccountId": str(uuid.uuid4())})
    )
    revoke_unknown = handle(
        app, "revokeTokenById", Request(_caller(admin), {}, {"tokenId": str(uuid.uuid4())})
    )
    assert list_unknown.status == revoke_unknown.status == 404
    assert list_unknown.body == revoke_unknown.body


def test_operations_the_store_does_not_support_yet_are_501(app: Any) -> None:
    resp = handle(app, "listRoles", Request(Caller()))
    assert (resp.status, resp.body and resp.body["code"]) == (501, "not-implemented-in-store")
