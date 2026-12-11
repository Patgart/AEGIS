"""WP-008-02 evidence: processing of one intake (docs/api/REPORTS.md; AC-06, AC-07).

Real PostgreSQL with the runtime role. Synthetic fixtures only. World from
test_identity: Tenant A (admin alice), Tenant B (admin bob).
"""

from __future__ import annotations

import gzip
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.database import create_db_engine
from app.identity.service import set_tenant_context
from app.main import create_app
from app.reports.processing import Outcome, process_intake
from app.reports.schemas import ReportState
from tests.integration import test_identity
from tests.integration.test_identity import (
    World,
    audit_rows,
    login,
    settings_for,
    superuser,
    unsafe,
)

world = test_identity.world

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "reports"
RFC9990 = (FIXTURES / "rfc9990-example.com.xml").read_bytes()
RFC7489 = (FIXTURES / "rfc7489-example.com.xml").read_bytes()
FAILURE = (FIXTURES / "failure-report.eml").read_bytes()


def add_domain(world: World, tenant: uuid.UUID, name: str, *, verified: bool = True) -> None:
    with superuser(world.db) as c:
        c.execute(
            "INSERT INTO aegis.domains (id, tenant_id, name, display_name, status, verified_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (
                uuid.uuid4(),
                tenant,
                name,
                name,
                "verified" if verified else "pending",
                "2026-12-01T00:00:00Z" if verified else None,
            ),
        )


def app_for(world: World) -> TestClient:
    return TestClient(create_app(settings_for(world.db, report_intake_enabled=True)))


@pytest.fixture
def alice(world: World) -> Iterator[tuple[TestClient, str]]:
    with app_for(world) as client:
        yield client, login(client, "alice")


