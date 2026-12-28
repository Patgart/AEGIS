import json
import time

import pytest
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
        sync.save_report(db, None, D, {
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
    for table in ("domain_state", "dns_records", "findings", "dns_changes"):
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
