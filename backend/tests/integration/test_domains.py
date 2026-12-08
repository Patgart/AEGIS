"""WP-004 evidence: domain inventory and TXT verification (AC-04, AC-02 cases).

Real PostgreSQL with the runtime role and the fake resolver (no network). World from
test_identity: Tenant A (admin alice, viewer carol), Tenant B (admins bob and carol).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.database import create_db_engine
from app.main import create_app
from tests.integration import test_identity
from tests.integration.test_identity import (
    ORIGIN,
    World,
    audit_rows,
    login,
    settings_for,
    superuser,
    unsafe,
)

# Reuse the identity world (two tenants, five accounts) as a fixture of this module.
world = test_identity.world


class Dns:
    """Edits the fake resolver's records file (re-read on every lookup)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records: dict[str, object] = {}
        self.save()

    def save(self) -> None:
        self.path.write_text(json.dumps(self.records), encoding="utf-8")

    def set(self, name: str, value: object) -> None:
        self.records[name] = value
        self.save()


@pytest.fixture
def dns(tmp_path: Path) -> Dns:
    return Dns(tmp_path / "dns.json")


def _client(world: World, dns: Dns, **overrides: object) -> TestClient:
    values: dict[str, object] = {"dns_resolver": "fake", "dns_fake_records_file": dns.path}
    values.update(overrides)
    settings = settings_for(world.db, **values)
    return TestClient(create_app(settings))


@pytest.fixture
def alice(world: World, dns: Dns) -> Iterator[tuple[TestClient, str]]:
    with _client(world, dns) as client:
        yield client, login(client, "alice")


def url(tenant: uuid.UUID, *rest: str) -> str:
    return "/".join([f"/api/v1/tenants/{tenant}/domains", *rest])


def create(client: TestClient, csrf: str, tenant: uuid.UUID, name: str) -> dict[str, object]:
    r = client.post(url(tenant), json={"name": name}, headers=unsafe(csrf))
    assert r.status_code == 201, r.text
    return dict(r.json())


def challenge(client: TestClient, csrf: str, tenant: uuid.UUID, domain: object) -> dict[str, str]:
    r = client.post(url(tenant, str(domain), "challenge"), headers=unsafe(csrf))
    assert r.status_code == 201, r.text
    return dict(r.json())


def verify(client: TestClient, csrf: str, tenant: uuid.UUID, domain: object):  # type: ignore[no-untyped-def]
    return client.post(url(tenant, str(domain), "verify"), headers=unsafe(csrf))


def status_of(world: World, domain: object) -> str:
    with superuser(world.db) as c:
        row = c.execute("SELECT status FROM aegis.domains WHERE id = %s", (domain,)).fetchone()
    assert row is not None
    return str(row[0])


# --- inventory -------------------------------------------------------------------------


def test_create_normalizes_and_lists_in_stable_order(world: World, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, " Bücher.Example. ")
    assert (d["name"], d["display_name"], d["status"]) == (
        "xn--bcher-kva.example",
        "bücher.example",
        "pending",
    )
    assert d["challenge_expires_at"] is None and d["verified_at"] is None
    create(client, csrf, world.tenant_a, "example.com")
    create(client, csrf, world.tenant_a, "mail.example.net")
    first = client.get(url(world.tenant_a), params={"limit": 2}).json()
    assert [x["name"] for x in first["items"]] == ["example.com", "mail.example.net"]
    rest = client.get(url(world.tenant_a), params={"cursor": first["next_cursor"]}).json()
    assert [x["name"] for x in rest["items"]] == ["xn--bcher-kva.example"]
    assert rest["next_cursor"] is None
    assert client.get(url(world.tenant_a, str(d["id"]))).json()["id"] == d["id"]
    assert [r[0] for r in audit_rows(world, "domain.created")] == ["success"] * 3


def test_duplicates_after_normalization_conflict_only_within_a_tenant(
    world: World,
    dns: Dns,
    alice,  # type: ignore[no-untyped-def]
) -> None:
    client, csrf = alice
    create(client, csrf, world.tenant_a, "example.com")
    r = client.post(url(world.tenant_a), json={"name": "EXAMPLE.com."}, headers=unsafe(csrf))
    assert r.status_code == 409 and r.json()["error"]["code"] == "domain_exists"
    with _client(world, dns) as bob:
        create(bob, login(bob, "bob"), world.tenant_b, "example.com")


@pytest.mark.parametrize("name", ["localhost", "1.2.3.4", "*.example.com", "a_b.example"])
def test_invalid_names_are_rejected(world: World, alice, name: str) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    r = client.post(url(world.tenant_a), json={"name": name}, headers=unsafe(csrf))
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_domain_name"


