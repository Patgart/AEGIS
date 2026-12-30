import json
import time

import pytest
from conftest import trusted_report
from dnsserver import DnsServer, healthy

from aegis import monitor as monitor_module
from aegis import sync
from aegis.monitor import Monitor, Rdap

D = "example.com"


@pytest.fixture
def watched(store, monkeypatch):
    server = DnsServer(healthy())
    clock = [int(time.time())]
    monkeypatch.setattr(monitor_module, "now", lambda: clock[0])
    sync.add_domain(store, D)
    m = Monitor(store, server.client)
    m.rdap.ask = lambda *_: "no"
    yield store, server, m, clock
    server.close()


def rows(store, sql):
    with store.db() as db:
        return [dict(r) for r in db.execute(sql)]


def report(store, ip, mails, dkim="pass", when=0, org="r", spf_domain=D):
    end = int(time.time()) - when
    with store.db() as db:
        trusted_report(db, D, {
            "policy_domain": D, "org": org, "report_id": f"{ip}{when}", "begin": end - 86399, "end": end, "policy": {"p": "none"},
            "records": [{"ip": ip, "count": mails, "disposition": "none", "dkim_aligned": dkim == "pass", "spf_aligned": True,
                         "header_from": f"news.{D}", "dkim": [{"domain": D, "selector": "s1", "result": dkim}],
                         "spf": [{"domain": spf_domain, "scope": "mfrom", "result": "pass"}]}]})


def test_change_counts_after_the_second_look(watched):
    store, server, m, clock = watched
    m.check(D)
    assert rows(store, "SELECT * FROM dns_changes") == []
    server.records[D, "TXT"] = ['"v=spf1 -all"']
    m.check(D)
    assert rows(store, "SELECT * FROM dns_changes") == []
    assert rows(store, "SELECT due FROM domain_state")[0]["due"] == clock[0] + monitor_module.CONFIRM
    clock[0] += 300
    m.check(D)
    [change] = rows(store, "SELECT * FROM dns_changes")
    assert (change["kind"], json.loads(change["new"]), change["at"]) == ("SPF", ["v=spf1 -all"], clock[0] - 300)
    clock[0] += 3600
    m.check(D)
    assert len(rows(store, "SELECT * FROM dns_changes")) == 1


def test_short_glitch_and_failed_lookup_are_no_change(watched):
    store, server, m, clock = watched
    m.check(D)
    good = server.records[D, "MX"]
    server.records[D, "MX"] = ["10 other.example.com."]
    m.check(D)
    server.records[D, "MX"] = good
    clock[0] += 300
    m.check(D)
    server.records[D, "FAIL"] = [""]
    for _ in range(3):
        clock[0] += 300
        m.check(D)
    assert rows(store, "SELECT * FROM dns_changes") == []
    [row] = rows(store, "SELECT * FROM dns_records WHERE kind='MX'")
    assert json.loads(row["value"]) == ["10 mail.example.com"] and row["error"] == "SERVFAIL"
    state = json.loads(rows(store, "SELECT result FROM domain_state")[0]["result"])
    assert {a["state"] for a in state["areas"].values()} == {"unknown", "ok"} and state["areas"]["mail"]["state"] == "unknown"


def test_alias_of_a_common_name_survives_an_outage(watched):
    store, server, m, clock = watched
    server.records[f"tickets.{D}", "CNAME"] = [f"mail.{D}."]
    m.check(D)
    server.records[D, "FAIL"] = [""]
    for name in ("www", *monitor_module.checks.COMMON_NAMES):
        server.records[f"{name}.{D}", "FAIL"] = [""]
    for _ in range(3):
        clock[0] += 300
        m.check(D)
    assert rows(store, "SELECT * FROM dns_changes") == []
    assert [r["name"] for r in rows(store, "SELECT * FROM dns_records WHERE kind='CNAME'")] == [f"tickets.{D}"]


def test_finding_explains_the_observed_change(watched):
    store, server, m, clock = watched
    report(store, "9.9.9.7", 400, dkim="fail")
    m.check(D)
    assert [f["key"] for f in rows(store, "SELECT * FROM findings")] == ["sender-spf-only"]
    server.records[D, "TXT"] = ['"v=spf1 mx -all"']
    for _ in range(2):
        m.check(D)
        clock[0] += 300
    [finding] = rows(store, "SELECT * FROM findings WHERE key='spf-misses-sender'")
    assert finding["severity"] == "critical" and "AEGIS saw this record change" in finding["text"]
    assert "ip4:9.9.9.0/24" in finding["record"]
    since = finding["since"]
    clock[0] += 3600
    m.check(D)
    assert rows(store, "SELECT * FROM findings WHERE key='spf-misses-sender'")[0]["since"] == since
    server.records[D, "TXT"] = healthy()[D, "TXT"]
    m.check(D)
    assert rows(store, "SELECT * FROM findings WHERE key='spf-misses-sender'") == []


