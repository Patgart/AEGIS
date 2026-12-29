import json

import pytest
from conftest import trusted_report

from aegis import checks, sync, watch

D, DAY = "example.com", 86400
NOW = 1_800_000_000


def reports(store, ip, days, mails=50, ok=True, disposition="none"):
    """One report per day, 'days' relative to NOW."""
    with store.db() as db:
        for d in days:
            end = NOW + d * DAY
            trusted_report(db, D, {
                "policy_domain": D, "org": "r", "report_id": f"{ip}{d}{ok}", "begin": end - DAY + 1, "end": end, "policy": {},
                "records": [{"ip": ip, "count": mails, "disposition": disposition, "dkim_aligned": ok, "spf_aligned": False,
                             "header_from": D, "dkim": [], "spf": []}]})


def change(store, day, kind="SPF"):
    with store.db() as db:
        return db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES (?,?,?,?,?,?)",
                          (D, kind, D, '["old"]', '["new"]', NOW + day * DAY)).lastrowid


def run(store, day=0):
    result = checks.Result()
    with store.db() as db:
        watch.run(db, D, result, NOW + day * DAY)
        outcomes = [json.loads(r[0] or "{}").get("state") for r in db.execute("SELECT outcome FROM dns_changes ORDER BY id")]
    return result.findings, outcomes


def test_drop_after_a_change(store):
    reports(store, "8.8.8.1", range(-20, -4))
    change(store, -4)
    reports(store, "8.8.8.200", range(-3, 1), ok=False)  # same network, rotated address
    [f], outcomes = run(store)
    assert outcomes == ["harm"] and "8.8.8.0/24 from 100.0 % to 0.0 %" in f["text"] and f["record"] == f'{D}. TXT "old"'


def test_no_drop_forged_mail_and_little_mail(store):
    reports(store, "8.8.8.1", range(-20, 1))
    reports(store, "5.5.5.5", range(-20, 1), ok=False, disposition="reject")
    reports(store, "6.6.6.6", range(-20, -4))
    reports(store, "6.6.6.6", [-3], mails=5, ok=False)
    change(store, -4, "DMARC")
    assert run(store) == ([], ["watching"])
    assert run(store, 11) == ([], ["ok"])


def test_too_few_reports(store):
    change(store, -15)
    assert run(store) == ([], ["no-data"])


def test_blocked_mail_after_a_stricter_policy(store):
    for ok, mails in ((True, 80), (False, 20)):
        reports(store, "8.8.8.1", range(-20, -4), mails, ok)
        reports(store, "8.8.8.1", range(-3, 1), mails, ok, "none" if ok else "quarantine")
    change(store, -4, "DMARC")
    [f], _ = run(store)
    assert "80 mails blocked" in f["text"]


def test_repair_clears_the_finding(store):
    reports(store, "8.8.8.1", range(-20, -4))
    change(store, -4)
    reports(store, "8.8.8.1", range(-3, 0), ok=False)
    reports(store, "8.8.8.1", range(1, 12))
    assert len(run(store)[0]) == 1
    assert run(store, 11) == ([], ["ok"])


def test_replaced_change(store):
    first = change(store, -5)
    run(store, -4)
    change(store, -3)
    assert first and run(store) == ([], ["replaced", "watching"])


def test_report_across_the_change_is_ignored(store):
    reports(store, "8.8.8.1", range(-20, -4))
    with store.db() as db:
        db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES (?,?,?,?,?,?)",
                   (D, "SPF", D, "[]", "[]", NOW - 3 * DAY - DAY // 2))
    reports(store, "8.8.8.1", [-3], ok=False)
    assert run(store) == ([], ["watching"])


@pytest.mark.parametrize("ip,net", [("8.8.8.9", "8.8.8.0/24"), ("2001:db8:1:2::1", "2001:db8:1::/48"), ("x", "x")])
def test_network(ip, net):
    assert watch.network(ip) == net
