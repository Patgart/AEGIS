# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-093 proof on disposable PostgreSQL, as the runtime role aegis_app."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from outbound.policy import IPNetwork, Policy, network, parse_address
from outbound_admin.service import Admin, AdminError
from outbound_admin_tests.conftest import APP_ROLE, AuditTable, Cluster, Permissions, SecondFactor
from outbound_tests.fixtures import CANARY  # the canary must never reach any table

Env = tuple[Admin, psycopg.Connection, Permissions, SecondFactor]
T0 = datetime(2026, 12, 26, 15, 0, tzinfo=UTC)


def _audit_events(cluster: Cluster) -> list[tuple[str, str]]:
    with cluster.superuser() as db:
        rows = db.execute("SELECT event, actor FROM outbound_audit_event ORDER BY id").fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def test_public_destination_is_added_and_audited(admin_env: Env, clean: Cluster) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "Svc.Example.TEST.", 443)
    dest = admin.destination(dest_id)
    assert (dest.host, dest.port, dest.version, dest.enabled) == ("svc.example.test", 443, 1, True)
    assert ("destination-added", "ops") in _audit_events(clean)


def test_loopback_and_metadata_can_never_be_authorised(admin_env: Env, clean: Cluster) -> None:
    admin, _, _, _ = admin_env
    for cidr in ("127.0.0.2/32", "169.254.169.254/32", "fe80::/64"):
        with pytest.raises(AdminError) as err:
            admin.add_destination(
                "ops",
                "svc.example.test",
                443,
                scope="organisation",
                cidrs=[cidr],
                proof="fresh-totp-123",
            )
        assert err.value.code == "never-authorisable"
    assert ("destination-refused", "ops") in _audit_events(clean)
    with clean.superuser() as db:
        assert db.execute("SELECT count(*) FROM outbound_destination").fetchone() == (0,)


def test_aegis_own_network_can_never_be_authorised(clean: Cluster) -> None:
    conn = clean.app()
    try:
        admin = Admin(
            conn,
            Permissions(
                {
                    ("ops", "outbound.destinations.manage"),
                    ("ops", "outbound.organisation.authority"),
                }
            ),
            SecondFactor(),
            _audit(),
            aegis_networks=[_net("10.20.0.0/16")],
        )
        with pytest.raises(AdminError) as err:
            admin.add_destination(
                "ops",
                "svc.example.test",
                443,
                scope="organisation",
                cidrs=["10.20.5.0/24"],
                proof="fresh-totp-123",
            )
        assert err.value.code == "never-authorisable"
    finally:
        conn.close()


def test_internal_range_needs_organisation_scope_then_second_factor(
    admin_env: Env, clean: Cluster
) -> None:
    admin, _, _, _ = admin_env
    with pytest.raises(AdminError) as system_scope:
        admin.add_destination(
            "ops", "svc.example.test", 443, cidrs=["10.1.0.0/16"], proof="fresh-totp-123"
        )
    assert system_scope.value.code == "internal-needs-organisation-scope"
    with pytest.raises(AdminError) as no_factor:
        admin.add_destination(
            "ops", "svc.example.test", 443, scope="organisation", cidrs=["10.1.0.0/16"]
        )
    assert no_factor.value.code == "internal-needs-second-factor"
    with pytest.raises(AdminError) as stale:
        admin.add_destination(
            "ops",
            "svc.example.test",
            443,
            scope="organisation",
            cidrs=["10.1.0.0/16"],
            proof="old-totp-000",
        )
    assert stale.value.code == "internal-needs-second-factor"

    dest_id = admin.add_destination(
        "ops",
        "svc.example.test",
        443,
        scope="organisation",
        cidrs=["10.1.0.0/16"],
        proof="fresh-totp-123",
    )
    assert admin.destination(dest_id).cidrs == ("10.1.0.0/16",)
    events = [e for e, _ in _audit_events(clean)]
    assert events.count("destination-refused") == 3
    assert events[-2:] == ["destination-added", "destination-internal-authorised"]


