# SPDX-License-Identifier: AGPL-3.0-only
"""Capability (403) before visibility (404), all-of anchors, unions, next-request effect."""

import uuid
from typing import Any

import pytest

from authz import store
from authz_tests.conftest import bind_admin, grant, new_group, new_user


def _object(c: Any, anchors: list[uuid.UUID]) -> uuid.UUID:
    oid = uuid.uuid4()
    c.execute("INSERT INTO authz.test_object (id, anchors) VALUES (%s, %s::uuid[])", (oid, anchors))
    return oid


def _admin(c: Any) -> uuid.UUID:
    a = new_user(c, f"admin-{uuid.uuid4().hex[:6]}")
    bind_admin(c, a)
    return a


def test_default_deny_without_binding(conn: Any, app: Any, mig: Any) -> None:
    user = new_user(conn, "nobody")
    d1 = uuid.uuid4()
    obj = _object(conn, [d1])
    assert (
        store.check_detail(app, kind="user", principal=user, perm="domains.view", anchors=[d1])
        == "permission-denied"
    )
    assert obj


def test_organisation_grant_sees_everything_including_unanchored(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    viewer = new_user(conn, "viewer")
    grant(app, viewer, "executive_viewer", editor=admin)
    d1 = uuid.uuid4()
    assert (
        store.check_detail(app, kind="user", principal=viewer, perm="reports.view", anchors=[d1])
        == "ok"
    )
    assert (
        store.check_detail(app, kind="user", principal=viewer, perm="reports.view", anchors=[])
        == "ok"
    )


def test_group_scope_all_of_anchors(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    g_a = new_group(conn, "A", [d1])
    user = new_user(conn, "analyst")
    grant(app, user, "security_analyst", groups=[g_a], editor=admin)
    assert (
        store.check_detail(app, kind="user", principal=user, perm="findings.view", anchors=[d1])
        == "ok"
    )
    # Anchored to a covered and an uncovered domain: invisible (all-of).
    assert (
        store.check_detail(app, kind="user", principal=user, perm="findings.view", anchors=[d1, d2])
        == "not-found"
    )
    # Object without anchors needs organisation scope.
    assert (
        store.check_detail(app, kind="user", principal=user, perm="findings.view", anchors=[])
        == "not-found"
    )


def test_capability_before_visibility(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    d1 = uuid.uuid4()
    user = new_user(conn, "stranger")
    grant(app, user, "executive_viewer", editor=admin)  # no findings.view at all
    assert (
        store.check_detail(app, kind="user", principal=user, perm="findings.view", anchors=[d1])
        == "permission-denied"
    )


def test_union_of_groups_and_membership_change_applies_next_request(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    g1 = new_group(conn, "g1", [d1])
    g2 = new_group(conn, "g2", [d2])
    user = new_user(conn, "u")
    grant(app, user, "security_analyst", groups=[g1], editor=admin)
    grant(app, user, "security_analyst", groups=[g2], editor=admin)
    assert (
        store.check_detail(app, kind="user", principal=user, perm="findings.view", anchors=[d1, d2])
        == "ok"
    )
    conn.execute("DELETE FROM authz.domain_group_member WHERE group_id = %s", (g2,))
    assert (
        store.check_detail(app, kind="user", principal=user, perm="findings.view", anchors=[d2])
        == "not-found"
    )


def test_global_permission_refused_with_group_scope_and_audited(
    conn: Any, app: Any, mig: Any
) -> None:
    admin = _admin(conn)
    g1 = new_group(conn, "g1", [uuid.uuid4()])
    user = new_user(conn, "u")
    with pytest.raises(store.RefusedError) as exc:
        grant(app, user, "security_administrator", groups=[g1], editor=admin)
    assert exc.value.reason == "global-needs-organisation"
    row = conn.execute(
        "SELECT count(*) FROM authz.audit_draft WHERE action ="
        " 'binding-added' AND outcome = 'refused' AND detail = %s",
        ("global-needs-organisation",),
    ).fetchone()
    assert row[0] == 1


def test_editor_cannot_delegate_beyond_its_own_authority(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    d1 = uuid.uuid4()
    g1 = new_group(conn, "g1", [d1])
    manager = new_user(conn, "manager")
    grant(app, manager, "domain_manager", groups=[g1], editor=admin)
    other = new_user(conn, "other")
    with pytest.raises(store.RefusedError) as exc:
        grant(app, other, "security_analyst", groups=[g1], editor=manager)
    assert exc.value.reason == "no-authority"  # domain manager lacks reports.export here
    # A group the manager does not hold is refused as well (no authority over it).
    g2 = new_group(conn, "g2", [uuid.uuid4()])
    with pytest.raises(store.RefusedError) as exc2:
        grant(app, other, "security_analyst", groups=[g2], editor=manager)
    assert exc2.value.reason == "no-authority"


def test_inactive_or_restricted_user_has_no_capability(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    user = new_user(conn, "gone", active=False)
    grant(app, user, "executive_viewer", editor=admin)
    assert (
        store.check_detail(app, kind="user", principal=user, perm="reports.view", anchors=[])
        == "permission-denied"
    )
    conn.execute(
        "UPDATE authz.test_account SET is_active = true, needs_reenrolment = true WHERE id = %s",
        (user,),
    )
    assert (
        store.check_detail(app, kind="user", principal=user, perm="reports.view", anchors=[])
        == "permission-denied"
    )


def test_count_is_taken_over_visible_objects_only(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    g1 = new_group(conn, "g1", [d1])
    user = new_user(conn, "u")
    grant(app, user, "security_analyst", groups=[g1], editor=admin)
    _object(conn, [d1])
    _object(conn, [d1, d2])  # not visible
    _object(conn, [d1, d1])  # visible, anchor repeated
    _object(conn, [])  # not visible
    row = conn.execute(
        "SELECT count(*) FROM authz.test_object o"
        " WHERE authz.object_visible('user', %s, 'aggregates.view', o.anchors)",
        (user,),
    ).fetchone()
    assert row[0] == 2


def test_last_administrator_cannot_be_removed(conn: Any, app: Any, mig: Any) -> None:
    admin = _admin(conn)
    binding = conn.execute(
        "SELECT id FROM authz.binding WHERE principal_id = %s", (admin,)
    ).fetchone()[0]
    with pytest.raises(store.RefusedError) as exc:
        store.revoke_binding(app, editor=admin, binding_id=binding)
    assert exc.value.reason == "last-administrator"
    assert (
        conn.execute("SELECT revoked_at FROM authz.binding WHERE id = %s", (binding,)).fetchone()[0]
        is None
    )
    second = new_user(conn, "second")
    bind_admin(conn, second)
    store.revoke_binding(app, editor=admin, binding_id=binding)
    assert (
        conn.execute("SELECT revoked_at FROM authz.binding WHERE id = %s", (binding,)).fetchone()[0]
        is not None
    )
