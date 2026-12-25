# SPDX-License-Identifier: AGPL-3.0-only
"""F-095 / DEC-075 (COORD-20261225-PO-006 item 1, PO-008 item 1): server-side session storage.

Runs in both profiles of the identity tests:

- ``apidev.identity_settings`` (``identity.sessionstore``, adopted for isolated identity by
  DEC-075): no raw session key in any table, dump, log or event in every session state; no
  orphaned rows; malformed cookies; rotation, sign-out, explicit revocation, concurrent save
  after logout, expiry and cleanup keep their semantics; key ring reset removes every session
  row (pre-authentication included) and rolls back as a whole; legacy sessions fail after the
  transition; restored sessions fail after the restore invalidation, which is fail-closed and
  retry-safe; the raw store is never selected silently.
- ``apidev.identity_legacy_settings`` (Django's raw-key database engine, declared as the
  control): the **expected-failure baseline** only. It asserts that the bearer session key is
  stored in clear in ``django_session``, the defect F-095 records.

Synthetic data only. Session keys are compared through booleans so that no failure report
prints one (PO-007 F-052 diagnostics rule).
"""

from __future__ import annotations

import logging
import os
import time
from datetime import timedelta
from typing import Any

import psycopg
import pytest
from django.conf import settings
from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.models import Session
from django.core.exceptions import ImproperlyConfigured
from django.db import OperationalError, connection
from django.utils import timezone
from psycopg.conninfo import make_conninfo
from pytest_django import Settings

from identity import keyring_reset, sessions, signin
from identity.models import DigestSession, SecurityEvent, SessionRecord
from identity.sessionstore import SessionStore
from identity.signin import key_digest
from identity_tests.conftest import Clock
from identity_tests.support import (
    SESSION_COOKIE,
    Admin,
    Browser,
    code_at,
    database_text,
    db_conninfo,
    enrol_admin,
)

PROOF_ENGINE = "identity.sessionstore"
LEGACY_ENGINE = "django.contrib.sessions.backends.db"
PROOF = settings.SESSION_ENGINE == PROOF_ENGINE
CONTAINER = os.environ.get("AEGIS_TEST_PG_CONTAINER", "")
REQUIRED = os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1"

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")
proof_only = pytest.mark.skipif(not PROOF, reason="digest store profile only")  # adopted profile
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
    return bool(DigestSession.objects.filter(key_sha256=key_digest(key)).exists())


def orphans() -> list[str]:
    """Digest rows that belong to no live state: neither a registry session nor a
    pre-authentication session (setup context or pending second factor) still in its data."""
    out = []
    for row in DigestSession.objects.all():
        data = SessionStore().decode(row.session_data)
        registered = SessionRecord.objects.filter(session_key_sha256=row.key_sha256).exists()
        if not registered and not ({"identity.setup", "identity.pending"} & set(data)):
            out.append(row.key_sha256[:8])
    return out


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


# --- digest store (adopted for isolated identity, DEC-075) -----------------------------------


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
    settings.SESSION_ENGINE = LEGACY_ENGINE
    settings.IDENTITY_LEGACY_SESSION_CONTROL = True
    legacy = Browser("192.0.2.31")
    assert sign_in(legacy, admin, view_clock).status_code == 200
    key = legacy.session_key() or ""
    assert Session.objects.filter(session_key=key).exists()  # the old shape, raw key
    settings.SESSION_ENGINE = PROOF_ENGINE
    settings.IDENTITY_LEGACY_SESSION_CONTROL = False
    assert cookie_copy(key, "192.0.2.32").get("/api/v1/session").status_code == 401
    counts = sessions.invalidate_all()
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
        counts = sessions.invalidate_all()
        assert counts["digest"] >= 1 and counts["registry"] >= 1
        assert cookie_copy(key, "192.0.2.36").get("/api/v1/session").status_code == 401
        view_clock.advance(seconds=30)
        fresh = Browser("192.0.2.37")  # fresh authentication works after the invalidation
        assert sign_in(fresh, admin, view_clock).status_code == 200
        assert fresh.get("/api/v1/session").status_code == 200
        assert orphans() == []
    finally:
        backup.remove()


