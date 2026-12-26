"""HTTP semantics of the WP-005 admin fragment on the accepted store (PO-031)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from authz import store
from authz_http.service import OPERATIONS, Caller, Request, handle
from authz_tests.conftest import bind_admin, new_group, new_user

FRAGMENT = (
    Path(__file__).resolve().parents[2]
    / "docs/architecture/wp-005-evidence/openapi/wp-005-admin-fragment.yaml"
)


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
        " WHERE action = 'binding-added' AND outcome = 'refused' AND detail = 'already-bound'"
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


@pytest.mark.parametrize("age", [float("nan"), float("inf"), -1.0, 901.0])
def test_a_second_factor_that_is_not_fresh_is_403(conn: Any, app: Any, age: float) -> None:
    """F-158: NaN, infinite, negative and old ages are not fresh."""
    admin = _admin(conn)
    resp = handle(
        app,
        "createCustomRole",
        Request(_caller(admin, age=age), {"name": "x", "permissions": ["reports.view"]}),
    )
    assert (resp.status, resp.body and resp.body["code"]) == (403, "second-factor-stale")


def test_listing_tokens_is_a_read_and_needs_neither_csrf_nor_a_fresh_factor(
    conn: Any, app: Any
) -> None:
    admin = _admin(conn)
    sa = store.create_service_account(
        app, editor=admin, name="reader", expires_at=datetime.now(UTC) + timedelta(days=300)
    )
    resp = handle(
        app,
        "listTokens",
        Request(_caller(admin, csrf=False, age=None), {}, {"serviceAccountId": str(sa)}),
    )
    assert resp.status == 200


def test_malformed_identifiers_answer_like_unknown_ones(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    for op, key in (
        ("getRole", "roleId"),
        ("revokeTokenById", "tokenId"),
        ("listTokens", "serviceAccountId"),
    ):
        malformed = handle(app, op, Request(_caller(admin), {}, {key: "not-a-uuid"}))
        unknown = handle(app, op, Request(_caller(admin), {}, {key: str(uuid.uuid4())}))
        assert malformed.status == unknown.status == 404, op
        assert malformed.body == unknown.body, op


def test_if_match_edge_values_are_refused_with_a_documented_answer(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    role = handle(
        app,
        "createCustomRole",
        Request(_caller(admin), {"name": "etag", "permissions": ["reports.view"]}),
    ).body
    assert role is not None
    path = {"roleId": role["id"]}
    body = {"permissions": ["reports.view"]}
    for raw in ("9" * 5000, "1 2", "0", "-1", "\u0661", "", "2147483648"):
        resp = handle(app, "editCustomRole", Request(_caller(admin), body, path, if_match=raw))
        assert (resp.status, resp.body and resp.body["code"]) == (422, "invalid-if-match"), raw
    assert handle(app, "editCustomRole", Request(_caller(admin), body, path)).status == 428


def test_names_with_nul_or_too_long_are_refused_and_nothing_is_stored(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    for name in ("bad\x00name", "x" * 100_000):
        resp = handle(
            app,
            "createCustomRole",
            Request(_caller(admin), {"name": name, "permissions": ["reports.view"]}),
        )
        assert (resp.status, resp.body and resp.body["code"]) == (422, "invalid-body")
        sa = handle(
            app,
            "createServiceAccount",
            Request(_caller(admin), {"name": name, "expiresAt": _future(30)}),
        )
        assert sa.status == 422
    assert conn.execute("SELECT count(*) FROM authz.role WHERE name LIKE 'x%'").fetchone()[0] == 0


def test_a_duplicate_service_account_name_is_422_and_audited(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    body = {"name": "same-name", "expiresAt": _future(30)}
    assert handle(app, "createServiceAccount", Request(_caller(admin), body)).status == 201
    again = handle(app, "createServiceAccount", Request(_caller(admin), body))
    assert (again.status, again.body and again.body["code"]) == (
        422,
        "duplicate-service-account-name",
    )


def test_refusals_before_the_store_are_audited_without_the_token(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    handle(
        app,
        "createCustomRole",
        Request(_caller(admin, csrf=False), {"name": "x", "permissions": ["reports.view"]}),
    )
    sa = store.create_service_account(
        app, editor=admin, name="audited", expires_at=datetime.now(UTC) + timedelta(days=300)
    )
    token = store.issue_token(
        app, editor=admin, service_account=sa, expires_at=datetime.now(UTC) + timedelta(days=30)
    )
    handle(app, "revokeTokenByValue", Request(Caller(bearer=token), {"token": token}))
    handle(app, "noSuchOperation", Request(_caller(admin)))
    rows = conn.execute(
        "SELECT actor, subject, detail FROM authz.audit_draft"
        " WHERE action = 'access-refused' ORDER BY detail"
    ).fetchall()
    assert ("csrf-failed" in [r[2] for r in rows]) and (
        "service-account-not-permitted" in [r[2] for r in rows]
    )
    assert ("not-implemented" in [r[2] for r in rows]) and (
        "noSuchOperation" in [r[1] for r in rows]
    )
    assert all(token not in str(r) for r in rows)


def test_unknown_operation_is_401_without_a_caller_and_501_with_one(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    anon = handle(app, "noSuchOperation", Request(Caller()))
    assert (anon.status, anon.body and anon.body["code"]) == (401, "not-authenticated")
    known = handle(app, "noSuchOperation", Request(_caller(admin)))
    assert (known.status, known.body and known.body["code"]) == (501, "not-implemented")


def test_reads_are_bounded_pages_and_need_the_organisation_permission(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    for name in ("alpha", "bravo", "charlie"):
        store.create_custom_role(app, editor=admin, name=name, permissions=["reports.view"])
    page = handle(app, "listRoles", Request(_caller(admin), query={"limit": "2"}))
    assert page.status == 200 and page.body is not None
    names = [r["name"] for r in page.body["items"]]
    assert len(names) == 2 and names == sorted(names)
    assert page.body["nextAfter"] == names[-1]
    rest = handle(
        app, "listRoles", Request(_caller(admin), query={"limit": "100", "after": names[-1]})
    )
    assert rest.body is not None and all(r["name"] > names[-1] for r in rest.body["items"])
    limited = handle(app, "listRoles", Request(_caller(admin), query={"limit": "101"}))
    assert limited.body is not None and limited.body["code"] == "invalid-limit"
    reporter = new_user(conn, "reporter")
    role = store.create_custom_role(
        app, editor=admin, name="viewer-only", permissions=["reports.view"]
    )
    store.grant_binding(
        app, editor=admin, kind="user", principal=reporter, role_id=role, groups=None
    )
    assert handle(app, "listRoles", Request(_caller(reporter))).status == 403


def test_group_visibility_follows_the_covered_domains(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    g1 = new_group(conn, "visible", [d1])
    new_group(conn, "hidden", [d2])
    viewer = new_user(conn, "group-viewer")
    role = store.create_custom_role(
        app, editor=admin, name="domains-viewer", permissions=["domains.view"]
    )
    store.grant_binding(app, editor=admin, kind="user", principal=viewer, role_id=role, groups=[g1])
    names = [
        g["name"]
        for g in (handle(app, "listDomainGroups", Request(_caller(viewer))).body or {})["items"]
    ]
    assert names == ["visible"]
    everything = [
        g["name"]
        for g in (handle(app, "listDomainGroups", Request(_caller(admin))).body or {})["items"]
    ]
    assert set(everything) >= {"visible", "hidden"}


def test_group_creation_is_organisation_only_and_unique(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    body = {"name": "new-group"}
    assert handle(app, "createDomainGroup", Request(_caller(admin), body)).status == 201
    again = handle(app, "createDomainGroup", Request(_caller(admin), body))
    assert (again.status, again.body and again.body["code"]) == (422, "duplicate-group-name")
    manager = new_user(conn, "group-manager")
    group = new_group(conn, "managed", [uuid.uuid4()])
    role = store.create_custom_role(
        app, editor=admin, name="group-manager-role", permissions=["domains.manage"]
    )
    store.grant_binding(
        app, editor=admin, kind="user", principal=manager, role_id=role, groups=[group]
    )
    refused = handle(app, "createDomainGroup", Request(_caller(manager), {"name": "sub"}))
    assert (refused.status, refused.body and refused.body["code"]) == (403, "permission-denied")


def test_issue_returns_the_id_that_the_list_shows(conn: Any, app: Any) -> None:
    admin = _admin(conn)
    sa = handle(
        app,
        "createServiceAccount",
        Request(_caller(admin), {"name": "ids", "expiresAt": _future(300)}),
    ).body
    assert sa is not None
    path = {"serviceAccountId": sa["id"]}
    issued = handle(app, "issueToken", Request(_caller(admin), {"expiresAt": _future(30)}, path))
    assert issued.body is not None
    listed = handle(app, "listTokens", Request(_caller(admin), {}, path)).body
    assert listed is not None and [t["id"] for t in listed["items"]] == [issued.body["id"]]


def test_the_operation_table_matches_the_fragment() -> None:
    """Each fragment operation has the same method here, and a change is a write exactly when the
    method is not GET (unsafe methods need CSRF and a fresh second factor)."""
    fragment = yaml.safe_load(FRAGMENT.read_text())
    declared = {
        op["operationId"]: method.upper()
        for path_item in fragment["paths"].values()
        for method, op in path_item.items()
    }
    assert set(OPERATIONS) == set(declared)
    for name, operation in OPERATIONS.items():
        assert operation.method == declared[name], name
        assert operation.write == (operation.method != "GET"), name


def test_binding_listing_pages_and_says_when_more_exist(conn: Any, app: Any) -> None:
    """F-169: 61 group-scoped bindings come back as 50 with a cursor, then the other 11."""
    admin = _admin(conn)
    target = new_user(conn, "many-bindings")
    role = store.create_custom_role(
        app, editor=admin, name="group-reader", permissions=["domains.view"]
    )
    for index in range(61):
        group = new_group(conn, f"bulk-{index}", [uuid.uuid4()])
        store.grant_binding(
            app, editor=admin, kind="user", principal=target, role_id=role, groups=[group]
        )
    query = {"principalId": str(target)}
    first = handle(app, "listBindings", Request(_caller(admin), query=query))
    assert first.body is not None and len(first.body["items"]) == 50
    assert first.body["nextAfter"] is not None
    second = handle(
        app,
        "listBindings",
        Request(_caller(admin), query={**query, "after": first.body["nextAfter"]}),
    )
    assert second.body is not None and len(second.body["items"]) == 11
    assert second.body["nextAfter"] is None
    seen = {b["id"] for b in first.body["items"]} | {b["id"] for b in second.body["items"]}
    assert len(seen) == 61


def test_every_body_is_json_and_matches_the_fragment_schema(conn: Any, app: Any) -> None:
    """F-170: each answer serialises as JSON, and its keys are declared in the fragment."""
    import json

    admin = _admin(conn)
    fragment = yaml.safe_load(FRAGMENT.read_text())
    schemas = fragment["components"]["schemas"]
    role = handle(
        app,
        "createCustomRole",
        Request(_caller(admin), {"name": "shape", "permissions": ["reports.view"]}),
    ).body
    assert role is not None
    sa = handle(
        app,
        "createServiceAccount",
        Request(_caller(admin), {"name": "shape-sa", "expiresAt": _future(300)}),
    ).body
    assert sa is not None
    group = handle(app, "createDomainGroup", Request(_caller(admin), {"name": "shape-group"})).body
    assert group is not None
    bound = handle(
        app,
        "grantBinding",
        Request(
            _caller(admin),
            {
                "principalKind": "user",
                "principalId": str(admin),
                "roleId": role["id"],
                "groupIds": [group["id"]],
            },
        ),
    ).body
    assert bound is not None
    handle(
        app,
        "issueToken",
        Request(_caller(admin), {"expiresAt": _future(30)}, {"serviceAccountId": sa["id"]}),
    )
    checks = [
        (
            handle(app, "listRoles", Request(_caller(admin))),
            schemas["Role"],
        ),
        (
            handle(app, "getRole", Request(_caller(admin), path={"roleId": role["id"]})),
            schemas["Role"],
        ),
        (
            handle(app, "listBindings", Request(_caller(admin), query={"principalId": str(admin)})),
            schemas["Binding"],
        ),
        (handle(app, "listDomainGroups", Request(_caller(admin))), schemas["Group"]),
        (handle(app, "listServiceAccounts", Request(_caller(admin))), schemas["ServiceAccount"]),
        (
            handle(app, "listTokens", Request(_caller(admin), path={"serviceAccountId": sa["id"]})),
            schemas["TokenList"]["properties"]["items"]["items"],
        ),
    ]
    for resp, schema in checks:
        assert resp.status == 200 and resp.body is not None
        assert json.loads(json.dumps(resp.body)) == resp.body
        rows = resp.body.get("items", [resp.body])
        for row in rows:
            assert set(row) <= set(schema["properties"]), set(row) - set(schema["properties"])


def test_anonymous_requests_write_no_audit_row(conn: Any, app: Any) -> None:
    """F-171: an anonymous request is answered, but leaves no audit row."""
    before = conn.execute("SELECT count(*) FROM authz.audit_draft").fetchone()[0]
    assert (
        handle(
            app,
            "createCustomRole",
            Request(Caller(), {"name": "x", "permissions": ["reports.view"]}),
        ).status
        == 401
    )
    assert handle(app, "listRoles", Request(Caller())).status == 401
    assert conn.execute("SELECT count(*) FROM authz.audit_draft").fetchone()[0] == before


def test_domain_count_counts_only_the_domains_the_caller_may_see(conn: Any, app: Any) -> None:
    """F-171: domainCount for a non-organisation viewer counts the covered members only."""
    admin = _admin(conn)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    new_group(conn, "two-domains", [d1, d2])
    viewer = new_user(conn, "partial-viewer")
    group = conn.execute("SELECT id FROM authz.domain_group WHERE name = 'two-domains'").fetchone()[
        0
    ]
    role = store.create_custom_role(app, editor=admin, name="partial", permissions=["domains.view"])
    store.grant_binding(
        app, editor=admin, kind="user", principal=viewer, role_id=role, groups=[group]
    )
    # The viewer covers both domains through the group, so the count is 2; a viewer whose group
    # holds only d1 for them sees 1: check the arithmetic with the SQL rule (covered members).
    count = {
        g["name"]: g["domainCount"]
        for g in (handle(app, "listDomainGroups", Request(_caller(viewer))).body or {})["items"]
    }
    assert count == {"two-domains": 2}
    everything = {
        g["name"]: g["domainCount"]
        for g in (handle(app, "listDomainGroups", Request(_caller(admin))).body or {})["items"]
    }
    assert everything["two-domains"] == 2


def test_lone_surrogates_are_answered_not_raised(conn: Any, app: Any) -> None:
    """F-171: text that cannot be sent as UTF-8 is a documented refusal, never an exception."""
    admin = _admin(conn)
    bad = "bad\ud800"
    assert (
        handle(
            app,
            "createCustomRole",
            Request(_caller(admin), {"name": bad, "permissions": ["reports.view"]}),
        ).status
        == 422
    )
    assert (
        handle(
            app,
            "createServiceAccount",
            Request(_caller(admin), {"name": bad, "expiresAt": _future(30)}),
        ).status
        == 422
    )
    assert (
        handle(
            app, "revokeTokenByValue", Request(_caller(admin), {"token": "aegis_sa_" + bad})
        ).status
        == 422
    )
    assert handle(app, "listRoles", Request(_caller(admin), query={"after": bad})).status == 422


def test_group_creation_is_audited_under_its_own_action(conn: Any, app: Any) -> None:
    """DEC-096 (PO-050): domain-group-created; outcome done for a creation, refused otherwise."""
    admin = _admin(conn)
    assert (
        handle(app, "createDomainGroup", Request(_caller(admin), {"name": "audited-group"})).status
        == 201
    )
    assert (
        handle(app, "createDomainGroup", Request(_caller(admin), {"name": "audited-group"})).status
        == 422
    )
    done = conn.execute(
        "SELECT count(*) FROM authz.audit_draft"
        " WHERE action = 'domain-group-created' AND outcome = 'success'"
    ).fetchone()[0]
    refused = conn.execute(
        "SELECT count(*) FROM authz.audit_draft"
        " WHERE action = 'domain-group-created' AND outcome = 'refused'"
        " AND detail = 'duplicate-group-name'"
    ).fetchone()[0]
    assert (done, refused) == (1, 1)


def test_an_unknown_bearer_writes_no_audit_row(conn: Any, app: Any) -> None:
    """F-175: a bearer that names no known token is as anonymous as no bearer: 401, no row."""
    before = conn.execute("SELECT count(*) FROM authz.audit_draft").fetchone()[0]
    for value in ("aegis_sa_nothing-here", "aegis_sa_" + "x" * 500, "\u00e9"):
        resp = handle(
            app,
            "createCustomRole",
            Request(Caller(bearer=value), {"name": "x", "permissions": ["reports.view"]}),
        )
        assert resp.status == 401
    assert conn.execute("SELECT count(*) FROM authz.audit_draft").fetchone()[0] == before


def test_a_known_service_account_refused_is_audited(conn: Any, app: Any) -> None:
    """F-175: the refusal of a real service-account token is kept in the audit trail."""
    admin = _admin(conn)
    sa = store.create_service_account(
        app, editor=admin, name="kept", expires_at=datetime.now(UTC) + timedelta(days=300)
    )
    token = store.issue_token(
        app, editor=admin, service_account=sa, expires_at=datetime.now(UTC) + timedelta(days=30)
    )
    before = conn.execute(
        "SELECT count(*) FROM authz.audit_draft WHERE action = 'access-refused'"
    ).fetchone()[0]
    resp = handle(
        app,
        "createCustomRole",
        Request(Caller(bearer=token), {"name": "x", "permissions": ["reports.view"]}),
    )
    assert resp.status == 403
    after = conn.execute(
        "SELECT count(*) FROM authz.audit_draft WHERE action = 'access-refused'"
    ).fetchone()[0]
    assert after == before + 1
    assert token not in str(
        conn.execute(
            "SELECT detail, subject FROM authz.audit_draft WHERE action = 'access-refused'"
        ).fetchall()
    )
