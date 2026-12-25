# SPDX-License-Identifier: AGPL-3.0-only
"""F-095 (COORD-20261225-PO-006 item 1, DEC-074 D-3): server-side session storage.

Runs in both profiles of the identity tests:

- ``apidev.identity_settings`` (Django's database engine, the I2 profile): the **expected-failure
  baseline**. It asserts that the bearer session key is stored in clear in ``django_session``,
  which is the defect F-095 records. It passes while the defect exists and documents it.
- ``apidev.identity_digest_settings`` (the disposable ``identity_sessionproof`` engine, not
  adopted): no raw session key in any table, dump, log or event in every session state;
  rotation, sign-out, revocation, concurrent save after logout, expiry and cleanup keep their
  semantics; legacy sessions fail after the transition and restored sessions fail after the
  restore invalidation.

Synthetic data only. Session keys are compared through booleans so that no failure report
prints one (PO-007 F-052 diagnostics rule).
"""

from __future__ import annotations

import logging
import os
from datetime import timedelta
from typing import Any

import pytest
from django.conf import settings
from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.models import Session
from django.utils import timezone
from pytest_django import Settings

from identity import signin
from identity.models import SecurityEvent, SessionRecord
from identity.signin import key_digest
from identity_tests.conftest import Clock
from identity_tests.support import (
    SESSION_COOKIE,
    Admin,
    Browser,
    code_at,
    database_text,
    enrol_admin,
)

PROOF_ENGINE = "identity_sessionproof.store"
LEGACY_ENGINE = "django.contrib.sessions.backends.db"
PROOF = settings.SESSION_ENGINE == PROOF_ENGINE
CONTAINER = os.environ.get("AEGIS_TEST_PG_CONTAINER", "")
REQUIRED = os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1"

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")
proof_only = pytest.mark.skipif(not PROOF, reason="digest store profile only")
baseline_only = pytest.mark.skipif(PROOF, reason="legacy engine baseline only")


def sign_in(browser: Browser, admin: Admin, clock: Clock, **second: str) -> Any:
    first = browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200, first.content
    body = second or {"totp_code": code_at(admin.secret, clock())}
    return browser.send("POST", "/api/v1/session/second_factor", body)


def events_text() -> str:
    return "\n".join(f"{e} {e.target}" for e in SecurityEvent.objects.all())


def found(keys: list[str], *texts: str) -> list[bool]:
    """Per key: does it occur in any of the texts (booleans only, never the key)."""
    return [any(k in t for t in texts) for k in keys]


def session_rows(key: str) -> bool:
    from identity_sessionproof.models import DigestSession

    return bool(DigestSession.objects.filter(key_sha256=key_digest(key)).exists())


def cookie_copy(key: str, address: str) -> Browser:
    copy = Browser(address)
    copy.client.cookies[SESSION_COOKIE] = key
    return copy


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    enrolled = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)
    return enrolled


# --- expected-failure baseline (legacy engine) ----------------------------------------------


@baseline_only
def test_baseline_legacy_engine_stores_the_bearer_key_in_clear(
    admin: Admin, view_clock: Clock
) -> None:
    """F-095 as found: the registry holds the digest, but django_session holds the raw key that
    the cookie carries. This control passes while the defect exists."""
    browser = Browser("192.0.2.20")
    assert sign_in(browser, admin, view_clock).status_code == 200
    key = browser.session_key() or ""
    assert key and SessionRecord.objects.filter(session_key_sha256=key_digest(key)).exists()
    assert found([key], database_text()) == [True]
    assert Session.objects.filter(session_key=key).exists()


# --- digest store (proof profile) -----------------------------------------------------------


@proof_only
def test_no_raw_key_at_rest_in_any_session_state(
    view_clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    """Pre-authentication (setup context), setup session, password-verified context (pending
    MFA), restricted recovery session and authenticated session: the key the cookie carries is
    never stored; its digest is the row's key."""
    caplog.set_level(logging.DEBUG)
    keys: list[str] = []
    setup = Browser("192.0.2.21")
    admin = enrol_admin(setup, view_clock())  # setup context, then the setup session
    keys.append(setup.session_key() or "")
    assert session_rows(keys[-1])
    assert setup.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)

    pending = Browser("192.0.2.22")
    first = pending.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200
    keys.append(pending.session_key() or "")
    assert session_rows(keys[-1])  # password-verified context (pending second factor)
    assert found(keys, database_text()) == [False] * len(keys)

    restricted = Browser("192.0.2.23")
    response = sign_in(restricted, admin, view_clock, recovery_code=admin.recovery_codes[0])
    assert response.status_code == 200 and response.json() == {"next": "enrol_totp"}
    keys.append(restricted.session_key() or "")
    view_clock.advance(seconds=30)

    full = Browser("192.0.2.24")
    assert sign_in(full, admin, view_clock).status_code == 200
    keys.append(full.session_key() or "")
    assert full.get("/api/v1/session").status_code == 200
    assert all(keys) and len(set(keys)) == len(keys)
    for key in keys[2:]:
        assert session_rows(key)
        assert SessionRecord.objects.filter(session_key_sha256=key_digest(key)).exists()

    logs = "\n".join(r.getMessage() for r in caplog.records)
    assert found(keys, database_text(), logs, events_text()) == [False] * len(keys)
    assert not Session.objects.exists()  # the legacy table stays empty


