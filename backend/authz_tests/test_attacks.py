# SPDX-License-Identifier: AGPL-3.0-only
"""Attacks for PO-018 (DEC-089): F-118 editor checks, F-119 token issuance (R14), F-120 unknown
anchors and principal state, F-121 least privilege and explicit scope; plus the F-122 parts for
custom roles (R12), membership (R11) and role limits. Each attack changes nothing."""

import uuid
from collections.abc import Callable
from typing import Any

import psycopg
import pytest

from authz import registry, store
from authz_tests.conftest import bind_admin, grant, in_future, new_group, new_user


def _audit_details(conn: Any, action: Any, outcome: Any = "success") -> list[Any]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT detail FROM authz.audit_draft WHERE action = %s AND outcome = %s ORDER BY id",
            (action, outcome),
        ).fetchall()
    ]


def _live_bindings(conn: Any, principal: Any) -> int:
    return int(
        conn.execute(
            "SELECT count(*) FROM authz.binding WHERE principal_id = %s AND revoked_at IS NULL",
            (principal,),
        ).fetchone()[0]
    )


def _admin(conn: Any) -> uuid.UUID:
    admin = new_user(conn, "admin")
    bind_admin(conn, admin)
    return admin


def _refusal(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
    with pytest.raises(store.RefusedError) as exc:
        fn(*args, **kwargs)
    return exc.value.reason


# --- F-118: every change checks an active editor with authority, under the lock --------------


def test_user_without_binding_cannot_remove_another_users_binding(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    analyst = new_user(conn, "analyst")
    binding = grant(app, analyst, "security_analyst", editor=admin)
    stranger = new_user(conn, "stranger")
    reason = _refusal(store.revoke_binding, app, editor=stranger, binding_id=binding)
    assert reason == "no-authority"
    assert (
        conn.execute("SELECT revoked_at FROM authz.binding WHERE id = %s", (binding,)).fetchone()[0]
        is None
    )
    assert _audit_details(conn, "binding-removed", "refused") == ["no-authority"]


def test_security_analyst_cannot_remove_an_organisation_administrator(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    second = new_user(conn, "second")
    admin_binding = grant(app, second, "platform_administrator", editor=admin)
    analyst = new_user(conn, "analyst")
    grant(app, analyst, "security_analyst", editor=admin)
    assert (
        _refusal(store.revoke_binding, app, editor=analyst, binding_id=admin_binding)
        == "no-authority"
    )


def test_user_cannot_revoke_a_service_account_token_without_authority(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(60))
    token = store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(10))
    stranger = new_user(conn, "stranger")
    assert _refusal(store.revoke_token, app, editor=stranger, token=token) == "permission-denied"
    assert store.authenticate_token(app, token) == sa


def test_disabled_administrator_cannot_grant_platform_administrator(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = new_user(conn, "admin", active=False)
    bind_admin(conn, admin)
    target = new_user(conn, "target")
    reason = _refusal(
        store.grant_binding,
        app,
        editor=admin,
        kind="user",
        principal=target,
        role_id=store.builtin_role_id(store.ADMIN_ROLE),
        groups=None,
    )
    assert reason == "editor-inactive"
    assert _live_bindings(conn, target) == 0


def test_disabled_administrator_cannot_create_a_service_account(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = new_user(conn, "admin", active=False)
    bind_admin(conn, admin)
    reason = _refusal(
        store.create_service_account, app, editor=admin, name="svc", expires_at=in_future(60)
    )
    assert reason == "editor-inactive"
    assert conn.execute("SELECT count(*) FROM authz.service_account").fetchone()[0] == 0


def test_grant_to_a_nonexistent_principal_is_refused(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    ghost = uuid.uuid4()
    reason = _refusal(
        store.grant_binding,
        app,
        editor=admin,
        kind="user",
        principal=ghost,
        role_id=store.builtin_role_id("security_analyst"),
        groups=None,
    )
    assert reason == "unknown-principal"
    assert _live_bindings(conn, ghost) == 0


# --- F-119: token issuance under R14 / VAL-33 -------------------------------------------------


def _sa_for_analyst(conn: Any, app: Any, admin: Any) -> uuid.UUID:
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(360))
    store.grant_binding(
        app,
        editor=admin,
        kind="service_account",
        principal=sa,
        role_id=store.builtin_role_id("security_analyst"),
        groups=None,
    )
    return sa


def _manager(conn: Any, app: Any, admin: Any, extra_permissions: Any) -> uuid.UUID:
    """An editor whose own organisation bindings hold the given permissions."""
    key = "sa-manager-" + uuid.uuid4().hex[:8]
    role = store.create_custom_role(
        app, editor=admin, name=key, permissions=sorted(extra_permissions)
    )
    user = new_user(conn, key)
    store.grant_binding(app, editor=admin, kind="user", principal=user, role_id=role, groups=None)
    return user


def test_token_needs_the_manage_permission_at_organisation_scope(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    sa = _sa_for_analyst(conn, app, admin)
    nobody = new_user(conn, "nobody")
    assert (
        _refusal(
            store.issue_token, app, editor=nobody, service_account=sa, expires_at=in_future(10)
        )
        == "permission-denied"
    )


def test_editor_must_hold_every_permission_of_the_account_bindings(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    sa = _sa_for_analyst(conn, app, admin)
    manager = _manager(conn, app, admin, {"service_accounts.manage"})
    assert (
        _refusal(
            store.issue_token, app, editor=manager, service_account=sa, expires_at=in_future(10)
        )
        == "editor-lacks-authority"
    )
    assert _audit_details(conn, "token-issued", "refused") == ["editor-lacks-authority"]


def test_editor_holding_the_account_permissions_can_issue(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    sa = _sa_for_analyst(conn, app, admin)
    perms = set(registry.BUILTIN_ROLES["security_analyst"]) | {"service_accounts.manage"}
    manager = _manager(conn, app, admin, perms)
    token = store.issue_token(app, editor=manager, service_account=sa, expires_at=in_future(30))
    assert store.authenticate_token(app, token) == sa


@pytest.mark.parametrize("days", [399, 0, -1])
def test_lifetime_outside_one_to_365_days_is_refused(
    conn: Any, app: Any, mig: Any, days: Any
) -> None:
    admin = _admin(conn)
    sa = _sa_for_analyst(conn, app, admin)
    assert (
        _refusal(
            store.issue_token, app, editor=admin, service_account=sa, expires_at=in_future(days)
        )
        == "lifetime-out-of-range"
    )
    assert conn.execute("SELECT count(*) FROM authz.service_account_token").fetchone()[0] == 0


# --- F-120: unknown anchors and principal state in the visibility predicate -------------------


def _visible(conn: Any, principal: Any, perm: Any, anchors: Any) -> bool:
    return bool(
        conn.execute(
            "SELECT authz.object_visible('user', %s, %s, %s::uuid[])",
            (principal, perm, anchors),
        ).fetchone()[0]
    )


def test_null_anchor_is_never_visible_even_with_a_covered_domain(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    d1 = uuid.uuid4()
    group = new_group(conn, "g", [d1])
    analyst = new_user(conn, "analyst")
    grant(app, analyst, "security_analyst", groups=[group], editor=admin)
    assert _visible(app, analyst, "findings.view", [d1]) is True
    assert _visible(app, analyst, "findings.view", [d1, None]) is False
    assert _visible(app, analyst, "findings.view", [None]) is False


def test_null_anchor_is_not_rescued_by_the_organisation_grant(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    viewer = new_user(conn, "viewer")
    grant(app, viewer, "executive_viewer", editor=admin)
    assert _visible(app, viewer, "reports.view", []) is True
    assert _visible(app, viewer, "reports.view", [None]) is False


def test_disabled_user_sees_nothing_in_a_list_or_a_detail(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    viewer = new_user(conn, "viewer")
    grant(app, viewer, "executive_viewer", editor=admin)
    domain = uuid.uuid4()
    for _ in range(3):
        conn.execute(
            "INSERT INTO authz.test_object (id, anchors) VALUES (%s, %s::uuid[])",
            (uuid.uuid4(), [domain]),
        )
    listed = (
        "SELECT count(*) FROM authz.test_object o"
        " WHERE authz.object_visible('user', %s, 'reports.view', o.anchors)"
    )
    assert app.execute(listed, (viewer,)).fetchone()[0] == 3
    conn.execute("UPDATE authz.test_account SET is_active = false WHERE id = %s", (viewer,))
    assert app.execute(listed, (viewer,)).fetchone()[0] == 0
    assert _visible(app, viewer, "reports.view", []) is False
    assert (
        store.check_detail(
            app, kind="user", principal=viewer, perm="reports.view", anchors=[domain]
        )
        == "permission-denied"
    )


def test_non_ascii_or_empty_bearer_is_not_authenticated_and_does_not_raise(app: Any) -> None:
    assert store.authenticate_token(app, "aegis_sa_ünïcode-€") is None
    assert store.authenticate_token(app, "") is None
    assert store.authenticate_token(app, "x" * 5000) is None


# --- F-121: least privilege, explicit scope, each operation as its own role ----------------


def test_empty_group_set_is_refused_and_binds_nothing(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    target = new_user(conn, "target")
    reason = _refusal(
        store.grant_binding,
        app,
        editor=admin,
        kind="user",
        principal=target,
        role_id=store.builtin_role_id("security_analyst"),
        groups=[],
    )
    assert reason == "empty-group-set"
    assert _live_bindings(conn, target) == 0


def test_application_role_cannot_delete_bindings_or_disposition_rows(app: Any) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("DELETE FROM authz.binding")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("DELETE FROM authz.r15_disposition")


def test_migration_role_cannot_delete_bindings(mig: Any) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        mig.execute("DELETE FROM authz.binding")


def test_policy_functions_are_executable_by_the_application_role(conn: Any, app: Any) -> None:
    user = new_user(conn, "user")
    assert (
        app.execute("SELECT authz.has_capability('user', %s, 'reports.view')", (user,)).fetchone()[
            0
        ]
        is False
    )


# --- F-122 parts: custom roles (R12), membership (R11) -----------------------------------------


def test_custom_role_edit_is_revalidated_against_every_binding(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    role = store.create_custom_role(app, editor=admin, name="ops", permissions=["reports.view"])
    scoped_user = new_user(conn, "scoped")
    group = new_group(conn, "g", [uuid.uuid4()])
    store.grant_binding(
        app, editor=admin, kind="user", principal=scoped_user, role_id=role, groups=[group]
    )
    global_perm = sorted(registry.GLOBAL)[0]
    reason = _refusal(
        store.edit_custom_role,
        app,
        editor=admin,
        role_id=role,
        permissions=["reports.view", global_perm],
    )
    assert reason == "global-needs-organisation"
    kept = conn.execute(
        "SELECT permission_key FROM authz.role_permission WHERE role_id = %s", (role,)
    ).fetchall()
    assert [r[0] for r in kept] == ["reports.view"]
    assert _audit_details(conn, "role-changed", "refused") == ["global-needs-organisation"]


def test_builtin_roles_cannot_be_edited(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    reason = _refusal(
        store.edit_custom_role,
        app,
        editor=admin,
        role_id=store.builtin_role_id("security_analyst"),
        permissions=["reports.view"],
    )
    assert reason == "builtin-immutable"


def test_custom_role_creation_needs_roles_manage_and_the_permissions(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    outsider = new_user(conn, "outsider")
    assert (
        _refusal(
            store.create_custom_role, app, editor=outsider, name="x", permissions=["reports.view"]
        )
        == "permission-denied"
    )
    manager = _manager(conn, app, admin, {"roles.manage"})
    assert (
        _refusal(
            store.create_custom_role, app, editor=manager, name="y", permissions=["reports.view"]
        )
        == "no-authority"
    )


def test_membership_change_needs_authority_over_that_group(conn: Any, app: Any, mig: Any) -> None:
    """A manager of g cannot add an ungrouped domain (PO-023: organisation scope needed);
    organisation scope can; an outsider cannot remove."""
    admin = _admin(conn)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    group = new_group(conn, "g", [d1])
    manager = new_user(conn, "manager")
    grant(app, manager, "domain_manager", groups=[group], editor=admin)
    assert (
        _refusal(store.set_group_member, app, editor=manager, group=group, domain=d2, present=True)
        == "no-authority-over-holder"
    )
    store.set_group_member(app, editor=admin, group=group, domain=d2, present=True)
    assert _visible(app, manager, "domains.manage", []) is False
    outsider = new_user(conn, "outsider")
    assert (
        _refusal(
            store.set_group_member, app, editor=outsider, group=group, domain=d2, present=False
        )
        == "no-authority"
    )


def test_list_form_agrees_with_the_per_object_predicate(conn: Any, app: Any, mig: Any) -> None:
    """The set form used by list queries must give the same answer as object_visible."""
    admin = _admin(conn)
    domains = [uuid.uuid4() for _ in range(4)]
    g1 = new_group(conn, "g1", domains[:2])
    g2 = new_group(conn, "g2", domains[2:])
    user = new_user(conn, "user")
    grant(app, user, "security_analyst", groups=[g1, g2], editor=admin)
    shapes: list[list[uuid.UUID | None]] = [
        [],
        [domains[0]],
        [domains[0], domains[1]],
        [domains[0], domains[3]],
        [None],
        [domains[0], None],
        [],
    ]
    for shape in shapes:
        conn.execute(
            "INSERT INTO authz.test_object (id, anchors) VALUES (%s, %s::uuid[])",
            (uuid.uuid4(), shape),
        )
    per_object = app.execute(
        "SELECT o.id FROM authz.test_object o WHERE authz.object_visible("
        "'user', %s, 'findings.view', o.anchors)",
        (user,),
    ).fetchall()
    listed = app.execute(store.LIST_VISIBLE_SQL, ("user", user, "findings.view")).fetchall()
    assert sorted(r[0] for r in per_object) == sorted(r[0] for r in listed)
    assert len(listed) == 3  # [d0], [d0, d1], [d0, d3]; the NULL shapes and empty one are out


def test_migration_role_cannot_write_tokens_or_bindings_directly(mig: Any) -> None:
    """Host maintenance writes only the repair path and disposition rows (mutation control)."""
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        mig.execute(
            "INSERT INTO authz.service_account_token (id, service_account_id,"
            " token_digest, prefix, expires_at) VALUES (gen_random_uuid(),"
            " gen_random_uuid(), '\\x00'::bytea, 'x', now())"
        )


# --- PO-020: F-127 membership escalation, F-128 database rules, F-129 role and account edges --


def test_manager_of_one_group_cannot_pull_a_domain_held_by_another(
    conn: Any, app: Any, mig: Any
) -> None:
    """F-127: adding a domain held by g2 to g1 needs authority over g2 too (design 3.3)."""
    admin = _admin(conn)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    g1 = new_group(conn, "g1", [d1])
    g2 = new_group(conn, "g2", [d2])
    manager = new_user(conn, "manager")
    grant(app, manager, "domain_manager", groups=[g1], editor=admin)
    assert (
        _refusal(store.set_group_member, app, editor=manager, group=g1, domain=d2, present=True)
        == "no-authority-over-holder"
    )
    assert (
        conn.execute(
            "SELECT count(*) FROM authz.domain_group_member WHERE group_id = %s AND domain_id = %s",
            (g1, d2),
        ).fetchone()[0]
        == 0
    )
    # With authority over g2 as well, the same addition is allowed.
    grant(app, manager, "domain_manager", groups=[g2], editor=admin)
    store.set_group_member(app, editor=manager, group=g1, domain=d2, present=True)
    assert (
        conn.execute(
            "SELECT count(*) FROM authz.domain_group_member WHERE group_id = %s AND domain_id = %s",
            (g1, d2),
        ).fetchone()[0]
        == 1
    )


def test_builtin_role_permissions_cannot_change_by_direct_sql(
    conn: Any, app: Any, mig: Any
) -> None:
    """F-128: refused by the database, whatever the application does."""
    admin_role = store.builtin_role_id("security_analyst")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute(
            "INSERT INTO authz.role_permission (role_id, permission_key)"
            " VALUES (%s, 'roles.manage')",
            (admin_role,),
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("DELETE FROM authz.role_permission WHERE role_id = %s", (admin_role,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        mig.execute("DELETE FROM authz.role_permission WHERE role_id = %s", (admin_role,))


def test_custom_role_permissions_still_change_by_direct_sql(conn: Any, app: Any, mig: Any) -> None:
    """The trigger is narrow: custom roles remain writable by the application role."""
    admin = _admin(conn)
    role = store.create_custom_role(
        app, editor=admin, name="writable", permissions=["reports.view"]
    )
    app.execute(
        "INSERT INTO authz.role_permission (role_id, permission_key) VALUES (%s, 'findings.view')",
        (role,),
    )
    app.execute(
        "DELETE FROM authz.role_permission WHERE role_id = %s AND permission_key = %s",
        (role, "findings.view"),
    )


def test_a_revoked_binding_cannot_be_reactivated_by_sql(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    analyst = new_user(conn, "analyst")
    binding = grant(app, analyst, "security_analyst", editor=admin)
    store.revoke_binding(app, editor=admin, binding_id=binding)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("UPDATE authz.binding SET revoked_at = NULL WHERE id = %s", (binding,))
    assert (
        store.check_detail(app, kind="user", principal=analyst, perm="findings.view", anchors=[])
        == "permission-denied"
    )


def test_narrowing_needs_roles_manage_only(conn: Any, app: Any, mig: Any) -> None:
    """F-129 / R12: removing permissions is always allowed to a roles.manage holder."""
    admin = _admin(conn)
    role = store.create_custom_role(
        app, editor=admin, name="wide", permissions=["reports.view", "findings.view"]
    )
    manager = _manager(conn, app, admin, {"roles.manage"})
    store.edit_custom_role(app, editor=manager, role_id=role, permissions=["reports.view"])
    kept = conn.execute(
        "SELECT permission_key FROM authz.role_permission WHERE role_id = %s", (role,)
    ).fetchall()
    assert [r[0] for r in kept] == ["reports.view"]


def test_adding_needs_authority_for_the_new_permission(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    role = store.create_custom_role(app, editor=admin, name="grow", permissions=["reports.view"])
    manager = _manager(conn, app, admin, {"roles.manage"})
    assert (
        _refusal(
            store.edit_custom_role,
            app,
            editor=manager,
            role_id=role,
            permissions=["reports.view", "findings.view"],
        )
        == "no-authority"
    )


def test_duplicate_role_name_is_refused_and_audited(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    store.create_custom_role(app, editor=admin, name="same", permissions=["reports.view"])
    assert (
        _refusal(
            store.create_custom_role, app, editor=admin, name="same", permissions=["reports.view"]
        )
        == "duplicate-role-name"
    )
    assert _audit_details(conn, "role-created", "refused") == ["duplicate-role-name"]


def test_surrogate_bearer_is_not_authenticated_and_does_not_raise(app: Any) -> None:
    assert store.authenticate_token(app, "aegis_sa_\ud800x") is None
    assert store.authenticate_token(app, "aegis_sa_\udfff") is None


def test_service_account_deactivation_stops_its_tokens_at_the_next_request(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(300))
    token = store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(10))
    assert store.authenticate_token(app, token) == sa
    store.deactivate_service_account(app, editor=admin, service_account=sa)
    assert store.authenticate_token(app, token) is None
    assert _refusal(store.deactivate_service_account, app, editor=admin, service_account=sa) == (
        "unknown-service-account"
    )


def test_deactivation_needs_the_manage_permission(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(300))
    nobody = new_user(conn, "nobody")
    assert (
        _refusal(store.deactivate_service_account, app, editor=nobody, service_account=sa)
        == "permission-denied"
    )


def test_narrowing_to_no_permission_is_accepted_and_grants_nothing(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-17: RM narrows a role to no permission; the bound holder then has nothing."""
    admin = _admin(conn)
    role = store.create_custom_role(app, editor=admin, name="empties", permissions=["reports.view"])
    viewer = new_user(conn, "viewer")
    store.grant_binding(app, editor=admin, kind="user", principal=viewer, role_id=role, groups=None)
    store.edit_custom_role(app, editor=admin, role_id=role, permissions=[])
    assert (
        store.check_detail(app, kind="user", principal=viewer, perm="reports.view", anchors=[])
        == "permission-denied"
    )


def test_expired_or_deactivated_account_gets_no_token(conn: Any, app: Any, mig: Any) -> None:
    """VAL-36 and VAL-37: no token is issued for an expired or a deactivated account."""
    admin = _admin(conn)
    expired = store.create_service_account(app, editor=admin, name="old", expires_at=in_future(300))
    conn.execute(
        "UPDATE authz.service_account SET expires_at = now() - interval '1 day' WHERE id = %s",
        (expired,),
    )
    assert (
        _refusal(
            store.issue_token, app, editor=admin, service_account=expired, expires_at=in_future(10)
        )
        == "unknown-service-account"
    )
    off = store.create_service_account(app, editor=admin, name="off", expires_at=in_future(300))
    store.deactivate_service_account(app, editor=admin, service_account=off)
    assert (
        _refusal(
            store.issue_token, app, editor=admin, service_account=off, expires_at=in_future(10)
        )
        == "unknown-service-account"
    )


def test_a_service_account_cannot_issue_a_token(conn: Any, app: Any, mig: Any) -> None:
    """VAL-39: the editor must be an active user, not a service account."""
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(300))
    other = store.create_service_account(app, editor=admin, name="other", expires_at=in_future(300))
    assert (
        _refusal(store.issue_token, app, editor=sa, service_account=other, expires_at=in_future(10))
        == "editor-inactive"
    )


# --- PO-023: exact fixtures for VAL-10, VAL-12 to VAL-16 and VAL-23; F-133 ---------------------


def test_val10_domain_manager_cannot_push_a_domain_into_a_foreign_group(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-10: DM-A (authority over G-A) adds D-A1 (held by G-A) to G-B: refused."""
    admin = _admin(conn)
    d_a1 = uuid.uuid4()
    g_a = new_group(conn, "G-A", [d_a1])
    g_b = new_group(conn, "G-B", [uuid.uuid4()])
    dm_a = new_user(conn, "DM-A")
    grant(app, dm_a, "domain_manager", groups=[g_a], editor=admin)
    assert (
        _refusal(store.set_group_member, app, editor=dm_a, group=g_b, domain=d_a1, present=True)
        == "no-authority"
    )


def test_val23_domain_manager_cannot_add_a_domain_to_an_empty_group(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-23: DM-A adds D-A1 to the empty G-C: refused (no authority over G-C)."""
    admin = _admin(conn)
    d_a1 = uuid.uuid4()
    g_a = new_group(conn, "G-A", [d_a1])
    g_c = new_group(conn, "G-C", [])
    dm_a = new_user(conn, "DM-A")
    grant(app, dm_a, "domain_manager", groups=[g_a], editor=admin)
    assert (
        _refusal(store.set_group_member, app, editor=dm_a, group=g_c, domain=d_a1, present=True)
        == "no-authority"
    )


def test_val12_integration_admin_cannot_bind_a_role_it_does_not_hold_to_a_service_account(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-12 (F-059 b): INT lacks findings.view, so it cannot bind a finding reader on the
    empty G-C to a service account."""
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="SA-A", expires_at=in_future(300))
    g_c = new_group(conn, "G-C", [])
    intg = new_user(conn, "INT")
    grant(app, intg, "integration_administrator", editor=admin)
    reader = store.create_custom_role(
        app, editor=admin, name="finding_reader", permissions=["findings.view"]
    )
    assert (
        _refusal(
            store.grant_binding,
            app,
            editor=intg,
            kind="service_account",
            principal=sa,
            role_id=reader,
            groups=[g_c],
        )
        == "no-authority"
    )


def _sa_reader(conn: Any, app: Any, admin: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    role = store.create_custom_role(
        app, editor=admin, name="sa_reader", permissions=["findings.view"]
    )
    sa = store.create_service_account(app, editor=admin, name="SA-A", expires_at=in_future(300))
    store.grant_binding(
        app, editor=admin, kind="service_account", principal=sa, role_id=role, groups=None
    )
    return role, sa


def test_val13_admin_cannot_widen_a_service_role_with_a_scoped_non_service_permission(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-13 (F-059 a): sa_reader is bound to SA-A; adding domains.manage is refused."""
    admin = _admin(conn)
    role, _sa = _sa_reader(conn, app, admin)
    assert (
        _refusal(
            store.edit_custom_role,
            app,
            editor=admin,
            role_id=role,
            permissions=["findings.view", "domains.manage"],
        )
        == "service-account-permission"
    )


def test_val14_admin_cannot_widen_a_service_role_with_a_global_permission(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-14: sa_reader += users.manage (global) is refused for the service holder."""
    admin = _admin(conn)
    role, _sa = _sa_reader(conn, app, admin)
    assert (
        _refusal(
            store.edit_custom_role,
            app,
            editor=admin,
            role_id=role,
            permissions=["findings.view", "users.manage"],
        )
        == "service-account-permission"
    )


def test_val15_group_scoped_role_cannot_gain_a_global_permission(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-15: finding_reader held on groups cannot gain audit.view (global)."""
    admin = _admin(conn)
    role = store.create_custom_role(
        app, editor=admin, name="finding_reader", permissions=["findings.view"]
    )
    group = new_group(conn, "G-A", [uuid.uuid4()])
    holder = new_user(conn, "holder")
    store.grant_binding(
        app, editor=admin, kind="user", principal=holder, role_id=role, groups=[group]
    )
    assert (
        _refusal(
            store.edit_custom_role,
            app,
            editor=admin,
            role_id=role,
            permissions=["findings.view", "audit.view"],
        )
        == "global-needs-organisation"
    )


def test_val16_a_group_scoped_editor_cannot_widen_a_role_held_elsewhere(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-16 (matrix fixture): RM holds roles.manage at organisation scope and triage on G-A
    only. It cannot add findings.triage to finding_reader, held on G-B by CUST-B: refused with
    no-authority, because RM has no organisation-wide triage."""
    admin = _admin(conn)
    reader = store.create_custom_role(
        app, editor=admin, name="finding_reader", permissions=["findings.view"]
    )
    g_a = new_group(conn, "G-A", [uuid.uuid4()])
    g_b = new_group(conn, "G-B", [uuid.uuid4()])
    rm = new_user(conn, "RM")
    rm_roles = store.create_custom_role(
        app, editor=admin, name="roles-admin", permissions=["roles.manage"]
    )
    store.grant_binding(app, editor=admin, kind="user", principal=rm, role_id=rm_roles, groups=None)
    triage = store.create_custom_role(
        app, editor=admin, name="triage", permissions=["findings.triage"]
    )
    store.grant_binding(app, editor=admin, kind="user", principal=rm, role_id=triage, groups=[g_a])
    cust_b = new_user(conn, "CUST-B")
    store.grant_binding(
        app, editor=admin, kind="user", principal=cust_b, role_id=triage, groups=[g_b]
    )
    assert (
        _refusal(
            store.edit_custom_role,
            app,
            editor=rm,
            role_id=reader,
            permissions=["findings.view", "findings.triage"],
        )
        == "no-authority"
    )


def test_duplicate_group_in_a_binding_is_refused_not_a_database_error(
    conn: Any, app: Any, mig: Any
) -> None:
    """F-133: the same group twice is a refusal, and nothing is bound."""
    admin = _admin(conn)
    target = new_user(conn, "target")
    group = new_group(conn, "G", [uuid.uuid4()])
    assert (
        _refusal(
            store.grant_binding,
            app,
            editor=admin,
            kind="user",
            principal=target,
            role_id=store.builtin_role_id("security_analyst"),
            groups=[group, group],
        )
        == "duplicate-group"
    )
    assert _live_bindings(conn, target) == 0


def test_unknown_group_in_a_binding_is_refused_not_a_database_error(
    conn: Any, app: Any, mig: Any
) -> None:
    """VAL-27 / F-133: refused as a store refusal, with nothing bound."""
    admin = _admin(conn)
    target = new_user(conn, "target")
    assert (
        _refusal(
            store.grant_binding,
            app,
            editor=admin,
            kind="user",
            principal=target,
            role_id=store.builtin_role_id("security_analyst"),
            groups=[uuid.uuid4()],
        )
        == "unknown-group"
    )
    assert _live_bindings(conn, target) == 0


def test_a_deactivated_service_account_cannot_be_reactivated_by_sql(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(300))
    store.deactivate_service_account(app, editor=admin, service_account=sa)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("UPDATE authz.service_account SET is_active = true WHERE id = %s", (sa,))


def test_application_role_cannot_insert_a_builtin_role_key(app: Any) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute(
            "INSERT INTO authz.role (id, name, builtin_key) VALUES"
            " (gen_random_uuid(), 'forged', 'platform_administrator')"
        )


# --- PO-028: F-139, revocation and listing by token ID --------------------------------------


def test_lost_token_value_is_revoked_by_id_from_the_list(conn: Any, app: Any, mig: Any) -> None:
    """F-139: the administrator no longer has the value; the list shows the ID, and revocation
    by ID ends the token at the next request. The value is never listed."""
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(300))
    token = store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(30))
    listed = store.list_tokens(app, editor=admin, service_account=sa)
    assert len(listed) == 1 and listed[0]["state"] == "active"
    assert listed[0]["prefix"] == token[:12]
    assert token not in repr(listed)
    store.revoke_token_by_id(app, editor=admin, token_id=listed[0]["id"])
    assert store.authenticate_token(app, token) is None
    assert store.list_tokens(app, editor=admin, service_account=sa)[0]["state"] == "revoked"


def test_listing_and_revoking_by_id_need_the_manage_permission(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(300))
    store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(30))
    nobody = new_user(conn, "nobody")
    assert (
        _refusal(store.list_tokens, app, editor=nobody, service_account=sa) == "permission-denied"
    )
    assert _refusal(store.revoke_token_by_id, app, editor=nobody, token_id=uuid.uuid4()) == (
        "permission-denied"
    )


def test_unknown_token_id_is_refused(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    assert _refusal(store.revoke_token_by_id, app, editor=admin, token_id=uuid.uuid4()) == (
        "unknown-token"
    )


def test_a_service_account_cannot_list_or_revoke_tokens(conn: Any, app: Any, mig: Any) -> None:
    """No administrative change with a service-account token: the editor must be an active user."""
    admin = _admin(conn)
    sa = store.create_service_account(app, editor=admin, name="svc", expires_at=in_future(300))
    other = store.create_service_account(app, editor=admin, name="other", expires_at=in_future(300))
    store.issue_token(app, editor=admin, service_account=other, expires_at=in_future(30))
    assert _refusal(store.list_tokens, app, editor=sa, service_account=other) == "editor-inactive"
    token_id = conn.execute("SELECT id FROM authz.service_account_token LIMIT 1").fetchone()[0]
    assert (
        _refusal(store.revoke_token_by_id, app, editor=sa, token_id=token_id) == "editor-inactive"
    )


def test_role_edit_with_a_stale_version_is_refused(conn: Any, app: Any, mig: Any) -> None:
    """The API's If-Match precondition: a role changed since it was read is refused."""
    admin = _admin(conn)
    role = store.create_custom_role(
        app, editor=admin, name="versioned", permissions=["reports.view"]
    )
    store.edit_custom_role(
        app, editor=admin, role_id=role, permissions=["reports.view"], expected_version=1
    )
    assert (
        _refusal(
            store.edit_custom_role,
            app,
            editor=admin,
            role_id=role,
            permissions=["reports.view"],
            expected_version=1,
        )
        == "version-changed"
    )


def test_one_active_organisation_binding_per_account_and_role(
    conn: Any, app: Any, mig: Any
) -> None:
    """PO-028 upgrade: the first administrator is bound exactly once, whatever is repeated."""
    admin = _admin(conn)
    target = new_user(conn, "first-admin")
    store.grant_binding(
        app,
        editor=admin,
        kind="user",
        principal=target,
        role_id=store.builtin_role_id(store.ADMIN_ROLE),
        groups=None,
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO authz.binding (id, principal_kind, principal_id, role_id,"
            " scope_kind) VALUES (gen_random_uuid(), 'user', %s, %s, 'organisation')",
            (target, store.builtin_role_id(store.ADMIN_ROLE)),
        )


def test_granting_the_same_organisation_role_twice_is_refused_and_audited(
    conn: Any, app: Any
) -> None:
    """F-145: a second active organisation grant of one role is refused with a code and an audit
    record, not a raw UniqueViolation."""
    admin = _admin(conn)
    target = new_user(conn, "twice")
    role = store.builtin_role_id(store.ADMIN_ROLE)
    store.grant_binding(app, editor=admin, kind="user", principal=target, role_id=role, groups=None)
    with pytest.raises(store.RefusedError) as refused:
        store.grant_binding(
            app, editor=admin, kind="user", principal=target, role_id=role, groups=None
        )
    assert refused.value.reason == "already-bound"
    refused_rows = conn.execute(
        "SELECT count(*) FROM authz.audit_draft"
        " WHERE action = 'binding-added' AND outcome = 'refused'"
        " AND detail = 'already-bound'"
    ).fetchone()[0]
    assert refused_rows == 1


def test_listing_tokens_for_an_unknown_account_is_refused(conn: Any, app: Any) -> None:
    """F-145: the list answers 404-equivalent for an unknown account, not an empty list."""
    admin = _admin(conn)
    with pytest.raises(store.RefusedError) as refused:
        store.list_tokens(app, editor=admin, service_account=uuid.uuid4())
    assert refused.value.reason == "unknown-service-account"