def test_cause_before_installation_is_not_claimed(watched):
    store, _, m, _ = watched
    report(store, "5.5.5.5", 400)
    report(store, "5.5.5.6", 400, spf_domain="unrelated.org")
    m.check(D)
    [finding] = rows(store, "SELECT * FROM findings")
    assert "did not see a change" in finding["text"] and "5.5.5.6" not in finding["text"]
    assert f"news.{D}" in [n["name"] for n in json.loads(rows(store, "SELECT result FROM domain_state")[0]["result"])["facts"]["names"]]


def test_removed_domain_leaves_nothing(watched):
    store, _, m, _ = watched
    m.check(D)
    sync.remove_domain(store, D)
    m.check(D)  # a check that was already running
    for table in ("domain_state", "dns_records", "findings", "acknowledged", "dns_changes"):
        assert rows(store, f"SELECT * FROM {table}") == [], table


def test_background_loop(watched):
    store, _, m, _ = watched
    m.start()
    m.request(D)
    deadline = time.time() + 10
    while time.time() < deadline and not any(r["checked_at"] for r in rows(store, "SELECT checked_at FROM domain_state")):
        time.sleep(0.05)
    assert rows(store, "SELECT checked_at FROM domain_state")[0]["checked_at"]
    m.stop()
    assert not m.alive


def test_rdap(monkeypatch):
    calls = []

    def fetch(_, url, *__):
        calls.append(url)
        if "iana" in url:
            return 200, json.dumps({"services": [[["org"], ["https://rdap.example.net/"]]]}).encode()
        return (404 if "gone" in url else 429), b""

    monkeypatch.setattr(monitor_module, "fetch", fetch)
    r = Rdap()
    assert [r.ask(None, d) for d in ("gone.org", "gone.org", "busy.org", "x.zz")] == ["no", "no", "unknown", "unknown"]
    assert calls[1:] == ["https://rdap.example.net/domain/gone.org", "https://rdap.example.net/domain/busy.org"]


def test_problem_stays_visible_while_dns_fails(watched):
    store, server, m, clock = watched
    del server.records["mail.example.com", "A"]
    server.records["mail.example.com", "TXT"] = ['"x"']
    m.check(D)
    assert [r["key"] for r in rows(store, "SELECT * FROM findings")] == ["mx-dead:mail.example.com"]
    assert rows(store, "SELECT due FROM domain_state")[0]["due"] == clock[0] + monitor_module.CONFIRM
    server.records["mail.example.com", "FAIL"] = [""]
    clock[0] += 3600
    m.check(D)
    assert len(rows(store, "SELECT * FROM findings")) == 1
    clock[0] += 90000
    m.check(D)
    assert rows(store, "SELECT * FROM findings") == []


def test_database_of_the_previous_version(tmp_path):
    import sqlite3

    from aegis.store import Store
    (tmp_path / "d").mkdir()
    db = sqlite3.connect(tmp_path / "d" / "aegis.db")
    db.execute("CREATE TABLE findings (domain TEXT NOT NULL, key TEXT NOT NULL, area TEXT NOT NULL, severity TEXT NOT NULL, title TEXT "
               "NOT NULL, text TEXT NOT NULL, fix TEXT NOT NULL, record TEXT NOT NULL, since INTEGER NOT NULL, PRIMARY KEY (domain, key))")
    db.execute("INSERT INTO findings VALUES ('a','b','c','d','e','f','g','h',1)")
    db.commit()
    db.close()
    for _ in range(2):
        store = Store(tmp_path / "d", tmp_path / "s")
    assert rows(store, "SELECT seen FROM findings") == [{"seen": 0}]


def crucial(store):
    return {r["key"].partition(":")[0]: r for r in rows(store, "SELECT * FROM findings WHERE key LIKE 'change-%'")}


def settle(m, clock, looks=2):
    for _ in range(looks):
        m.check(D)
        clock[0] += 300