# --- PO-008 item 1 additions (DEC-075) ------------------------------------------------------

MALFORMED = ["", "x", "a" * 31, "a" * 33, "a" * 1000, "A" * 32, "../../../etc/passwd", "%00" * 11]


@proof_only
def test_malformed_cookies_are_no_session_and_create_nothing(
    admin: Admin, view_clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    """Malformed cookie values (wrong length, case, characters, non-ASCII) are treated as no
    session: 401, no exception, no row created, and the value is not logged."""
    caplog.set_level(logging.DEBUG)
    before = DigestSession.objects.count()
    for n, value in enumerate(MALFORMED):
        response = cookie_copy(value, f"192.0.2.{100 + n}").get("/api/v1/session")
        assert response.status_code == 401, (n, response.status_code)
    candidates: list[str | None] = [*MALFORMED, "\u00e9" * 32, "a" * 31 + "\u00e9", None]
    for candidate in candidates:
        store = SessionStore(candidate)
        assert store.load() == {} and not store.exists(candidate or "")
        store.delete(candidate)  # deleting a malformed key is a no-op, not an error
    assert DigestSession.objects.count() == before
    logs = "\n".join(r.getMessage() for r in caplog.records)
    long_values = [v for v in MALFORMED if len(v) > 8]
    assert found(long_values, logs) == [False] * len(long_values)


@proof_only
def test_no_orphaned_rows_across_setup_pending_restricted_and_authenticated(
    view_clock: Clock,
) -> None:
    """Every session row belongs to a live state at every step, and sign-out, abandonment of a
    password-verified context and revocation leave no row behind."""
    setup = Browser("192.0.2.50")
    admin = enrol_admin(setup, view_clock())
    assert orphans() == []
    assert setup.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)
    assert orphans() == [] and DigestSession.objects.count() == 0

    pending = Browser("192.0.2.51")
    first = pending.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200 and orphans() == []
    restricted = Browser("192.0.2.52")
    response = sign_in(restricted, admin, view_clock, recovery_code=admin.recovery_codes[0])
    assert response.status_code == 200 and orphans() == []
    view_clock.advance(seconds=30)
    full = Browser("192.0.2.53")
    assert sign_in(full, admin, view_clock).status_code == 200 and orphans() == []
    assert DigestSession.objects.count() == 3

    assert pending.send("DELETE", "/api/v1/session").status_code in (204, 401)
    assert not session_rows(pending.session_key() or "x" * 32) and orphans() == []
    assert restricted.send("DELETE", "/api/v1/session").status_code == 204
    assert orphans() == []
    assert signin.revoke(list(SessionRecord.objects.all())) == 1
    assert orphans() == [] and DigestSession.objects.count() == 0
    assert full.get("/api/v1/session").status_code == 401


@proof_only
def test_keyring_reset_removes_every_session_row_including_pre_authentication(
    view_clock: Clock,
) -> None:
    """Engine-aware reset (F-095 finding): the reset deletes digest rows of every state, the
    password-verified context included, and no legacy rows exist to miss."""
    from identity_tests.test_keyring_reset import lose_ring, reset

    browser = Browser("192.0.2.54")
    admin = enrol_admin(browser, view_clock())
    view_clock.advance(seconds=30)
    pending = Browser("192.0.2.55")
    first = pending.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200
    anonymous = SessionStore()  # a pre-authentication row without a registry entry
    anonymous["identity.setup"] = {"synthetic": True}
    anonymous.create()
    assert DigestSession.objects.count() == 3
    lose_ring()
    result = reset()
    assert result.action == "reset"
    assert DigestSession.objects.count() == 0 and not Session.objects.exists()
    assert not SessionRecord.objects.exists()
    assert browser.get("/api/v1/session").status_code == 401
    assert pending.session_key() and not session_rows(pending.session_key() or "")


