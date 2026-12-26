"""The draft adapter maps the identity sources to Caller (test doubles, no Django)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from authz_http.django_adapter import caller_from_request

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def _request(
    method: str = "POST", user: uuid.UUID | None = None, auth: str = "", key: str | None = "k"
) -> SimpleNamespace:
    account = SimpleNamespace(is_authenticated=user is not None, pk=user or 0)
    return SimpleNamespace(
        method=method,
        user=account,
        session=SimpleNamespace(session_key=key),
        headers={"Authorization": auth} if auth else {},
    )


def test_a_signed_in_post_gets_the_account_csrf_result_and_the_session_age() -> None:
    account = uuid.uuid4()
    created = NOW - timedelta(minutes=5)
    caller = caller_from_request(
        _request(user=account),
        csrf_ok=lambda _r: True,
        session_created_at=lambda _k: created,
        now=NOW,
    )
    assert caller.user_id == account and caller.csrf_ok and caller.second_factor_age == 300.0


def test_a_post_without_csrf_is_marked_and_a_get_is_not() -> None:
    account = uuid.uuid4()
    post = caller_from_request(
        _request(user=account), csrf_ok=lambda _r: False, session_created_at=lambda _k: NOW, now=NOW
    )
    get = caller_from_request(
        _request("GET", user=account),
        csrf_ok=lambda _r: False,
        session_created_at=lambda _k: NOW,
        now=NOW,
    )
    assert post.csrf_ok is False and get.csrf_ok is True


def test_a_bearer_header_is_a_bearer_and_no_session_age() -> None:
    caller = caller_from_request(
        _request(auth="Bearer aegis_sa_value"),
        csrf_ok=lambda _r: False,
        session_created_at=lambda _k: NOW,
        now=NOW,
    )
    assert (
        caller.bearer == "aegis_sa_value"
        and caller.user_id is None
        and caller.second_factor_age is None
    )
