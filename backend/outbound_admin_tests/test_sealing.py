# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-097, PO-052 and DEC-098 (F-176..F-178): the sealed credential store on PostgreSQL.

Keys are generated per run and held only by the test's key source. Values are written through
the administration service as the runtime role; the attach read runs on a superuser connection
because v0.1 has no attach role (the plan names it when the first connector is integrated).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import psycopg
import pytest
from psycopg import errors

from outbound_admin.service import Admin, AdminError
from outbound_admin_tests.conftest import AuditTable, Cluster, Permissions, SecondFactor
from outbound_seal.seal import SealError
from outbound_seal.store import MAX_VALUE_BYTES, open_for_attach

REF = "cred:feed-a/api-token"
OTHER_REF = "cred:feed-a/other-token"
SECRET = b"s3cret-token-value-0001"
HOST = "svc.example.test"


class KeyRing:
    def __init__(self, keys: dict[str, bytes]) -> None:
        self._keys = dict(keys)

    def key_bytes(self, key_id: str) -> bytes | None:
        return self._keys.get(key_id)


@dataclass
class World:
    admin: Admin
    app: psycopg.Connection
    clean: Cluster
    binding: int  # the live binding for REF


@pytest.fixture()
def world(clean: Cluster) -> Iterator[World]:
    perms = Permissions(
        {
            ("ops", "outbound.destinations.manage"),
            ("ops", "connector.credentials.manage"),
            ("ops", "outbound.organisation.authority"),
        }
    )
    app = clean.app()
    admin = Admin(
        app,
        perms,
        SecondFactor(),
        AuditTable(),
        aegis_networks=[],
        keys=KeyRing(clean.keys),
    )
    dest = admin.add_destination("ops", HOST, 443)
    binding = admin.bind_credential("ops", "feed-a", "api-token", dest, "Authorization", REF)
    try:
        yield World(admin, app, clean, binding)
    finally:
        app.close()


def _attach(clean: Cluster, reference: str = REF, *, host: str = HOST, port: int = 443) -> bytes:
    with clean.superuser() as db:
        return open_for_attach(db, KeyRing(clean.keys), "feed-a", host, port, reference)


def _attach_error(clean: Cluster, reference: str = REF, *, host: str = HOST) -> str:
    with pytest.raises(SealError) as refused:
        _attach(clean, reference, host=host)
    return refused.value.code


def _row(clean: Cluster, binding_id: int) -> tuple[str, bytes, bytes] | None:
    with clean.superuser() as db:
        row = db.execute(
            "SELECT key_id, nonce, ciphertext FROM outbound_credential_value WHERE binding_id = %s",
            (binding_id,),
        ).fetchone()
    return None if row is None else (str(row[0]), bytes(row[1]), bytes(row[2]))