@proof_only
def test_rotation_deletes_the_previous_row_and_the_old_key_fails(
    admin: Admin, view_clock: Clock
) -> None:
    browser = Browser("192.0.2.25")
    first = browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200
    before = browser.session_key() or ""  # password-verified context
    second = browser.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, view_clock())}
    )
    assert second.status_code == 200
    after = browser.session_key() or ""
    assert before and after and before != after
    assert not session_rows(before) and session_rows(after)
    assert cookie_copy(before, "192.0.2.26").get("/api/v1/session").status_code == 401
    assert cookie_copy(after, "192.0.2.27").get("/api/v1/session").status_code == 200


@proof_only
def test_sign_out_and_revocation_delete_the_row_in_one_transaction(
    admin: Admin, view_clock: Clock
) -> None:
    one, two = Browser("192.0.2.28"), Browser("192.0.2.29")
    assert sign_in(one, admin, view_clock).status_code == 200
    view_clock.advance(seconds=30)
    assert sign_in(two, admin, view_clock).status_code == 200
    k1, k2 = one.session_key() or "", two.session_key() or ""
    assert one.send("DELETE", "/api/v1/session").status_code == 204
    assert (
        not session_rows(k1)
        and cookie_copy(k1, "192.0.2.30").get("/api/v1/session").status_code == 401
    )
    assert signin.revoke(list(SessionRecord.objects.all())) == 1  # host/administrator path (D9)
    assert not session_rows(k2) and not SessionRecord.objects.exists()
    assert two.get("/api/v1/session").status_code == 401


@proof_only
def test_save_after_a_concurrent_logout_does_not_resurrect_the_session() -> None:
    from django.contrib.sessions.backends.base import SessionBase

    from identity_sessionproof.store import SessionStore

    created: SessionBase = SessionStore()
    created["synthetic"] = 1
    created.create()
    key = created.session_key or ""
    writer, logout = SessionStore(key), SessionStore(key)
    assert writer.get("synthetic") == 1  # loaded before the logout
    logout.flush()  # the other request signs out: row deleted
    writer["later"] = 2
    with pytest.raises(UpdateError):  # Django's SessionInterrupted path in the middleware
        writer.save()
    assert not session_rows(key) and not SessionStore().exists(key)


@proof_only
def test_expired_rows_are_not_loaded_and_cleanup_removes_them() -> None:
    from identity_sessionproof.models import DigestSession
    from identity_sessionproof.store import SessionStore

    store = SessionStore()
    store["synthetic"] = 1
    store.create()
    key = store.session_key or ""
    DigestSession.objects.filter(key_sha256=key_digest(key)).update(
        expire_date=timezone.now() - timedelta(seconds=1)
    )
    assert SessionStore(key).load() == {}
    SessionStore.clear_expired()
    assert not session_rows(key)


@proof_only
def test_transition_legacy_sessions_fail_and_are_invalidated(
    admin: Admin, view_clock: Clock, settings: Settings
) -> None:
    """A session created by the legacy engine (raw key in django_session) is not readable by
    the digest store; the transition invalidation removes it with its registry row."""
    from identity_sessionproof.invalidate import invalidate_all

    settings.SESSION_ENGINE = LEGACY_ENGINE
    legacy = Browser("192.0.2.31")
    assert sign_in(legacy, admin, view_clock).status_code == 200
    key = legacy.session_key() or ""
    assert Session.objects.filter(session_key=key).exists()  # the old shape, raw key
    settings.SESSION_ENGINE = PROOF_ENGINE
    assert cookie_copy(key, "192.0.2.32").get("/api/v1/session").status_code == 401
    counts = invalidate_all()
    assert counts["legacy"] >= 1 and counts["registry"] >= 1
    assert not Session.objects.exists() and not SessionRecord.objects.exists()
    assert found([key], database_text()) == [False]


@proof_only
@pytest.mark.skipif(not CONTAINER and not REQUIRED, reason="AEGIS_TEST_PG_CONTAINER not set")
def test_restore_does_not_bring_sessions_back(
    admin: Admin, view_clock: Clock, tmp_path: Any
) -> None:
    """A dump holds digests only, so a restored database cannot hand out keys; but the restored
    rows still match the cookie that was live at dump time. Expected-failure control: right
    after the restore that cookie is accepted again; the restore invalidation removes it."""
    from identity_sessionproof.invalidate import invalidate_all
    from identity_tests.test_keyring_reset_restore import Backup, _database, _docker

    browser = Browser("192.0.2.33")
    assert sign_in(browser, admin, view_clock).status_code == 200
    key = browser.session_key() or ""
    dbname, user, schema = _database()
    plain = _docker("pg_dump", "-U", user, "-n", schema, dbname)
    assert found([key], plain) == [False] and key_digest(key) in plain
    backup = Backup(tmp_path, "f095", ring=False)
    try:
        assert browser.send("DELETE", "/api/v1/session").status_code == 204
        assert cookie_copy(key, "192.0.2.34").get("/api/v1/session").status_code == 401
        backup.restore_database()
        # Control: without the invalidation the restored row and registry entry are live again.
        assert cookie_copy(key, "192.0.2.35").get("/api/v1/session").status_code == 200
        counts = invalidate_all()
        assert counts["digest"] >= 1 and counts["registry"] >= 1
        assert cookie_copy(key, "192.0.2.36").get("/api/v1/session").status_code == 401
    finally:
        backup.remove()