def submit(client: TestClient, csrf: str, tenant: uuid.UUID, body: bytes) -> uuid.UUID:
    r = client.post(
        f"/api/v1/tenants/{tenant}/reports",
        content=body,
        headers={**unsafe(csrf), "Content-Type": "application/gzip"},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def process(world: World, tenant: uuid.UUID, intake: uuid.UUID) -> Outcome | None:
    engine = create_db_engine(world.settings)
    try:
        with engine.connect() as conn, conn.begin():
            set_tenant_context(conn, tenant)
            return process_intake(conn, world.settings, intake)
    finally:
        engine.dispose()


def one(world: World, sql: str, *args: object) -> tuple[object, ...]:
    with superuser(world.db) as c:
        row = c.execute(sql, args).fetchone()
    assert row is not None
    return tuple(row)


def final_state(world: World, intake: uuid.UUID) -> tuple[object, ...]:
    return one(
        world,
        "SELECT i.state, i.state_reason, j.state, "
        "(SELECT count(*) FROM aegis.report_pending_payloads p WHERE p.intake_id = i.id) "
        "FROM aegis.report_intakes i JOIN aegis.report_jobs j ON j.intake_id = i.id "
        "WHERE i.id = %s",
        intake,
    )


@pytest.mark.parametrize(
    ("fixture", "records", "messages", "fmt"),
    [(RFC9990, 3, 130, "rfc9990"), (RFC7489, 2, 42, "rfc7489")],
    ids=["rfc9990", "rfc7489"],
)
def test_fixture_is_applied_with_exact_counts(
    world: World,
    alice: tuple[TestClient, str],
    fixture: bytes,
    records: int,
    messages: int,
    fmt: str,
) -> None:
    add_domain(world, world.tenant_a, "example.com")
    client, csrf = alice
    intake = submit(client, csrf, world.tenant_a, gzip.compress(fixture))
    assert process(world, world.tenant_a, intake) == Outcome(ReportState.APPLIED)
    assert final_state(world, intake) == ("applied", None, "done", 0)
    assert one(
        world,
        "SELECT r.format, r.record_count, r.message_count, "
        "(SELECT count(*) FROM aegis.aggregate_records x WHERE x.intake_id = r.intake_id), "
        "(SELECT sum(x.message_count) FROM aegis.aggregate_records x "
        "WHERE x.intake_id = r.intake_id), "
        "d.name FROM aegis.aggregate_reports r JOIN aegis.domains d ON d.id = r.domain_id "
        "WHERE r.intake_id = %s",
        intake,
    ) == (fmt, records, messages, records, messages, "example.com")
    assert client.get(f"/api/v1/tenants/{world.tenant_a}/reports/{intake}").json()["state"] == (
        "applied"
    )
    events = audit_rows(world, "report.processed")
    assert [(e[0], e[1], e[3], e[4]) for e in events] == [
        ("success", "system", world.tenant_a, {"outcome": "applied"})
    ]


def test_second_run_finds_nothing_to_do(world: World, alice: tuple[TestClient, str]) -> None:
    add_domain(world, world.tenant_a, "example.com")
    client, csrf = alice
    intake = submit(client, csrf, world.tenant_a, gzip.compress(RFC9990))
    assert process(world, world.tenant_a, intake) is not None
    assert process(world, world.tenant_a, intake) is None
    assert one(world, "SELECT count(*) FROM aegis.aggregate_records")[0] == 3


def test_unverified_or_pending_domain_never_reaches_analytics(
    world: World, alice: tuple[TestClient, str]
) -> None:
    add_domain(world, world.tenant_a, "example.com", verified=False)
    add_domain(world, world.tenant_b, "example.com")  # verified elsewhere does not count
    client, csrf = alice
    intake = submit(client, csrf, world.tenant_a, gzip.compress(RFC9990))
    assert process(world, world.tenant_a, intake) == Outcome(
        ReportState.UNVERIFIED_DOMAIN, "domain_not_verified"
    )
    assert final_state(world, intake) == ("unverified_domain", "domain_not_verified", "done", 0)
    assert one(world, "SELECT count(*) FROM aegis.aggregate_reports")[0] == 0
    assert one(world, "SELECT status FROM aegis.domains WHERE tenant_id = %s", world.tenant_a) == (
        "pending",
    )  # a report never authorizes a domain


def insert_pending(world: World, tenant: uuid.UUID, body: bytes) -> uuid.UUID:
    """A pending intake written directly, bypassing the intake screening."""
    intake = uuid.uuid4()
    with superuser(world.db) as c:
        c.execute(
            "INSERT INTO aegis.report_intakes (id, tenant_id, sha256, size_bytes, content_type) "
            "VALUES (%s, %s, sha256(%s), %s, 'application/gzip')",
            (intake, tenant, body, len(body)),
        )
        c.execute(
            "INSERT INTO aegis.report_pending_payloads (intake_id, tenant_id, body) "
            "VALUES (%s, %s, %s)",
            (intake, tenant, body),
        )
        c.execute(
            "INSERT INTO aegis.report_jobs (intake_id, tenant_id) VALUES (%s, %s)", (intake, tenant)
        )
    return intake


def test_failure_report_past_screening_is_still_quarantined(world: World) -> None:
    # Intake refuses failure reports before storage (test_reports.py); processing
    # keeps the same rule as a second line.
    intake = insert_pending(world, world.tenant_a, gzip.compress(FAILURE))
    assert process(world, world.tenant_a, intake) == Outcome(
        ReportState.QUARANTINED, "failure_report"
    )
    assert final_state(world, intake) == ("quarantined", "failure_report", "done", 0)


def test_unsafe_input_is_rejected_and_bytes_deleted(
    world: World, alice: tuple[TestClient, str]
) -> None:
    # Intake refuses this before storage (test_reports.py); processing is the second line.
    xxe = b'<?xml version="1.0"?><!DOCTYPE f [<!ENTITY x SYSTEM "file:///etc/passwd">]><f>&x;</f>'
    intake = insert_pending(world, world.tenant_a, gzip.compress(xxe))
    assert process(world, world.tenant_a, intake) == Outcome(ReportState.REJECTED, "unsafe_xml")
    assert final_state(world, intake) == ("rejected", "unsafe_xml", "done", 0)
    events = audit_rows(world, "report.processed")
    assert events[-1][4] == {"outcome": "rejected", "reason": "unsafe_xml"}


def test_same_identity_with_different_bytes_is_quarantined(
    world: World, alice: tuple[TestClient, str]
) -> None:
    add_domain(world, world.tenant_a, "example.com")
    client, csrf = alice
    first = submit(client, csrf, world.tenant_a, gzip.compress(RFC9990))
    changed = RFC9990.replace(b"<count>120</count>", b"<count>121</count>")
    second = submit(client, csrf, world.tenant_a, gzip.compress(changed))
    assert process(world, world.tenant_a, first) == Outcome(ReportState.APPLIED)
    assert process(world, world.tenant_a, second) == Outcome(
        ReportState.QUARANTINED, "identity_conflict"
    )
    assert final_state(world, second) == ("quarantined", "identity_conflict", "done", 0)
    assert one(world, "SELECT sum(message_count) FROM aegis.aggregate_records")[0] == 130


def test_same_report_id_in_another_period_is_a_distinct_report(
    world: World, alice: tuple[TestClient, str]
) -> None:
    add_domain(world, world.tenant_a, "example.com")
    client, csrf = alice
    first = submit(client, csrf, world.tenant_a, gzip.compress(RFC9990))
    next_day = RFC9990.replace(b"<begin>1796947200</begin>", b"<begin>1797033600</begin>")
    next_day = next_day.replace(b"<end>1797033599</end>", b"<end>1797119999</end>")
    second = submit(client, csrf, world.tenant_a, gzip.compress(next_day))
    assert process(world, world.tenant_a, first) == Outcome(ReportState.APPLIED)
    assert process(world, world.tenant_a, second) == Outcome(ReportState.APPLIED)
    assert one(world, "SELECT count(*), sum(message_count) FROM aegis.aggregate_reports") == (
        2,
        260,
    )


@pytest.mark.parametrize(
    "change",
    [
        (b"<begin>1796947200</begin>", b"<begin>253402300800</begin>"),
        (b"<end>1797033599</end>", b"<end>99999999999999</end>"),
    ],
    ids=["begin-beyond-9999", "end-beyond-9999"],
)
def test_timestamps_beyond_storage_are_rejected_without_rows(
    world: World, alice: tuple[TestClient, str], change: tuple[bytes, bytes]
) -> None:
    add_domain(world, world.tenant_a, "example.com")
    intake = insert_pending(world, world.tenant_a, gzip.compress(RFC9990.replace(*change)))
    assert process(world, world.tenant_a, intake) == Outcome(ReportState.REJECTED, "invalid_report")
    assert final_state(world, intake) == ("rejected", "invalid_report", "done", 0)
    assert one(world, "SELECT count(*) FROM aegis.aggregate_reports")[0] == 0


def test_message_total_beyond_storage_is_rejected_without_rows(
    world: World, alice: tuple[TestClient, str]
) -> None:
    add_domain(world, world.tenant_a, "example.com")
    start = RFC7489.index(b"<record>")
    end = RFC7489.index(b"</record>") + len(b"</record>")
    big = RFC7489[start:end].replace(b"<count>40</count>", b"<count>9007199254740991</count>")
    doc = RFC7489[:start] + big * 1025 + RFC7489[RFC7489.rindex(b"</feedback>") :]
    intake = insert_pending(world, world.tenant_a, gzip.compress(doc))
    assert process(world, world.tenant_a, intake) == Outcome(ReportState.REJECTED, "invalid_report")
    assert one(world, "SELECT count(*) FROM aegis.aggregate_records")[0] == 0


def test_each_tenant_counts_its_own_copy(world: World) -> None:
    add_domain(world, world.tenant_a, "example.com")
    add_domain(world, world.tenant_b, "example.com")
    with app_for(world) as a, app_for(world) as b:
        ia = submit(a, login(a, "alice"), world.tenant_a, gzip.compress(RFC9990))
        ib = submit(b, login(b, "bob"), world.tenant_b, gzip.compress(RFC9990))
    assert process(world, world.tenant_a, ia) == Outcome(ReportState.APPLIED)
    assert process(world, world.tenant_b, ib) == Outcome(ReportState.APPLIED)
    rows = one(
        world,
        "SELECT count(DISTINCT tenant_id), sum(message_count) FROM aegis.aggregate_records",
    )
    assert rows == (2, 260)
    # Tenant B's context cannot process or see tenant A's intake.
    assert process(world, world.tenant_b, ia) is None


def test_normalized_tables_force_row_level_security(world: World) -> None:
    assert [
        one(
            world,
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relnamespace = 'aegis'::regnamespace AND relname = %s",
            name,
        )
        for name in ("aggregate_reports", "aggregate_records")
    ] == [(True, True), (True, True)]
