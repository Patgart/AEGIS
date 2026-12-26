# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-093 proof on disposable PostgreSQL, as the runtime role aegis_app."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from outbound.policy import IPNetwork, network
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
            Permissions({("ops", "outbound.destinations.manage")}),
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
    with pytest.raises(psycopg.errors.CheckViolation):
        admin.record_health("feed-a", "unavailable", f"https://svc.example.test/{CANARY}", T0)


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
    with clean.superuser() as db:
        names = {
            r[0]
            for r in db.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public'"
                " AND table_name LIKE 'outbound_%'"
            ).fetchall()
        }
    assert not names & {"value", "secret", "token", "password", "ciphertext"}
    assert APP_ROLE == "aegis_app"  # the runtime role is the one under test


def _audit() -> AuditTable:
    return AuditTable()


def _net(text: str) -> IPNetwork:
    return network(text)
