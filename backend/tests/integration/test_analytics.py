"""WP-009-01 evidence: analytics API (docs/api/WP009_CONSUMER_CONTRACT.md §3-§5, AC-08).

Real PostgreSQL with the runtime role. Synthetic fixtures and synthetic rows only.
World from test_identity: Tenant A (admin alice, viewer carol), Tenant B (admin bob,
admin carol); dave has no membership.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import uuid
from collections.abc import Iterator
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.integration import test_identity
from tests.integration.test_identity import World, login, settings_for, superuser
from tests.integration.test_report_processing import RFC7489, RFC9990, process, submit

world = test_identity.world

DAY = {"from": "2026-12-11", "to": "2026-12-11"}
MAX_SAFE = 2**53 - 1


def add_domain(world: World, tenant: uuid.UUID, name: str, *, verified: bool = True) -> uuid.UUID:
    domain = uuid.uuid4()
    with superuser(world.db) as c:
        c.execute(
            "INSERT INTO aegis.domains (id, tenant_id, name, display_name, status, verified_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (
                domain,
                tenant,
                name,
                name,
                "verified" if verified else "pending",
                "2026-12-01T00:00:00Z" if verified else None,
            ),
        )
    return domain


def insert_report(
    world: World,
    tenant: uuid.UUID,
    domain: uuid.UUID,
    begin_at: str,
    records: list[tuple[str, int, str, str, str]],
    *,
    org: str = "synthetic.example",
) -> uuid.UUID:
    """Insert an applied synthetic report: records are (ip, count, disposition, dkim, spf)."""
    intake = uuid.uuid4()
    begin = datetime.fromisoformat(begin_at)
    with superuser(world.db) as c:
        c.execute(
            "INSERT INTO aegis.report_intakes (id, tenant_id, sha256, size_bytes, content_type, "
            "state) VALUES (%s, %s, %s, 1, 'application/xml', 'applied')",
            (intake, tenant, hashlib.sha256(intake.bytes).digest()),
        )
        c.execute(
            "INSERT INTO aegis.aggregate_reports (intake_id, tenant_id, domain_id, format, "
            "org_name, org_key, report_id, email, begin_at, end_at, policy, record_count, "
            "message_count) VALUES (%s, %s, %s, 'rfc9990', %s, %s, %s, 'r@example.net', "
            "%s, %s, %s, %s, %s)",
            (
                intake,
                tenant,
                domain,
                org,
                org,
                str(intake),
                begin,
                begin,
                json.dumps({"domain": "example.com", "p": "reject"}),
                len(records),
                sum(r[1] for r in records),
            ),
        )
        for ip, count, disposition, dkim, spf in records:
            c.execute(
                "INSERT INTO aegis.aggregate_records (tenant_id, intake_id, domain_id, "
                "source_ip, message_count, disposition, dkim_aligned, spf_aligned, header_from) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'example.com')",
                (tenant, intake, domain, ip, count, disposition, dkim, spf),
            )
    return intake


def client_for(world: World) -> TestClient:
    return TestClient(create_app(settings_for(world.db, report_intake_enabled=True)))


@pytest.fixture
def alice(world: World) -> Iterator[tuple[TestClient, str]]:
    with client_for(world) as client:
        yield client, login(client, "alice")


def url(tenant: uuid.UUID, path: str) -> str:
    return f"/api/v1/tenants/{tenant}/analytics/{path}"


def get(client: TestClient, tenant: uuid.UUID, path: str, **params: object) -> dict[str, object]:
    r = client.get(url(tenant, path), params=params)
    assert r.status_code == 200, r.text
    body: dict[str, object] = r.json()
    return body


def apply_fixtures(world: World, client: TestClient, csrf: str, tenant: uuid.UUID) -> None:
    for fixture in (RFC9990, RFC7489):
        intake = submit(client, csrf, tenant, gzip.compress(fixture))
        assert process(world, tenant, intake) is not None


def test_fixture_totals_are_exact(world: World, alice: tuple[TestClient, str]) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    client, csrf = alice
    apply_fixtures(world, client, csrf, world.tenant_a)
    body = get(client, world.tenant_a, "summary", domain_id=domain, **DAY)
    assert body == {
        "domain_id": str(domain),
        "from": "2026-12-11",
        "to": "2026-12-11",
        "reports": 2,
        "messages": "172",
        "dmarc_pass": "160",
        "dmarc_fail": "12",
        "dkim_aligned_pass": body["dkim_aligned_pass"],
        "dkim_aligned_fail": body["dkim_aligned_fail"],
        "spf_aligned_pass": body["spf_aligned_pass"],
        "spf_aligned_fail": body["spf_aligned_fail"],
        "disposition": {"none": "42", "pass": "120", "quarantine": "7", "reject": "3"},
    }
    for kind in ("dkim", "spf"):
        p, f = body[f"{kind}_aligned_pass"], body[f"{kind}_aligned_fail"]
        assert isinstance(p, str) and isinstance(f, str) and int(p) + int(f) == 172

    sources = get(client, world.tenant_a, "sources", domain_id=domain, **DAY)
    items = sources["items"]
    assert isinstance(items, list)
    assert [(s["source_ip"], s["messages"], s["dmarc_pass"], s["dmarc_fail"]) for s in items] == [
        ("192.0.2.10", "160", "160", "0"),
        ("2001:db8::25", "7", "0", "7"),
        ("198.51.100.77", "3", "0", "3"),
        ("203.0.113.5", "2", "0", "2"),
    ]
    assert sources["next_cursor"] is None
    assert items[0]["reports"] == 2
    assert items[0]["reporting_orgs"] == ["legacy-receiver.example", "receiver.example"]

    records = get(client, world.tenant_a, "sources/192.0.2.10/records", domain_id=domain, **DAY)
    rows = records["items"]
    assert isinstance(rows, list)
    assert records["source_ip"] == "192.0.2.10"
    assert sum(int(r["messages"]) for r in rows) == 160
    assert {r["org_name"] for r in rows} == {"legacy-receiver.example", "receiver.example"}
    for row in rows:
        detail = client.get(f"/api/v1/tenants/{world.tenant_a}/reports/{row['report']}")
        assert detail.status_code == 200 and detail.json()["state"] == "applied"


def test_unverified_domain_and_foreign_ids_are_not_found(
    world: World, alice: tuple[TestClient, str]
) -> None:
    pending = add_domain(world, world.tenant_a, "pending.example", verified=False)
    foreign = add_domain(world, world.tenant_b, "example.com")
    insert_report(
        world,
        world.tenant_b,
        foreign,
        "2026-12-11T00:00:00+00:00",
        [
            ("192.0.2.10", 5, "none", "pass", "pass"),
        ],
    )
    client, _ = alice
    for domain in (pending, foreign, uuid.uuid4()):
        for path in ("summary", "sources", "sources/192.0.2.10/records"):
            r = client.get(url(world.tenant_a, path), params={"domain_id": domain, **DAY})
            assert r.status_code == 404, (path, r.text)
            assert r.json()["error"]["code"] == "not_found"
    # Tenant B's own domain id through tenant B's URL: alice is not a member.
    r = client.get(url(world.tenant_b, "summary"), params={"domain_id": foreign, **DAY})
    assert r.status_code == 404
    r = client.get(url(uuid.uuid4(), "summary"), params={"domain_id": foreign, **DAY})
    assert r.status_code == 404


def test_tenants_see_only_their_own_copies(world: World) -> None:
    a = add_domain(world, world.tenant_a, "example.com")
    b = add_domain(world, world.tenant_b, "example.com")
    with client_for(world) as alice, client_for(world) as bob:
        apply_fixtures(world, alice, login(alice, "alice"), world.tenant_a)
        bob_csrf = login(bob, "bob")
        intake = submit(bob, bob_csrf, world.tenant_b, gzip.compress(RFC7489))
        assert process(world, world.tenant_b, intake) is not None
        assert get(alice, world.tenant_a, "summary", domain_id=a, **DAY)["messages"] == "172"
        assert get(bob, world.tenant_b, "summary", domain_id=b, **DAY)["messages"] == "42"


def test_counts_above_the_javascript_safe_integer_are_exact(
    world: World, alice: tuple[TestClient, str]
) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    big = [("192.0.2.1", MAX_SAFE, "reject", "fail", "fail")] * 3
    insert_report(world, world.tenant_a, domain, "2026-12-11T06:00:00+00:00", big)
    insert_report(
        world,
        world.tenant_a,
        domain,
        "2026-12-11T07:00:00+00:00",
        [
            ("192.0.2.1", MAX_SAFE, "none", "pass", "fail"),
            ("192.0.2.2", MAX_SAFE, "none", "fail", "pass"),
        ],
    )
    client, _ = alice
    body = get(client, world.tenant_a, "summary", domain_id=domain, **DAY)
    assert body["messages"] == str(5 * MAX_SAFE) == "45035996273704955"
    assert body["dmarc_fail"] == str(3 * MAX_SAFE)
    assert body["dmarc_pass"] == str(2 * MAX_SAFE)
    assert body["disposition"] == {
        "none": str(2 * MAX_SAFE),
        "pass": "0",
        "quarantine": "0",
        "reject": str(3 * MAX_SAFE),
    }
    items = get(client, world.tenant_a, "sources", domain_id=domain, **DAY)["items"]
    assert isinstance(items, list)
    assert [(s["source_ip"], s["messages"]) for s in items] == [
        ("192.0.2.1", str(4 * MAX_SAFE)),
        ("192.0.2.2", str(MAX_SAFE)),
    ]
    # The raw JSON carries the digits as strings, never as numbers a browser would round.
    raw = client.get(url(world.tenant_a, "summary"), params={"domain_id": domain, **DAY}).text
    assert '"messages":"45035996273704955"' in raw


def test_utc_day_boundaries_use_begin_at_only(world: World, alice: tuple[TestClient, str]) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    for begin, count in [
        ("2026-12-10T23:59:59.999999+00:00", 1),
        ("2026-12-11T00:00:00+00:00", 10),
        ("2026-12-12T23:59:59.999999+00:00", 100),
        ("2026-12-13T00:00:00+00:00", 1000),
        # 01:00 at +02:00 is still 2026-12-10 in UTC.
        ("2026-12-11T01:00:00+02:00", 10000),
    ]:
        insert_report(
            world,
            world.tenant_a,
            domain,
            begin,
            [
                ("192.0.2.1", count, "none", "pass", "pass"),
            ],
        )
    client, _ = alice

    def total(first: str, last: str) -> object:
        params = {"domain_id": domain, "from": first, "to": last}
        return get(client, world.tenant_a, "summary", **params)["messages"]

    assert total("2026-12-11", "2026-12-12") == "110"
    assert total("2026-12-11", "2026-12-11") == "10"
    assert total("2026-12-10", "2026-12-10") == "10001"
    assert total("2026-12-13", "2026-12-13") == "1000"
    assert total("2027-01-01", "2027-01-01") == "0"
    assert total("2026-01-01", "2026-12-31") == "11111"  # 365 days


@pytest.mark.parametrize(
    ("first", "last"),
    [("2026-12-12", "2026-12-11"), ("2026-01-01", "2027-01-02"), ("2026-12-11", "not-a-date")],
    ids=["to-before-from", "367-days", "bad-date"],
)
def test_invalid_ranges_are_rejected(
    world: World, alice: tuple[TestClient, str], first: str, last: str
) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    client, _ = alice
    r = client.get(
        url(world.tenant_a, "summary"), params={"domain_id": domain, "from": first, "to": last}
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_input"


def test_366_day_range_is_accepted(world: World, alice: tuple[TestClient, str]) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    client, _ = alice
    params = {"domain_id": domain, "from": "2024-01-01", "to": "2024-12-31"}  # leap year
    assert get(client, world.tenant_a, "summary", **params)["messages"] == "0"


def test_sources_paginate_in_stable_order(world: World, alice: tuple[TestClient, str]) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    # Ties on messages are ordered by IP in inet order (IPv4 before IPv6, numeric).
    insert_report(
        world,
        world.tenant_a,
        domain,
        "2026-12-11T00:00:00+00:00",
        [
            ("192.0.2.100", 5, "none", "pass", "pass"),
            ("192.0.2.9", 5, "none", "pass", "pass"),
            ("2001:db8::1", 5, "none", "fail", "fail"),
            ("198.51.100.1", 50, "none", "pass", "pass"),
            ("203.0.113.1", 1, "none", "pass", "pass"),
        ],
    )
    client, _ = alice
    seen: list[str] = []
    cursor: object = None
    pages = 0
    while True:
        params: dict[str, object] = {"domain_id": domain, "limit": 2, **DAY}
        if cursor:
            params["cursor"] = cursor
        page = get(client, world.tenant_a, "sources", **params)
        items = page["items"]
        assert isinstance(items, list)
        seen += [s["source_ip"] for s in items]
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert pages == 3
    assert seen == ["198.51.100.1", "192.0.2.9", "192.0.2.100", "2001:db8::1", "203.0.113.1"]


def test_records_paginate_newest_first(world: World, alice: tuple[TestClient, str]) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    for hour in range(3):
        insert_report(
            world,
            world.tenant_a,
            domain,
            f"2026-12-11T0{hour}:00:00+00:00",
            [
                ("2001:db8::25", hour + 1, "quarantine", "fail", "fail"),
                ("2001:db8::25", 10 * (hour + 1), "quarantine", "fail", "fail"),
            ],
        )
    client, _ = alice
    seen: list[tuple[str, str]] = []
    cursor: object = None
    while True:
        params: dict[str, object] = {"domain_id": domain, "limit": 4, **DAY}
        if cursor:
            params["cursor"] = cursor
        # The path accepts any valid spelling of the address and normalizes it.
        page = get(client, world.tenant_a, "sources/2001:0db8:0::25/records", **params)
        assert page["source_ip"] == "2001:db8::25"
        items = page["items"]
        assert isinstance(items, list)
        seen += [(r["begin_at"], r["messages"]) for r in items]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert [m for _, m in seen] == ["30", "3", "20", "2", "10", "1"]
    assert [b[:13] for b, _ in seen] == ["2026-12-11T02"] * 2 + ["2026-12-11T01"] * 2 + [
        "2026-12-11T00"
    ] * 2


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("sources", {"cursor": "not-base64!"}),
        ("sources", {"cursor": "MTIz"}),  # "123": wrong shape
        ("sources", {"limit": 0}),
        ("sources", {"limit": 201}),
        ("sources/not-an-ip/records", {}),
        ("sources/192.0.2.10/records", {"cursor": "eHx5"}),  # "x|y"
    ],
)
def test_bad_cursor_limit_and_ip_are_invalid_input(
    world: World, alice: tuple[TestClient, str], path: str, params: dict[str, object]
) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    client, _ = alice
    r = client.get(url(world.tenant_a, path), params={"domain_id": domain, **DAY, **params})
    assert r.status_code == 422, r.text


def test_viewer_reads_and_non_member_is_not_found(world: World) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    insert_report(
        world,
        world.tenant_a,
        domain,
        "2026-12-11T00:00:00+00:00",
        [
            ("192.0.2.10", 3, "none", "pass", "pass"),
        ],
    )
    with client_for(world) as carol, client_for(world) as dave:
        login(carol, "carol")
        assert get(carol, world.tenant_a, "summary", domain_id=domain, **DAY)["messages"] == "3"
        login(dave, "dave")
        r = dave.get(url(world.tenant_a, "summary"), params={"domain_id": domain, **DAY})
        assert r.status_code == 404
    with client_for(world) as anonymous:
        r = anonymous.get(url(world.tenant_a, "summary"), params={"domain_id": domain, **DAY})
        assert r.status_code == 401


def test_routes_are_absent_without_report_intake(world: World) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    with TestClient(create_app(settings_for(world.db))) as client:
        login(client, "alice")
        r = client.get(url(world.tenant_a, "summary"), params={"domain_id": domain, **DAY})
        assert r.status_code == 404
        paths = client.app.openapi()["paths"]  # type: ignore[attr-defined]
        assert not any("/analytics" in p for p in paths)


def test_last_representable_day_is_counted_without_overflow(
    world: World, alice: tuple[TestClient, str]
) -> None:
    """PO-031: 9999-12-31 is valid for reports and queries; its next day is not a Python date."""
    domain = add_domain(world, world.tenant_a, "example.com")
    insert_report(
        world,
        world.tenant_a,
        domain,
        "9999-12-31T23:59:59+00:00",
        [
            ("192.0.2.1", 7, "none", "pass", "pass"),
        ],
    )
    client, _ = alice
    last = {"domain_id": domain, "from": "9999-12-31", "to": "9999-12-31"}
    assert get(client, world.tenant_a, "summary", **last)["messages"] == "7"
    sources = get(client, world.tenant_a, "sources", **last)["items"]
    assert isinstance(sources, list) and [s["messages"] for s in sources] == ["7"]
    records = get(client, world.tenant_a, "sources/192.0.2.1/records", **last)["items"]
    assert isinstance(records, list)
    assert [r["begin_at"] for r in records] == ["9999-12-31T23:59:59Z"]
    first = {"domain_id": domain, "from": "0001-01-01", "to": "0001-01-01"}
    assert get(client, world.tenant_a, "summary", **first)["messages"] == "0"


def _cursor(*parts: str) -> str:
    return base64.urlsafe_b64encode("|".join(parts).encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "cursor",
    [
        _cursor("2026-12-11T00:00:00+00:00", str(2**63)),  # above bigint
        _cursor("2026-12-11T00:00:00+00:00", "9" * 30),
        _cursor("2026-12-11T00:00:00+00:00", "-1"),
        _cursor("2026-12-11T00:00:00", "1"),  # no offset: ambiguous
        _cursor("10000-01-01T00:00:00+00:00", "1"),
        _cursor("2026-13-01T00:00:00+00:00", "1"),
    ],
    ids=["id-over-bigint", "id-30-digits", "id-negative", "naive-time", "year-10000", "month-13"],
)
def test_out_of_range_record_cursors_are_invalid_input(
    world: World, alice: tuple[TestClient, str], cursor: str
) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    client, _ = alice
    r = client.get(
        url(world.tenant_a, "sources/192.0.2.10/records"),
        params={"domain_id": domain, **DAY, "cursor": cursor},
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "invalid_input"


def test_largest_valid_record_cursor_is_accepted(
    world: World, alice: tuple[TestClient, str]
) -> None:
    domain = add_domain(world, world.tenant_a, "example.com")
    client, _ = alice
    params = {
        "domain_id": domain,
        **DAY,
        "cursor": _cursor("9999-12-31T23:59:59+00:00", str(2**63 - 1)),
    }
    assert get(client, world.tenant_a, "sources/192.0.2.10/records", **params)["items"] == []