@proof_only
def test_keyring_reset_failure_rolls_the_session_deletion_back(
    view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from identity_tests.test_keyring_reset import Crash, crash_at, lose_ring, reset

    browser = Browser("192.0.2.56")
    enrol_admin(browser, view_clock())
    before = sorted(DigestSession.objects.values_list("key_sha256", "expire_date"))
    registry = sorted(SessionRecord.objects.values_list("session_key_sha256", flat=True))
    assert before and registry
    lose_ring()
    crash_at(monkeypatch, "before-commit")
    with pytest.raises(Crash):
        reset()
    monkeypatch.setattr(keyring_reset, "hook", None)
    connection.close()
    assert sorted(DigestSession.objects.values_list("key_sha256", "expire_date")) == before
    assert sorted(SessionRecord.objects.values_list("session_key_sha256", flat=True)) == registry
    assert reset().action == "reset"  # the retry completes
    assert DigestSession.objects.count() == 0 and not SessionRecord.objects.exists()


@proof_only
def test_invalidation_fails_closed_under_a_held_lock_and_the_retry_completes(
    admin: Admin, view_clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    """Restore/transition invalidation: a competing transaction holds a lock, the invalidation
    times out (bounded, 5 s), changes nothing and reports only the error class; a retry after
    the competing transaction ends removes everything."""
    browser = Browser("192.0.2.57")
    assert sign_in(browser, admin, view_clock).status_code == 200
    key = browser.session_key() or ""
    rows = (DigestSession.objects.count(), SessionRecord.objects.count())
    with psycopg.connect(make_conninfo(**db_conninfo())) as other:
        other.execute("SELECT count(*) FROM identity_digestsession")  # holds ACCESS SHARE
        started = time.monotonic()
        with pytest.raises(OperationalError):
            sessions.invalidate_all()
        assert time.monotonic() - started < 30
        assert sessions.main(["invalidate"]) == 1
        other.rollback()
    err = capsys.readouterr().err
    assert "nothing was changed, retry" in err and key not in err and key_digest(key) not in err
    assert (DigestSession.objects.count(), SessionRecord.objects.count()) == rows
    assert cookie_copy(key, "192.0.2.58").get("/api/v1/session").status_code == 200
    assert sessions.main(["invalidate"]) == 0
    out = capsys.readouterr().out
    assert "registry=1" in out and key not in out
    assert DigestSession.objects.count() == 0 and not SessionRecord.objects.exists()
    assert cookie_copy(key, "192.0.2.59").get("/api/v1/session").status_code == 401
    assert sessions.main(["invalidate"]) == 0  # idempotent retry
    assert sessions.main([]) == 2


@proof_only
def test_rollback_never_selects_the_raw_store_silently(
    admin: Admin, view_clock: Clock, settings: Settings
) -> None:
    """DEC-075 P-2: switching identity back to Django's raw-key engine without declaring the
    legacy control is refused (identity.E002, revoke and reset refuse); a declared rollback
    does not read digest-store sessions, so old state is not reused."""
    from identity.checks import check_session_storage

    browser = Browser("192.0.2.60")
    assert sign_in(browser, admin, view_clock).status_code == 200
    key = browser.session_key() or ""
    assert check_session_storage() == []
    settings.SESSION_ENGINE = LEGACY_ENGINE
    settings.IDENTITY_LEGACY_SESSION_CONTROL = False
    assert [m.id for m in check_session_storage()] == ["identity.E002"]
    with pytest.raises(ImproperlyConfigured):
        sessions.mode()
    with pytest.raises(ImproperlyConfigured):
        signin.revoke(list(SessionRecord.objects.all()))
    assert SessionRecord.objects.count() == 1  # the refused revoke changed nothing
    settings.IDENTITY_LEGACY_SESSION_CONTROL = True  # declared control only
    assert check_session_storage() == []
    assert cookie_copy(key, "192.0.2.61").get("/api/v1/session").status_code == 401
    settings.SESSION_ENGINE = PROOF_ENGINE
    settings.IDENTITY_LEGACY_SESSION_CONTROL = False
    assert sessions.invalidate_all()["digest"] == 1
    assert cookie_copy(key, "192.0.2.62").get("/api/v1/session").status_code == 401