def test_put_then_attach_opens_the_value(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    assert _attach(world.clean) == SECRET


def test_attach_is_refused_for_another_host_or_an_unknown_reference(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    assert _attach_error(world.clean, host="other.example.test") == "not-attachable"
    assert _attach_error(world.clean, reference=OTHER_REF) == "not-attachable"


def test_put_is_permissioned_and_refusals_are_audited(world: World) -> None:
    unpermitted = Admin(
        world.app,
        Permissions(set()),
        SecondFactor(),
        AuditTable(),
        aegis_networks=[],
        keys=KeyRing(world.clean.keys),
    )
    with pytest.raises(AdminError) as refused:
        unpermitted.put_credential_value("mallory", world.binding, SECRET)
    assert refused.value.code == "not-permitted"
    assert _row(world.clean, world.binding) is None
    with world.clean.superuser() as db:
        event = db.execute(
            "SELECT event FROM outbound_audit_event WHERE actor = 'mallory'"
        ).fetchone()
    assert event == ("credential-refused",)


@pytest.mark.parametrize(
    "value",
    [b"", b"x" * (MAX_VALUE_BYTES + 1), b"line\r\nbreak", b" leading-space", b"tab\tinside"],
)
def test_values_a_header_cannot_carry_are_refused(world: World, value: bytes) -> None:
    with pytest.raises(AdminError) as refused:
        world.admin.put_credential_value("ops", world.binding, value)
    assert refused.value.code == "invalid-value"
    assert _row(world.clean, world.binding) is None


def test_a_refused_put_leaves_the_audit_event_without_the_value(world: World) -> None:
    with pytest.raises(AdminError):
        world.admin.put_credential_value("ops", world.binding, b"")
    world.admin.put_credential_value("ops", world.binding, SECRET)
    with world.clean.superuser() as db:
        rows = db.execute("SELECT event, detail::text FROM outbound_audit_event").fetchall()
    assert [r[0] for r in rows].count("credential-value-set") == 1
    assert all(SECRET.decode() not in r[1] for r in rows)


def test_a_binding_that_is_not_live_gets_no_value(world: World) -> None:
    world.admin.revoke_binding("ops", world.binding)
    with pytest.raises(AdminError) as refused:
        world.admin.put_credential_value("ops", world.binding, SECRET)
    assert refused.value.code == "not-bound"


def test_revocation_deletes_the_value_in_the_same_transaction(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    assert _row(world.clean, world.binding) is not None
    world.admin.revoke_binding("ops", world.binding)
    assert _row(world.clean, world.binding) is None


def test_a_new_binding_for_the_same_reference_starts_empty(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    world.admin.revoke_binding("ops", world.binding)
    dest = world.admin.add_destination("ops", "new.example.test", 443)
    fresh = world.admin.bind_credential("ops", "feed-a", "api-token", dest, "Authorization", REF)
    assert _attach_error(world.clean, host="new.example.test") == "not-attachable"
    assert _row(world.clean, fresh) is None


def test_a_value_moved_to_another_binding_fails_to_open(world: World) -> None:
    dest = world.admin.add_destination("ops", "other.example.test", 443)
    other = world.admin.bind_credential(
        "ops", "feed-a", "other-token", dest, "X-Api-Key", OTHER_REF
    )
    world.admin.put_credential_value("ops", world.binding, SECRET)
    with world.clean.superuser() as db:  # move the sealed row to the other reference and binding
        db.execute(
            "UPDATE outbound_credential_value SET binding_id = %s, reference = %s"
            " WHERE binding_id = %s",
            (other, OTHER_REF, world.binding),
        )
    assert _attach_error(world.clean, OTHER_REF, host="other.example.test") == "value-not-openable"


@pytest.mark.parametrize("column", ["nonce", "ciphertext"])
def test_a_changed_nonce_or_ciphertext_fails_with_one_closed_error(
    world: World, column: str
) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    row = _row(world.clean, world.binding)
    assert row is not None
    _, nonce, ciphertext = row
    flipped = bytearray(nonce if column == "nonce" else ciphertext)
    flipped[0] ^= 0x01
    statement = {
        "nonce": "UPDATE outbound_credential_value SET nonce = %s WHERE binding_id = %s",
        "ciphertext": "UPDATE outbound_credential_value SET ciphertext = %s WHERE binding_id = %s",
    }[column]
    with world.clean.superuser() as db:
        db.execute(statement, (bytes(flipped), world.binding))
    assert _attach_error(world.clean) == "value-not-openable"


def test_a_changed_key_id_fails_to_open(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    other = next(k for k in world.clean.keys if k != world.clean.active_key)
    with world.clean.superuser() as db:
        db.execute(
            "UPDATE outbound_credential_value SET key_id = %s WHERE binding_id = %s",
            (other, world.binding),
        )
    assert _attach_error(world.clean) == "value-not-openable"


def test_a_missing_key_fails_closed_on_write_and_read(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    empty = Admin(
        world.app,
        Permissions({("ops", "connector.credentials.manage")}),
        SecondFactor(),
        AuditTable(),
        aegis_networks=[],
        keys=KeyRing({}),
    )
    with pytest.raises(AdminError) as refused:
        empty.put_credential_value("ops", world.binding, b"another")
    assert refused.value.code == "data-key-unavailable"
    with pytest.raises(SealError) as read, world.clean.superuser() as db:
        open_for_attach(db, KeyRing({}), "feed-a", HOST, 443, REF)
    assert read.value.code == "data-key-unavailable"


def test_the_active_key_comes_from_the_state_row(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    row = _row(world.clean, world.binding)
    assert row is not None and row[0] == world.clean.active_key


def _uses(clean: Cluster, key_id: str) -> int:
    with clean.superuser() as db:
        row = db.execute("SELECT uses FROM data_key_usage WHERE key_id = %s", (key_id,)).fetchone()
    assert row is not None
    return int(row[0])


def test_the_use_counter_moves_with_the_write_and_not_on_rollback(world: World) -> None:
    before = _uses(world.clean, world.clean.active_key)
    world.admin.put_credential_value("ops", world.binding, SECRET)
    assert _uses(world.clean, world.clean.active_key) == before + 1
    with pytest.raises(RuntimeError), world.app.transaction():
        world.admin.put_credential_value("ops", world.binding, b"never-committed")
        raise RuntimeError("roll back")
    assert _uses(world.clean, world.clean.active_key) == before + 1


def test_a_rolled_back_write_leaves_no_value(world: World) -> None:
    with pytest.raises(RuntimeError), world.app.transaction():
        world.admin.put_credential_value("ops", world.binding, SECRET)
        raise RuntimeError("roll back")
    assert _row(world.clean, world.binding) is None


def test_the_hard_limit_refuses_the_write_and_writes_nothing(world: World) -> None:
    with world.clean.superuser() as db:
        db.execute(
            "UPDATE data_key_usage SET uses = 4294967296 WHERE key_id = %s",
            (world.clean.active_key,),
        )
    with pytest.raises(AdminError) as refused:
        world.admin.put_credential_value("ops", world.binding, SECRET)
    assert refused.value.code == "data-key-unavailable"
    assert _row(world.clean, world.binding) is None


def test_a_runtime_role_cannot_reset_the_counter(world: World) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        world.app.execute("UPDATE data_key_usage SET uses = 0")


def test_a_key_switch_waits_for_an_open_write(world: World) -> None:
    with world.app.transaction():
        world.admin.put_credential_value("ops", world.binding, SECRET)
        with world.clean.superuser() as other, pytest.raises(errors.LockNotAvailable):
            other.execute("SELECT 1 FROM data_key_state WHERE id = 1 FOR UPDATE NOWAIT")


def test_no_value_or_key_appears_in_errors_or_repr(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    with pytest.raises(SealError) as refused:
        _attach(world.clean, OTHER_REF)
    text = repr(refused.value) + str(refused.value) + repr(world.admin)
    assert SECRET.decode() not in text
    for key in world.clean.keys.values():
        assert key.hex() not in text


def test_the_runtime_role_cannot_read_a_value(world: World) -> None:
    world.admin.put_credential_value("ops", world.binding, SECRET)
    with pytest.raises(errors.InsufficientPrivilege):
        world.app.execute("SELECT ciphertext FROM outbound_credential_value")