def test_name_length_boundary_through_the_api(world: World, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    longest = ".".join(["a" * 63, "b" * 63, "c" * 63]) + "." + "d" * 36 + ".example"
    assert len(longest) == 236
    create(client, csrf, world.tenant_a, longest)
    r = client.post(url(world.tenant_a), json={"name": "x" + longest}, headers=unsafe(csrf))
    assert r.status_code == 422


def test_viewer_reads_but_cannot_manage(world: World, dns: Dns, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    with _client(world, dns) as carol:
        c_csrf = login(carol, "carol")
        assert carol.get(url(world.tenant_a)).status_code == 200
        for r in (
            carol.post(url(world.tenant_a), json={"name": "x.example"}, headers=unsafe(c_csrf)),
            carol.post(url(world.tenant_a, str(d["id"]), "challenge"), headers=unsafe(c_csrf)),
            carol.post(url(world.tenant_a, str(d["id"]), "verify"), headers=unsafe(c_csrf)),
        ):
            assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


def test_mutations_require_csrf(world: World, alice) -> None:  # type: ignore[no-untyped-def]
    client, _ = alice
    r = client.post(url(world.tenant_a), json={"name": "x.example"}, headers={"Origin": ORIGIN})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"


# --- tenant isolation ------------------------------------------------------------------


def test_foreign_domain_ids_are_not_found(world: World, dns: Dns, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    with _client(world, dns) as bob:
        b_csrf = login(bob, "bob")
        for r in (
            bob.get(url(world.tenant_b, str(d["id"]))),
            bob.post(url(world.tenant_b, str(d["id"]), "challenge"), headers=unsafe(b_csrf)),
            bob.post(url(world.tenant_b, str(d["id"]), "verify"), headers=unsafe(b_csrf)),
            bob.get(url(world.tenant_a)),  # non-member tenant
        ):
            assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
        assert bob.get(url(world.tenant_b)).json()["items"] == []


def test_challenge_value_is_bound_to_tenant_and_domain(world: World, dns: Dns, alice) -> None:  # type: ignore[no-untyped-def]
    # Both tenants claim example.com. Tenant A's published value cannot verify B's claim.
    client, csrf = alice
    a = create(client, csrf, world.tenant_a, "example.com")
    a_value = challenge(client, csrf, world.tenant_a, a["id"])["record_value"]
    with _client(world, dns) as bob:
        b_csrf = login(bob, "bob")
        b = create(bob, b_csrf, world.tenant_b, "example.com")
        challenge(bob, b_csrf, world.tenant_b, b["id"])
        dns.set("_aegis-challenge.example.com", [a_value])
        assert verify(bob, b_csrf, world.tenant_b, b["id"]).json()["outcome"] == "mismatch"
        assert status_of(world, b["id"]) == "pending"
    assert verify(client, csrf, world.tenant_a, a["id"]).json()["outcome"] == "verified"


def test_rls_hides_other_tenants_domains_from_the_runtime_role(world: World, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    create(client, csrf, world.tenant_a, "example.com")
    engine = create_db_engine(world.settings)
    try:
        with engine.connect() as conn, conn.begin():
            assert conn.execute(text("SELECT count(*) FROM domains")).scalar_one() == 0
            conn.execute(
                text("SELECT set_config('aegis.tenant_id', :t, true)"), {"t": str(world.tenant_b)}
            )
            assert conn.execute(text("SELECT count(*) FROM domains")).scalar_one() == 0
            assert conn.execute(text("SELECT count(*) FROM domain_challenges")).scalar_one() == 0
    finally:
        engine.dispose()


# --- verification (AC-04) -------------------------------------------------------------


def test_exact_value_verifies_once(world: World, dns: Dns, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "Bücher.example")
    ch = challenge(client, csrf, world.tenant_a, d["id"])
    assert ch["record_name"] == "_aegis-challenge.xn--bcher-kva.example"
    assert ch["record_type"] == "TXT" and ch["record_value"].startswith(
        "aegis-domain-verification="
    )
    listed = client.get(url(world.tenant_a, str(d["id"]))).json()
    assert listed["challenge_expires_at"] == ch["expires_at"]

    r = verify(client, csrf, world.tenant_a, d["id"])
    assert r.status_code == 200 and r.json()["outcome"] == "pending"  # no record yet
    dns.set(ch["record_name"], ["v=spf1 -all", "aegis-domain-verification=wrong"])
    assert verify(client, csrf, world.tenant_a, d["id"]).json()["outcome"] == "mismatch"
    assert status_of(world, d["id"]) == "pending"

    dns.set(ch["record_name"], ["v=spf1 -all", ch["record_value"]])
    ok = verify(client, csrf, world.tenant_a, d["id"]).json()
    assert ok["outcome"] == "verified" and ok["domain"]["status"] == "verified"
    assert ok["domain"]["verified_at"] and ok["domain"]["challenge_expires_at"] is None
    again = verify(client, csrf, world.tenant_a, d["id"]).json()
    assert again["outcome"] == "already_verified"
    assert again["domain"]["verified_at"] == ok["domain"]["verified_at"]
    r = client.post(url(world.tenant_a, str(d["id"]), "challenge"), headers=unsafe(csrf))
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_verified"
    outcomes = [row[4]["outcome"] for row in audit_rows(world, "domain.verification")]
    assert outcomes == ["pending", "mismatch", "verified"]


def test_replaced_challenge_invalidates_the_old_value(world: World, dns: Dns, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    old = challenge(client, csrf, world.tenant_a, d["id"])
    new = challenge(client, csrf, world.tenant_a, d["id"])
    assert old["record_value"] != new["record_value"]
    dns.set(old["record_name"], [old["record_value"]])
    assert verify(client, csrf, world.tenant_a, d["id"]).json()["outcome"] == "mismatch"
    dns.set(new["record_name"], [new["record_value"]])
    assert verify(client, csrf, world.tenant_a, d["id"]).json()["outcome"] == "verified"


def test_expired_challenge_preserves_state(world: World, dns: Dns, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    ch = challenge(client, csrf, world.tenant_a, d["id"])
    dns.set(ch["record_name"], [ch["record_value"]])
    with superuser(world.db) as c:
        c.execute(
            "UPDATE aegis.domain_challenges SET expires_at = now() - interval '1 second' "
            "WHERE domain_id = %s",
            (d["id"],),
        )
    assert verify(client, csrf, world.tenant_a, d["id"]).json()["outcome"] == "expired"
    assert status_of(world, d["id"]) == "pending"
    # A fresh challenge recovers.
    ch = challenge(client, csrf, world.tenant_a, d["id"])
    dns.set(ch["record_name"], [ch["record_value"]])
    assert verify(client, csrf, world.tenant_a, d["id"]).json()["outcome"] == "verified"


def test_verify_without_challenge_conflicts(world: World, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    r = verify(client, csrf, world.tenant_a, d["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_active_challenge"


@pytest.mark.parametrize("failure", ["unavailable", "slow"])
def test_resolver_failure_is_503_and_preserves_state(
    world: World,
    dns: Dns,
    alice,  # type: ignore[no-untyped-def]
    failure: str,
) -> None:
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    ch = challenge(client, csrf, world.tenant_a, d["id"])
    dns.set(ch["record_name"], failure)
    r = verify(client, csrf, world.tenant_a, d["id"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "dns_unavailable"
    assert status_of(world, d["id"]) == "pending"
    # The failed lookup is audited (the request transaction commits on 503).
    assert audit_rows(world, "domain.verification")[-1][4] == {"outcome": "dns_unavailable"}


def test_unconfigured_resolver_never_verifies(world: World, dns: Dns) -> None:
    with _client(world, dns, dns_resolver="none", dns_fake_records_file=None) as client:
        csrf = login(client, "alice")
        d = create(client, csrf, world.tenant_a, "example.com")
        challenge(client, csrf, world.tenant_a, d["id"])
        r = verify(client, csrf, world.tenant_a, d["id"])
        assert r.status_code == 503 and r.json()["error"]["code"] == "dns_unavailable"


def test_verification_is_rate_limited_per_domain(world: World, dns: Dns) -> None:
    with _client(world, dns, dns_verify_per_domain_per_minute=2) as client:
        csrf = login(client, "alice")
        d = create(client, csrf, world.tenant_a, "example.com")
        challenge(client, csrf, world.tenant_a, d["id"])
        assert verify(client, csrf, world.tenant_a, d["id"]).status_code == 200
        dns.set("_aegis-challenge.example.com", "unavailable")
        assert verify(client, csrf, world.tenant_a, d["id"]).status_code == 503  # still counted
        r = verify(client, csrf, world.tenant_a, d["id"])
        assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
        assert r.headers["Retry-After"] == "60"


def test_concurrent_verification_succeeds_exactly_once(world: World, dns: Dns, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    ch = challenge(client, csrf, world.tenant_a, d["id"])
    dns.set(ch["record_name"], [ch["record_value"]])
    cookie = client.cookies.get("aegis_session")

    def attempt(_: int) -> str:
        with _client(world, dns) as other:
            other.cookies.set("aegis_session", cookie or "")
            return str(verify(other, csrf, world.tenant_a, d["id"]).json()["outcome"])

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = sorted(pool.map(attempt, range(6)))
    assert outcomes == ["already_verified"] * 5 + ["verified"]
    assert [r[0] for r in audit_rows(world, "domain.verification")] == ["success"]


def test_challenge_value_never_reaches_storage_or_audit(world: World, alice) -> None:  # type: ignore[no-untyped-def]
    client, csrf = alice
    d = create(client, csrf, world.tenant_a, "example.com")
    value = challenge(client, csrf, world.tenant_a, d["id"])["record_value"]
    token = value.split("=", 1)[1]
    with superuser(world.db) as c:
        dump = json.dumps(
            [
                [str(v) for v in row]
                for table in ("domains", "domain_challenges", "audit_events")
                for row in c.execute(f"SELECT * FROM aegis.{table}")
            ]
        )
    assert token not in dump
