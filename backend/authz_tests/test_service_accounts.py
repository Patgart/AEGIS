# SPDX-License-Identifier: AGPL-3.0-only
"""Service accounts: subset, digest-only tokens, revocation at the next request."""

import hashlib
import uuid
from datetime import timedelta
from typing import Any

import pytest

from authz import store
from authz_tests.conftest import bind_admin, in_future, new_user


def _sa_setup(c: Any) -> tuple[uuid.UUID, uuid.UUID]:
    admin = new_user(c, f"adm-{uuid.uuid4().hex[:6]}")
    bind_admin(c, admin)
    sa = store.create_service_account(
        c, editor=admin, name=f"sa-{uuid.uuid4().hex[:6]}", expires_at=in_future(90)
    )
    return admin, sa


def test_service_account_gets_scoped_subset_only(conn: Any, app: Any, mig: Any) -> None:
    admin, sa = _sa_setup(conn)
    role = store.builtin_role_id("security_analyst")
    store.grant_binding(
        app, editor=admin, kind="service_account", principal=sa, role_id=role, groups=None
    )
    with pytest.raises(store.RefusedError) as exc:
        store.grant_binding(
            app,
            editor=admin,
            kind="service_account",
            principal=sa,
            role_id=store.builtin_role_id("security_administrator"),
            groups=None,
        )
    assert exc.value.reason == "service-account-permission"


def test_token_is_stored_as_digest_only_and_authenticates(conn: Any, app: Any, mig: Any) -> None:
    admin, sa = _sa_setup(conn)
    store.grant_binding(
        app,
        editor=admin,
        kind="service_account",
        principal=sa,
        role_id=store.builtin_role_id("security_analyst"),
        groups=None,
    )
    token = store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(10))
    assert token.startswith(store.TOKEN_PREFIX)
    stored = conn.execute(
        "SELECT token_digest, prefix FROM authz.service_account_token"
        " WHERE service_account_id = %s",
        (sa,),
    ).fetchone()
    assert bytes(stored[0]) == hashlib.sha256(token.encode()).digest()
    assert token.encode() not in bytes(stored[0])
    assert stored[1] == token[:12]
    assert store.authenticate_token(app, token) == sa
    audit = conn.execute(
        "SELECT detail FROM authz.audit_draft WHERE action = 'service_account.token.issued'"
    ).fetchone()
    assert audit[0] == "prefix-only" and token not in audit[0]


def test_revocation_applies_at_the_next_request(conn: Any, app: Any, mig: Any) -> None:
    admin, sa = _sa_setup(conn)
    token = store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(10))
    assert store.authenticate_token(app, token) == sa
    store.revoke_token(app, editor=admin, token=token)
    assert store.authenticate_token(app, token) is None


def test_token_lifetime_cannot_exceed_the_account(conn: Any, app: Any, mig: Any) -> None:
    admin, sa = _sa_setup(conn)
    with pytest.raises(store.RefusedError) as exc:
        store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(120))
    assert exc.value.reason == "lifetime-exceeds-account"


def test_expired_account_authenticates_nothing(conn: Any, app: Any, mig: Any) -> None:
    admin, sa = _sa_setup(conn)
    token = store.issue_token(app, editor=admin, service_account=sa, expires_at=in_future(10))
    conn.execute(
        "UPDATE authz.service_account SET expires_at = now() - %s WHERE id = %s",
        (timedelta(seconds=1), sa),
    )
    conn.execute("UPDATE authz.service_account_token SET expires_at = now() + interval '1 day'")
    assert store.authenticate_token(app, token) is None


def test_unknown_token_is_not_authenticated(conn: Any, app: Any, mig: Any) -> None:
    assert store.authenticate_token(app, store.TOKEN_PREFIX + "x" * 43) is None
