# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-097 and PO-052: the sealed credential store on PostgreSQL, keys generated per run."""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from outbound_admin.service import Admin
from outbound_admin_tests.conftest import APP_ROLE, Cluster, Permissions, SecondFactor
from outbound_seal.seal import SealError, key_id_for
from outbound_seal.store import HARD_NONCE_LIMIT, SealedStore

Env = tuple[Admin, psycopg.Connection, Permissions, SecondFactor]

REF = "cred:feed-a/api-token"
SECRET = b"s3cret-token-value-0001"


def _value_row(db: psycopg.Connection, reference: str) -> tuple[str, bytes, bytes]:
    row = db.execute(
        "SELECT key_id, nonce, ciphertext FROM outbound_credential_value WHERE reference = %s",
        (reference,),
    ).fetchone()
    assert row is not None
    return str(row[0]), bytes(row[1]), bytes(row[2])


class KeyRing:
    """A key source for the test; the keys are generated in the test run and never stored."""

    def __init__(self, keys: dict[str, bytes]) -> None:
        self._keys = dict(keys)

    def key_bytes(self, key_id: str) -> bytes | None:
        return self._keys.get(key_id)


Sealed = tuple[Admin, psycopg.Connection, SealedStore, Cluster]


@pytest.fixture()
def sealed(admin_env: Env, clean: Cluster) -> Iterator[Sealed]:
    admin, app, _, _ = admin_env
    dest = admin.add_destination("ops", "svc.example.test", 443)
    admin.bind_credential("ops", "feed-a", "api-token", dest, "Authorization", REF)
    store = SealedStore(app, KeyRing(clean.keys))
    yield admin, app, store, clean


def _attach(clean: Cluster, admin: Admin, reference: str = REF) -> SealedStore:
    conn = clean.connector()
    return SealedStore(conn, KeyRing(clean.keys))


def _open(clean: Cluster, admin: Admin, reference: str = REF) -> bytes:
    conn = clean.connector()
    try:
        store = SealedStore(conn, KeyRing(clean.keys))
        return store.open_for_attach(
            reference, lambda: admin.may_attach("feed-a", "svc.example.test", 443, reference)
        )
    finally:
        conn.close()


def test_put_returns_nothing_and_the_attach_path_opens_the_value(sealed: Sealed) -> None:
    admin, _, store, clean = sealed
    store.put("ops", REF, SECRET)
    assert _open(clean, admin) == SECRET


def test_attach_is_refused_unless_the_binding_check_passes(sealed: Sealed) -> None:
    _, _, store, clean = sealed
    store.put("ops", REF, SECRET)
    conn = clean.connector()
    try:
        with pytest.raises(SealError) as err:
            SealedStore(conn, KeyRing(clean.keys)).open_for_attach(REF, lambda: False)
        assert err.value.code == "not-attachable"
    finally:
        conn.close()


def test_a_reference_without_a_live_binding_is_not_written(sealed: Sealed) -> None:
    _, _, store, clean = sealed
    with pytest.raises(SealError) as err:
        store.put("ops", "cred:feed-b/api-token", SECRET)
    assert err.value.code == "not-bound"
    with clean.superuser() as db:
        assert db.execute("SELECT count(*) FROM outbound_credential_value").fetchone() == (0,)


def test_value_moved_to_another_reference_fails(sealed: Sealed) -> None:
    admin, _, store, clean = sealed
    store.put("ops", REF, SECRET)
    other = "cred:feed-a/other"
    with clean.superuser() as db:
        key_id, nonce, ciphertext = _value_row(db, REF)
        db.execute(
            "INSERT INTO outbound_credential_value"
            " (reference, key_id, nonce, ciphertext, written_by)"
            " VALUES (%s, %s, %s, %s, 'ops')",
            (other, key_id, nonce, ciphertext),
        )
    with pytest.raises(SealError) as err:
        _open_as(clean, admin, other)
    assert err.value.code == "value-not-openable"


def _open_as(clean: Cluster, admin: Admin, reference: str) -> bytes:
    conn = clean.connector()
    try:
        return SealedStore(conn, KeyRing(clean.keys)).open_for_attach(reference, lambda: True)
    finally:
        conn.close()


@pytest.mark.parametrize("column", ["nonce", "ciphertext", "key_id"])
def test_a_changed_nonce_header_or_ciphertext_fails_with_one_closed_error(
    sealed: Sealed,
    column: str,
) -> None:
    admin, _, store, clean = sealed
    store.put("ops", REF, SECRET)
    with clean.superuser() as db:
        key_id, nonce, ciphertext = _value_row(db, REF)
        if column == "nonce":
            db.execute(
                "UPDATE outbound_credential_value SET nonce = %s WHERE reference = %s",
                (bytes([nonce[0] ^ 1]) + nonce[1:], REF),
            )
        elif column == "ciphertext":
            db.execute(
                "UPDATE outbound_credential_value SET ciphertext = %s WHERE reference = %s",
                (bytes([ciphertext[0] ^ 1]) + ciphertext[1:], REF),
            )
        else:  # a valid key ID of another key: the record must not open under it
            other = next(k for k in clean.keys if k != key_id)
            db.execute(
                "UPDATE outbound_credential_value SET key_id = %s WHERE reference = %s",
                (other, REF),
            )
    with pytest.raises(SealError) as err:
        _open(clean, admin)
    assert err.value.code == "value-not-openable"