def test_changes_of_a_takeover_are_findings(watched, monkeypatch):
    store, server, m, clock = watched
    server.sign(D)
    settle(m, clock)
    assert crucial(store) == {}
    good = dict(server.records)
    server.records.update({(D, "NS"): ["ns1.other.org.", "ns2.other.org."], ("ns1.other.org", "A"): ["8.8.8.5"], ("ns2.other.org", "A"): ["8.8.8.6"],
                           (D, "MX"): ["10 mx.other.org."], ("mx.other.org", "A"): ["8.8.8.7"],
                           ("_dmarc." + D, "TXT"): [f'"v=DMARC1; p=none; rua=mailto:dmarc@{D}"']})
    del server.records[D, "DS"]
    settle(m, clock)
    found = crucial(store)
    assert set(found) == {"change-ns", "change-mx", "change-ds", "change-dmarc"} and {f["severity"] for f in found.values()} == {"high"}
    assert "Before: ns1.example.net, ns2.example.net. Now: ns1.other.org, ns2.other.org." in found["change-ns"]["text"]
    assert found["change-ns"]["record"] == f"{D}. NS ns1.example.net.\n{D}. NS ns2.example.net." and "p=none" in found["change-dmarc"]["text"]
    server.records[D, "FAIL"] = [""]  # a failing lookup does not end it
    settle(m, clock)
    assert len(crucial(store)) == 4
    server.records = good
    settle(m, clock)
    assert crucial(store) == {}


def test_change_stays_until_confirmed_and_a_second_one_is_new(watched):
    store, server, m, clock = watched
    settle(m, clock)
    server.records[D, "MX"] = ["10 mail.example.com.", "20 mail.example.com."]
    settle(m, clock)
    first = crucial(store)["change-mx"]
    server.records[D, "MX"] = ["5 mail.example.com."]
    settle(m, clock)
    second = crucial(store)["change-mx"]
    assert first["key"] != second["key"] and "Before: 10 mail.example.com. Now: 5" in second["text"]
    clock[0] += 60 * 86400
    m.check(D)
    assert crucial(store)
    with store.db() as db:
        db.execute("UPDATE dns_changes SET confirmed_by='x'")
    m.check(D)
    assert crucial(store) == {}


@pytest.mark.parametrize("old,new,weaker", [
    ("p=reject", "p=none", True), ("p=reject", "p=quarantine", True), ("p=quarantine", "p=reject", False), ("p=reject", "p=reject; sp=none", True),
    ("p=reject", "p=reject; np=none", True), ("p=reject", "p=reject; t=y", True), ("p=reject", "p=reject; pct=0", True), ("p=none", None, False),
    ("p=reject", None, True), ("p=reject; sp=none", "p=reject", False), ("p=reject", "p=reject; fo=1", False)])
def test_weaker_dmarc_policy(watched, old, new, weaker):
    store, server, m, clock = watched
    name = ("_dmarc." + D, "TXT")
    server.records[name] = [f'"v=DMARC1; {old}; rua=mailto:dmarc@{D}"']
    settle(m, clock)
    if new:
        server.records[name] = [f'"v=DMARC1; {new}; rua=mailto:dmarc@{D}"']
    else:
        del server.records[name]
    settle(m, clock)
    assert len(rows(store, "SELECT * FROM dns_changes")) == 1 and bool(crucial(store)) == weaker


def test_dmarc_history(watched):
    store, server, m, clock = watched

    def publish(policy):
        server.records["_dmarc." + D, "TXT"] = [f'"v=DMARC1; {policy}; rua=mailto:dmarc@{D}"']
        settle(m, clock)

    publish("p=none")
    publish("p=reject")  # stricter, nobody needs to confirm it
    assert crucial(store) == {}
    publish("p=none")
    key = crucial(store)["change-dmarc"]["key"]
    publish("p=none; fo=1")
    assert crucial(store)["change-dmarc"]["key"] == key, "another edit is no news"


def test_weaker_policy_of_the_domain_above(watched):
    store, server, m, clock = watched
    sub = "shop." + D
    server.records.update({(sub, "A"): ["8.8.4.4"]})
    sync.add_domain(store, sub)
    found = []
    for policy in ("p=reject", "p=none; sp=reject", "p=reject; sp=none"):
        server.records["_dmarc." + D, "TXT"] = [f'"v=DMARC1; {policy}; rua=mailto:dmarc@{D}"']
        for _ in range(2):
            m.check(sub)
            clock[0] += 300
        found.append(set(crucial(store)))
    assert found == [set(), set(), {"change-dmarc"}] and f"_dmarc.{D}" in crucial(store)["change-dmarc"]["text"]


def test_update_asks_only_about_recent_changes(tmp_path):
    import sqlite3

    from aegis.store import Store
    store = Store(tmp_path / "d", tmp_path / "s")
    now = int(time.time())
    db = sqlite3.connect(store.path)
    db.execute("ALTER TABLE dns_changes DROP COLUMN confirmed_by")
    db.executemany("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES ('a','NS','a','[]','[]',?)", [(now - 86400,), (now - 40 * 86400,)])
    db.commit()
    db.close()
    assert [r["confirmed_by"] for r in rows(Store(tmp_path / "d", tmp_path / "s"), "SELECT confirmed_by FROM dns_changes ORDER BY id")] == [None, ""]