def test_public_and_reserved_ranges_are_not_authorisable(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    for cidr in ("8.8.8.0/24", "192.88.99.0/24", "2001:20::/28"):
        with pytest.raises(AdminError) as err:
            admin.add_destination(
                "ops",
                "svc.example.test",
                443,
                scope="organisation",
                cidrs=[cidr],
                proof="fresh-totp-123",
            )
        assert err.value.code == "not-authorisable"


def test_missing_permission_is_refused_and_audited(admin_env: Env, clean: Cluster) -> None:
    admin, _, _, _ = admin_env
    with pytest.raises(AdminError) as err:
        admin.add_destination("reader", "svc.example.test", 443)
    assert err.value.code == "not-permitted"
    assert ("destination-refused", "reader") in _audit_events(clean)


def test_stale_version_is_refused_and_change_bumps_version(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    with pytest.raises(AdminError) as stale:
        admin.change_destination("ops", dest_id, expected_version=7, enabled=False)
    assert stale.value.code == "stale-version"
    assert admin.change_destination("ops", dest_id, expected_version=1, enabled=False) == 2
    assert admin.destination(dest_id).enabled is False


def test_remove_disables_and_keeps_the_row(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    admin.remove_destination("ops", dest_id, expected_version=1)
    dest = admin.destination(dest_id)
    assert dest.enabled is False and dest.version == 2


def test_credential_reference_is_bound_to_one_connector_and_destination(
    admin_env: Env, clean: Cluster
) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    other_id = admin.add_destination("ops", "svc.example.test", 8443)
    admin.bind_credential(
        "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
    )
    assert admin.may_attach("feed-a", "svc.example.test", 443, "cred:feed-a/api-token")
    assert not admin.may_attach("feed-b", "svc.example.test", 443, "cred:feed-a/api-token")
    assert not admin.may_attach("feed-a", "svc.example.test", 8443, "cred:feed-a/api-token")
    assert other_id != dest_id
    # a settings change elsewhere never redirects the binding
    admin.change_destination("ops", dest_id, expected_version=1, enabled=True)
    assert admin.may_attach("feed-a", "svc.example.test", 443, "cred:feed-a/api-token")
    assert ("credential-bound", "ops") in _audit_events(clean)


def test_disabled_destination_refuses_the_binding(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    admin.bind_credential("ops", "feed-a", "api-token", dest_id, "X-Api-Key", "cred:feed-a/key-1")
    admin.remove_destination("ops", dest_id, expected_version=1)
    assert not admin.may_attach("feed-a", "svc.example.test", 443, "cred:feed-a/key-1")


def test_binding_refuses_header_reference_and_duplicates(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    with pytest.raises(AdminError) as header:
        admin.bind_credential(
            "ops", "feed-a", "api-token", dest_id, "Cookie", "cred:feed-a/api-token"
        )
    assert header.value.code == "header-not-allowed"
    with pytest.raises(AdminError) as ref:
        admin.bind_credential(
            "ops", "feed-a", "api-token", dest_id, "Authorization", f"cred:{CANARY}"
        )
    assert ref.value.code == "invalid-reference"
    admin.bind_credential(
        "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
    )
    with pytest.raises(AdminError) as dup:
        admin.bind_credential(
            "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token-2"
        )
    assert dup.value.code == "already-bound"


def test_health_keeps_the_time_of_last_success(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    ok = admin.record_health("feed-a", "available", "", T0)
    assert ok.last_success == T0 and ok.reason == ""
    down = admin.record_health(
        "feed-a", "unavailable", "unavailable:timeout", T0 + timedelta(minutes=5)
    )
    assert down.status == "unavailable" and down.reason == "unavailable:timeout"
    assert down.last_success == T0
    back = admin.record_health("feed-a", "available", "", T0 + timedelta(minutes=9))
    assert back.last_success == T0 + timedelta(minutes=9) and back.reason == ""


def test_health_refuses_an_open_reason_and_an_unknown_status(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    with pytest.raises(AdminError) as status:
        admin.record_health("feed-a", "broken", "", T0)
    assert status.value.code == "invalid-status"
    with pytest.raises(AdminError) as reason:
        admin.record_health("feed-a", "unavailable", f"https://svc.example.test/{CANARY}", T0)
    assert reason.value.code == "invalid-reason"
    with pytest.raises(AdminError) as connector:
        admin.record_health("Feed_A", "available", "", T0)
    assert connector.value.code == "invalid-connector"


def test_one_job_summary_event_with_counts(admin_env: Env, clean: Cluster) -> None:
    admin, _, _, _ = admin_env
    admin.record_job_summary("ops", "feed-a", "cred:feed-a/api-token", used=12, refused=1)
    with clean.superuser() as db:
        rows = db.execute(
            "SELECT detail->>'used', detail->>'refused' FROM outbound_audit_event"
            " WHERE event = 'credential-job-summary'"
        ).fetchall()
    assert rows == [("12", "1")]


def test_runtime_role_cannot_edit_or_delete_audit_or_change_schema(
    admin_env: Env, clean: Cluster
) -> None:
    admin, conn, _, _ = admin_env
    admin.add_destination("ops", "svc.example.test", 443)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE outbound_audit_event SET actor = 'nobody'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("DELETE FROM outbound_audit_event")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("CREATE TABLE should_not_exist (id int)")


def test_no_table_holds_a_value_column(clean: Cluster) -> None:
    """Only the sealed table holds ciphertext (DEC-097); no table holds a plain value."""
    with clean.superuser() as db:
        columns = db.execute(
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE table_schema = 'aegis' AND table_name LIKE 'outbound_%'"
        ).fetchall()
    plain = {name for _, name in columns if name in {"value", "secret", "token", "password"}}
    assert not plain
    sealed = {table for table, name in columns if name == "ciphertext"}
    assert sealed == {"outbound_credential_value"}
    assert APP_ROLE == "aegis_app"  # the runtime role is the one under test


EMBEDDED_RANGES = (
    "::ffff:127.0.0.1/128",
    "::ffff:169.254.169.254/128",
    "::ffff:10.0.0.0/104",
    "64:ff9b::7f00:1/128",
    "::7f00:1/128",
    "2002:7f00:1::/48",
)


def test_embedded_ipv4_forms_are_never_authorisable(admin_env: Env) -> None:
    """F-141: a mapped, translated or 6to4 form is judged by its inner address, and the
    ranges in those forms are refused whatever the inner address is."""
    admin, _, _, _ = admin_env
    for cidr in EMBEDDED_RANGES:
        with pytest.raises(AdminError) as err:
            admin.add_destination(
                "ops",
                "svc.example.test",
                443,
                scope="organisation",
                cidrs=[cidr],
                proof="fresh-totp-123",
            )
        assert err.value.code == "never-authorisable", cidr


def test_organisation_scope_needs_its_own_authority(clean: Cluster) -> None:
    """F-140: the scope argument alone authorises nothing; the permission port must grant it."""
    conn = clean.app()
    try:
        admin = Admin(
            conn,
            Permissions({("ops", "outbound.destinations.manage")}),
            SecondFactor(),
            AuditTable(),
            aegis_networks=[],
        )
        with pytest.raises(AdminError) as err:
            admin.add_destination(
                "ops",
                "svc.example.test",
                443,
                scope="organisation",
                cidrs=["10.1.0.0/16"],
                proof="fresh-totp-123",
            )
        assert err.value.code == "not-permitted"
        assert ("destination-refused", "ops") in _audit_events(clean)
        with clean.superuser() as db:
            assert db.execute("SELECT count(*) FROM outbound_destination").fetchone() == (0,)
    finally:
        conn.close()


def test_database_refuses_an_embedded_range_even_for_the_runtime_role(
    admin_env: Env,
) -> None:
    admin, conn, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "UPDATE outbound_destination SET authorised_cidrs = '{::ffff:127.0.0.1/128}'::cidr[]"
            " WHERE id = %s",
            (dest_id,),
        )
    assert admin.destination(dest_id).cidrs == ()


def test_runtime_role_cannot_move_a_binding_or_rename_a_host(admin_env: Env) -> None:
    admin, conn, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    other_id = admin.add_destination("ops", "other.example.test", 443)
    binding = admin.bind_credential(
        "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(
            "UPDATE outbound_credential_binding SET destination_id = %s WHERE id = %s",
            (other_id, binding),
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(
            "UPDATE outbound_destination SET host = 'renamed.example.test' WHERE id = %s",
            (dest_id,),
        )
    assert admin.may_attach("feed-a", "svc.example.test", 443, "cred:feed-a/api-token")


def test_revocation_is_final(admin_env: Env, clean: Cluster) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    binding = admin.bind_credential(
        "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
    )
    admin.revoke_binding("ops", binding)
    assert not admin.may_attach("feed-a", "svc.example.test", 443, "cred:feed-a/api-token")
    with pytest.raises(AdminError) as again:
        admin.revoke_binding("ops", binding)
    assert again.value.code == "already-revoked"
    with clean.superuser() as db, pytest.raises(psycopg.errors.CheckViolation):
        db.execute(
            "UPDATE outbound_credential_binding SET revoked = false WHERE id = %s", (binding,)
        )
    assert ("credential-revoked", "ops") in _audit_events(clean)


def test_revoke_without_permission_is_refused_and_audited(admin_env: Env, clean: Cluster) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    binding = admin.bind_credential(
        "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
    )
    with pytest.raises(AdminError) as err:
        admin.revoke_binding("reader", binding)
    assert err.value.code == "not-permitted"
    assert ("credential-refused", "reader") in _audit_events(clean)


def test_a_reference_names_one_connector_only(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    with pytest.raises(AdminError) as err:
        admin.bind_credential(
            "ops", "feed-b", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
        )
    assert err.value.code == "invalid-reference"


def test_policy_snapshot_carries_the_revision_and_the_authorisations(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    before = admin.policy_snapshot().revision
    admin.add_destination("ops", "svc.example.test", 443)
    snap = admin.policy_snapshot()
    assert snap.revision == before + 1
    assert snap.allow == {"svc.example.test": frozenset({443})}
    assert snap.authorised == {}
    intranet = admin.add_destination(
        "ops",
        "intranet.example.test",
        443,
        scope="organisation",
        cidrs=["10.1.0.0/16"],
        proof="fresh-totp-123",
    )
    snap = admin.policy_snapshot()
    assert snap.authorised == {("intranet.example.test", 443): (network("10.1.0.0/16"),)}
    admin.change_destination("ops", intranet, expected_version=1, enabled=False)
    snap = admin.policy_snapshot()
    assert "intranet.example.test" not in snap.allow
    assert snap.revision == before + 3


def test_disabling_an_internal_destination_needs_no_second_factor(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination(
        "ops",
        "intranet.example.test",
        443,
        scope="organisation",
        cidrs=["10.1.0.0/16"],
        proof="fresh-totp-123",
    )
    admin.change_destination("ops", dest_id, expected_version=1, enabled=False)
    assert admin.destination(dest_id).enabled is False
    with pytest.raises(AdminError) as factor:
        admin.change_destination("ops", dest_id, expected_version=2, cidrs=["10.2.0.0/16"])
    assert factor.value.code == "internal-needs-second-factor"


def test_malformed_input_and_clashes_map_to_closed_codes(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    with pytest.raises(AdminError) as host:
        admin.add_destination("ops", "bad host!", 443)
    assert host.value.code == "invalid-destination"
    with pytest.raises(AdminError) as port:
        admin.add_destination("ops", "svc.example.test", 0)
    assert port.value.code == "invalid-destination"
    admin.add_destination("ops", "svc.example.test", 443)
    with pytest.raises(AdminError) as clash:
        admin.add_destination("ops", "svc.example.test", 443)
    assert clash.value.code == "already-exists"


def test_aegis_networks_are_a_required_argument(clean: Cluster) -> None:
    conn = clean.app()
    try:
        with pytest.raises(TypeError):
            Admin(conn, Permissions(), SecondFactor(), AuditTable())  # type: ignore[call-arg]
    finally:
        conn.close()


def _audit() -> AuditTable:
    return AuditTable()


def _net(text: str) -> IPNetwork:
    return network(text)


MANAGE = "outbound.destinations.manage"
AUTHORITY = "outbound.organisation.authority"
CREDS = "connector.credentials.manage"


def _actor_admin(clean: Cluster, rights: set[str]) -> tuple[Admin, psycopg.Connection]:
    conn = clean.app()
    perms = Permissions({("who", right) for right in rights})
    return Admin(conn, perms, SecondFactor(), AuditTable(), aegis_networks=[]), conn


def _internal_destination(clean: Cluster) -> int:
    """Created by an actor with every right, so the setup itself is authorised."""
    admin, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        return admin.add_destination(
            "who",
            "intranet.example.test",
            443,
            scope="organisation",
            cidrs=["10.1.0.0/16"],
            proof="fresh-totp-123",
        )
    finally:
        conn.close()


def test_add_needs_manage_and_organisation_authority(clean: Cluster) -> None:
    """An actor with exactly one right missing is refused for each authorising add."""
    for rights in ({MANAGE}, {AUTHORITY}):
        admin, conn = _actor_admin(clean, rights)
        try:
            with pytest.raises(AdminError) as err:
                admin.add_destination(
                    "who",
                    "intranet.example.test",
                    443,
                    scope="organisation",
                    cidrs=["10.1.0.0/16"],
                    proof="fresh-totp-123",
                )
            assert err.value.code == "not-permitted"
        finally:
            conn.close()


def test_change_of_organisation_cidrs_needs_authority(clean: Cluster) -> None:
    """F-140: a change of cidrs without a scope argument is still an authority change."""
    dest_id = _internal_destination(clean)
    admin, conn = _actor_admin(clean, {MANAGE})
    try:
        with pytest.raises(AdminError) as err:
            admin.change_destination("who", dest_id, expected_version=1, cidrs=["10.0.0.0/8"])
        assert err.value.code == "not-permitted"
    finally:
        conn.close()
    with clean.superuser() as db:
        row = db.execute(
            "SELECT authorised_cidrs::text[], version FROM outbound_destination WHERE id = %s",
            (dest_id,),
        ).fetchone()
    assert row == (["10.1.0.0/16"], 1)


def test_change_of_organisation_cidrs_needs_second_factor(clean: Cluster) -> None:
    dest_id = _internal_destination(clean)
    admin, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        with pytest.raises(AdminError) as err:
            admin.change_destination("who", dest_id, expected_version=1, cidrs=["10.2.0.0/16"])
        assert err.value.code == "internal-needs-second-factor"
    finally:
        conn.close()


def test_disable_needs_neither_authority_nor_factor(clean: Cluster) -> None:
    dest_id = _internal_destination(clean)
    admin, conn = _actor_admin(clean, {MANAGE})
    try:
        assert admin.change_destination("who", dest_id, expected_version=1, enabled=False) == 2
    finally:
        conn.close()


def test_enable_of_a_removed_internal_destination_needs_authority_and_factor(
    clean: Cluster,
) -> None:
    """F-152: re-enabling switches the internal range back on, so it is checked like an add."""
    dest_id = _internal_destination(clean)
    full, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        full.change_destination("who", dest_id, expected_version=1, enabled=False)
    finally:
        conn.close()
    manage_only, conn = _actor_admin(clean, {MANAGE})
    try:
        with pytest.raises(AdminError) as err:
            manage_only.change_destination("who", dest_id, expected_version=2, enabled=True)
        assert err.value.code == "not-permitted"
    finally:
        conn.close()
    no_factor, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        with pytest.raises(AdminError) as err:
            no_factor.change_destination("who", dest_id, expected_version=2, enabled=True)
        assert err.value.code == "internal-needs-second-factor"
    finally:
        conn.close()
    with clean.superuser() as db:
        assert db.execute(
            "SELECT enabled FROM outbound_destination WHERE id = %s", (dest_id,)
        ).fetchone() == (False,)
    full, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        full.change_destination(
            "who", dest_id, expected_version=2, enabled=True, proof="fresh-totp-123"
        )
        assert full.destination(dest_id).enabled is True
    finally:
        conn.close()


def test_a_range_applies_to_its_own_port_only(clean: Cluster) -> None:
    """F-156: a manager adds port 25 first; the administrator then authorises a range for 443.
    The range reaches port 443 only, in the snapshot and in the client policy, in either order."""
    manage_only, conn = _actor_admin(clean, {MANAGE})
    try:
        manage_only.add_destination("who", "intranet.example.test", 25)
        with pytest.raises(AdminError) as org:
            manage_only.add_destination("who", "intranet.example.test", 443, scope="organisation")
        assert org.value.code == "not-permitted"
    finally:
        conn.close()
    full, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        full.add_destination(
            "who",
            "intranet.example.test",
            443,
            scope="organisation",
            cidrs=["10.1.0.0/24"],
            proof="fresh-totp-123",
        )
        snap = full.policy_snapshot()
    finally:
        conn.close()
    assert snap.allow == {"intranet.example.test": frozenset({25, 443})}
    assert snap.authorised == {("intranet.example.test", 443): (network("10.1.0.0/24"),)}
    policy = Policy(allow=dict(snap.allow), authorised=dict(snap.authorised), ca_file="ca.pem")
    address = parse_address("10.1.0.5")
    assert policy.authorises("intranet.example.test", 443, address)
    assert not policy.authorises("intranet.example.test", 25, address)


def test_a_disabled_internal_range_is_absent_from_the_snapshot(clean: Cluster) -> None:
    dest_id = _internal_destination(clean)
    full, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        full.change_destination("who", dest_id, expected_version=1, enabled=False)
        assert full.policy_snapshot().authorised == {}
    finally:
        conn.close()


def test_reenable_writes_the_internal_authorised_event(clean: Cluster) -> None:
    """F-160: switching an internal range back on is an authorisation and is audited."""
    dest_id = _internal_destination(clean)
    full, conn = _actor_admin(clean, {MANAGE, AUTHORITY})
    try:
        full.change_destination("who", dest_id, expected_version=1, enabled=False)
        full.change_destination(
            "who", dest_id, expected_version=2, enabled=True, proof="fresh-totp-123"
        )
    finally:
        conn.close()
    with clean.superuser() as db:
        count = db.execute(
            "SELECT count(*) FROM outbound_audit_event"
            " WHERE event = 'destination-internal-authorised'"
        ).fetchone()
    assert count == (2,)


def test_host_literal_and_trailing_newline_are_refused(admin_env: Env) -> None:
    """F-154: an IP literal is not a host name; a newline is not part of a host name."""
    admin, _, _, _ = admin_env
    for host in ("127.0.0.1", "svc.example.test\n"):
        with pytest.raises(AdminError) as err:
            admin.add_destination("ops", host, 443)
        assert err.value.code == "invalid-destination", host


def test_a_refused_duplicate_is_audited_with_its_closed_code(
    admin_env: Env, clean: Cluster
) -> None:
    admin, _, _, _ = admin_env
    admin.add_destination("ops", "svc.example.test", 443)
    with pytest.raises(AdminError) as clash:
        admin.add_destination("ops", "svc.example.test", 443)
    assert clash.value.code == "already-exists"
    with clean.superuser() as db:
        assert db.execute(
            "SELECT detail->>'code' FROM outbound_audit_event"
            " WHERE event = 'destination-refused' ORDER BY id DESC LIMIT 1"
        ).fetchone() == ("already-exists",)


def test_a_revoked_binding_frees_its_reference_for_a_new_binding(admin_env: Env) -> None:
    admin, _, _, _ = admin_env
    dest_id = admin.add_destination("ops", "svc.example.test", 443)
    first = admin.bind_credential(
        "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
    )
    admin.revoke_binding("ops", first)
    admin.bind_credential(
        "ops", "feed-a", "api-token", dest_id, "Authorization", "cred:feed-a/api-token"
    )
    assert admin.may_attach("feed-a", "svc.example.test", 443, "cred:feed-a/api-token")