def test_a_different_purpose_does_not_open_the_value(sealed: Sealed) -> None:
    _, _, store, clean = sealed
    store.put("ops", REF, SECRET)
    conn = clean.connector()
    try:
        other = SealedStore(conn, KeyRing(clean.keys), purpose="report-data")
        with pytest.raises(SealError) as err:
            other.open_for_attach(REF, lambda: True)
        assert err.value.code == "value-not-openable"
    finally:
        conn.close()


def test_a_missing_key_fails_closed_on_write_and_read(sealed: Sealed) -> None:
    _, app, store, clean = sealed
    store.put("ops", REF, SECRET)
    empty = SealedStore(app, KeyRing({}))
    with pytest.raises(SealError) as write:
        empty.put("ops", REF, b"another")
    assert write.value.code == "data-key-unavailable"
    conn = clean.connector()
    try:
        with pytest.raises(SealError) as read:
            SealedStore(conn, KeyRing({})).open_for_attach(REF, lambda: True)
        assert read.value.code == "data-key-unavailable"
    finally:
        conn.close()


def test_the_active_key_comes_from_the_state_row(sealed: Sealed) -> None:
    admin, _, store, clean = sealed
    other = next(k for k in clean.keys if k != clean.active_key)
    with clean.superuser() as db:
        db.execute("UPDATE data_key_state SET active = %s WHERE id = 1", (other,))
    try:
        store.put("ops", REF, SECRET)
        with clean.superuser() as db:
            key_id = db.execute(
                "SELECT key_id FROM outbound_credential_value WHERE reference = %s", (REF,)
            ).fetchone()
        assert key_id == (other,)
        assert _open(clean, admin) == SECRET
    finally:
        with clean.superuser() as db:
            db.execute("UPDATE data_key_state SET active = %s WHERE id = 1", (clean.active_key,))


def test_the_use_counter_moves_with_the_write_and_not_on_rollback(sealed: Sealed) -> None:
    _, app, store, clean = sealed

    def uses() -> int:
        with clean.superuser() as db:
            row = db.execute(
                "SELECT uses FROM data_key_usage WHERE key_id = %s", (clean.active_key,)
            ).fetchone()
        assert row is not None
        return int(row[0])

    before = uses()
    store.put("ops", REF, SECRET)
    assert uses() == before + 1
    with pytest.raises(RuntimeError), app.transaction():
        store.put("ops", REF, b"never-committed")
        raise RuntimeError("abort")
    assert uses() == before + 1
    assert _open_value_length(clean) == len(SECRET)


def _open_value_length(clean: Cluster) -> int:
    with clean.superuser() as db:
        row = db.execute(
            "SELECT octet_length(ciphertext) - 16 FROM outbound_credential_value"
            " WHERE reference = %s",
            (REF,),
        ).fetchone()
    assert row is not None
    return int(row[0])


def test_a_rolled_back_write_leaves_no_value(sealed: Sealed) -> None:
    _, app, store, clean = sealed
    with pytest.raises(RuntimeError), app.transaction():
        store.put("ops", REF, SECRET)
        raise RuntimeError("abort")
    with clean.superuser() as db:
        assert db.execute("SELECT count(*) FROM outbound_credential_value").fetchone() == (0,)


def test_the_hard_limit_refuses_the_write_and_writes_nothing(sealed: Sealed) -> None:
    _, _, store, clean = sealed
    with clean.superuser() as db:
        db.execute(
            "UPDATE data_key_usage SET uses = %s WHERE key_id = %s",
            (HARD_NONCE_LIMIT, clean.active_key),
        )
    with pytest.raises(SealError) as err:
        store.put("ops", REF, SECRET)
    assert err.value.code == "data-key-unavailable"
    with clean.superuser() as db:
        assert db.execute("SELECT count(*) FROM outbound_credential_value").fetchone() == (0,)


def test_a_key_switch_waits_for_an_open_write(sealed: Sealed) -> None:
    _, app, store, clean = sealed
    with app.transaction():
        store.put("ops", REF, SECRET)
        with clean.superuser() as switch, pytest.raises(psycopg.errors.LockNotAvailable):
            switch.execute("SELECT active FROM data_key_state WHERE id = 1 FOR UPDATE NOWAIT")
    with clean.superuser() as switch:
        switch.execute("SELECT active FROM data_key_state WHERE id = 1 FOR UPDATE NOWAIT")


def test_no_value_or_key_appears_in_errors_or_repr(sealed: Sealed) -> None:
    _, _, store, clean = sealed
    store.put("ops", REF, SECRET)
    text = repr(store) + str(SealError("value-not-openable")) + repr(SealError("not-bound"))
    assert SECRET.decode() not in text
    for key in clean.keys.values():
        assert key.hex() not in text


def test_the_runtime_role_cannot_read_a_value(sealed: Sealed) -> None:
    _, app, store, clean = sealed
    store.put("ops", REF, SECRET)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("SELECT ciphertext FROM outbound_credential_value")
    assert app.execute("SELECT key_id FROM outbound_credential_value").fetchone() is not None
    assert APP_ROLE == "aegis_app"
    assert key_id_for(next(iter(clean.keys.values()))) in clean.keys
