import gzip
import json
import time
from email.message import EmailMessage

import pytest
import reports
from conftest import connect_mailbox
from dnsserver import DnsServer, healthy
from servers import Mail
from test_checks import found, run
from test_connectors import add, exchange, online, statuses  # noqa: F401  fixtures
from test_web import EWS, admin, client  # noqa: F401  fixtures

from aegis import checks, incoming, monitor, sync
from aegis.parser import Parser
from aegis.store import Store

D, DAY = "example.com", 86400
HASH = "ab" * 32


def tls(domain=D, rid="t1", org="Example Sender", ok=100, failures=(), days_ago=2, kind="sts", mode="testing"):
    """A report as in RFC 8460, appendix B."""
    begin = int(time.time()) // DAY * DAY - days_ago * DAY
    stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))  # noqa: E731
    return {"organization-name": org, "date-range": {"start-datetime": stamp(begin), "end-datetime": stamp(begin + DAY - 1)},
            "contact-info": "tls@sender.example", "report-id": rid,
            "policies": [{"policy": {"policy-type": kind, "policy-string": ["version: STSv1", f"mode: {mode}", f"mx: mail.{domain}", "max_age: 86400"],
                                     "policy-domain": domain, "mx-host": f"mail.{domain}"},
                          "summary": {"total-successful-session-count": ok, "total-failure-session-count": sum(n for _, n in failures)},
                          "failure-details": [{"result-type": t, "sending-mta-ip": "192.0.2.5", "receiving-mx-hostname": f"mail.{domain}",
                                               "failed-session-count": n} for t, n in failures]}]}


def mail(data, kind="gz", domain=D):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "tls@sender.example", "dmarc@example.com", f"Report Domain: {domain} Submitter: sender.example Report-ID: <t1>"
    m.set_content("This is a TLS report.")
    m.add_attachment(gzip.compress(raw) if kind == "gz" else reports.packed(raw, kind), maintype="application", subtype={"gz": "tlsrpt+gzip", "zip": "zip"}.get(kind, "tlsrpt+json"),
                     filename=f"sender.example!{domain}!1!2.json" + ("" if kind == "json" else "." + kind))
    return m.as_bytes()


def save(store, data, trusted=True, domain=D):
    with Parser() as p, store.db() as db:
        for r in p.parse(mail(data))["tls"]:
            sync.save_tls(db, None, domain, r)
        db.execute("UPDATE tls_reports SET vouched=? WHERE report_id=?", (int(trusted), data["report-id"]))


@pytest.fixture(scope="module")
def parser():
    with Parser() as p:
        yield p


@pytest.mark.parametrize("kind", ["gz", "zip", "json"])
def test_report_is_read(parser, kind):
    got = parser.parse(mail(tls(failures=[("certificate-expired", 3), ("certificate-expired", 2), ("<b>", 1)]), kind))
    [r] = got["tls"]
    assert got["errors"] == got["reports"] == [] and r["sent_by"] == "sender.example" and r["auth"] == "none"
    assert (r["org"], r["policy_domain"], r["type"], r["mode"], r["ok"], r["failed"]) == ("Example Sender", D, "sts", "testing", 100, 6)
    assert r["failures"] == [["certificate-expired", f"mail.{D}", 5], ["other", f"mail.{D}", 1]] and r["end"] - r["begin"] == DAY - 1


def test_hostile_or_foreign_json(parser):
    assert parser.parse(mail({"hello": 1}))["tls"] == [] and parser.parse(mail({"hello": 1}))["errors"] == []
    bad = tls()
    bad["policies"][0]["summary"]["total-failure-session-count"] = -1
    for data in (bad, {**tls(), "policies": tls()["policies"] * 51}, {**tls(), "policies": ["x"]}, {**tls(), "date-range": "x"}, b"{" * 200_000, b'{"policies": [' * 50_000):
        got = parser.parse(mail(data))
        assert got["tls"] == [] and len(got["errors"]) == 1, str(data)[:80]
    assert parser.parse(mail(b"{" + b" " * 200_000_000))["tls"] == []
    assert len(parser.parse(mail(tls()))["tls"]) == 1, "the parser still works"


def test_reports_are_stored_and_follow_the_domain(store, online):  # noqa: F811
    state, config, secret = online
    state["mails"] = [Mail("A", "Report Domain: example.com", mail(tls()), 2, ["a.json.gz"]), Mail("B", "Report Domain: example.com", mail(tls()), 2, ["a.json.gz"]),
                      Mail("C", "Report Domain: x", mail(tls("sub.example.com", "t2")), 2, ["a.json.gz"]), Mail("D", "Report Domain: x", mail(tls("other.example", "t3")), 2, ["a.json.gz"])]
    sync.add_domain(store, D)
    i = add(store, "graph", config, secret)
    syncer = sync.Syncer(store)
    syncer.sync(i)
    assert statuses(store) == {"report": 2, "duplicate": 1, "unclaimed": 1}

    def owners():
        with store.db() as db:
            return sorted(tuple(r) for r in db.execute("SELECT domain, policy_domain FROM tls_reports"))

    assert owners() == [(D, D), (D, "sub.example.com")]
    sync.add_domain(store, "sub.example.com")
    assert owners() == [(D, D), ("sub.example.com", "sub.example.com")]
    sync.remove_domain(store, "sub.example.com")
    assert owners() == [(D, D), (D, "sub.example.com")]
    sync.remove_domain(store, D)
    assert owners() == []


def test_update_reads_ignored_reports_again(tmp_path):
    store = Store(tmp_path / "d", tmp_path / "s")
    connect_mailbox(store)
    with store.db() as db:
        db.execute("DELETE FROM settings WHERE key='reads_tls'")
        for key, auth in (("tls", "pass"), ("private", None)):
            db.execute("INSERT INTO messages VALUES (1,?,'ignored',NULL,NULL,1,?)", (key, auth))
    for _ in range(2):
        store = Store(tmp_path / "d", tmp_path / "s")
        with store.db() as db:
            assert [r[0] for r in db.execute("SELECT key FROM messages")] == ["private"]
            assert db.execute("SELECT scan_request, full_scan_at FROM mailboxes").fetchone()[:] == (1, None)


def test_only_trusted_reports_lead_to_findings(store):
    save(store, tls(failures=[("certificate-expired", 9)], mode="enforce"), trusted=False)
    with store.db() as db:
        assert incoming.recent(db, D) is None
        seen = incoming.summary(db, D)
        assert (seen["reports"], seen["trusted"], seen["failed"]) == (1, 0, 9) and "expired" in seen["failures"][0]["short"]
    save(store, tls(rid="t2", failures=[("certificate-expired", 9)], mode="enforce"))
    with store.db() as db:
        got = incoming.recent(db, D)
    assert got == {"ok": 100, "failed": 9, "kind": "certificate-expired", "host": f"mail.{D}", "lost": True}
    r = checks.Result()
    checks._delivery(r, got)
    assert found(r) == {"tls-failing": "high"} and "at mail.example.com: the certificate has expired" in r.findings[0]["text"]
    for less in ({"failed": 4}, {"ok": 10_000}):
        r = checks.Result()
        checks._delivery(r, {**got, **less})
        assert r.findings == []


def test_when_the_test_mode_is_over(store):
    def ready():
        with store.db() as db:
            return incoming.tested(db, D)

    save(store, tls(rid="new"))
    assert ready()["days"] == 2 and not ready()["ready"]
    save(store, tls(rid="forged", days_ago=20), trusted=False)
    assert not ready()["ready"]
    save(store, tls(rid="old", days_ago=20, failures=[("certificate-expired", 9)]))
    assert ready() == {"days": 20, "ok": 100, "failed": 0, "ready": True}, "old failures were repaired"
    save(store, tls(rid="bad", days_ago=3, failures=[("certificate-expired", 1)]))
    assert not ready()["ready"]


@pytest.fixture
def signed():
    records = healthy()
    records[D, "MX"] = ["10 mail.example.com."]
    records["_25._tcp.mail.example.com", "TLSA"] = [f"3 1 1 {HASH}"]
    s = DnsServer(records)
    yield s
    s.close()


def test_dane(signed):
    also = [(D, "MX"), ("_25._tcp.mail.example.com", "TLSA")]
    assert run(signed).facts["incoming"] == {"hosts": ["mail.example.com"], "signed": "unsigned", "dane": []}
    signed.sign(D, also=also)
    r = run(signed)
    assert found(r) == {} and r.facts["incoming"]["signed"] == "ok" and [s["state"] for s in r.facts["incoming"]["dane"]] == ["ok"]
    signed.records["_25._tcp.mail.example.com", "TLSA"] = [f"1 1 1 {HASH}"]
    signed.sign(D, also=also)
    assert found(run(signed)) == {"dane-invalid:mail.example.com": "medium"}
    signed.records["_25._tcp.mail.example.com", "TLSA"] = [f"3 1 1 {'cd' * 32}"]  # changed without a new signature
    assert found(run(signed)) == {"dane-invalid:mail.example.com": "high"}
    signed.signatures.pop(("_25._tcp.mail.example.com", "TLSA"))
    r = run(signed)
    assert found(r) == {} and r.facts["incoming"]["dane"][0]["state"] == "unsigned"
    del signed.records["_25._tcp.mail.example.com", "TLSA"]
    assert run(signed).facts["incoming"]["dane"][0]["state"] == "none"


def test_page_leads_from_step_to_step(admin):  # noqa: F811
    store = admin.app_.state.store
    sync.add_domain(store, D)
    facts = {"incoming": {"hosts": ["mail.example.com"], "signed": "unsigned", "dane": []}}

    def page(**more):
        with store.db() as db:
            db.execute("INSERT OR REPLACE INTO domain_state (domain, due, checked_at, result) VALUES (?,?,?,?)",
                       (D, 2**40, int(time.time()), json.dumps({"areas": {}, "facts": {**facts, **more}, "internal": False})))
        return admin.get(f"/domains/{D}/incoming").text

    assert "Ask for TLS reports" in page() and "Choose MTA-STS or DANE" in page(**{"tls-rpt": ["mailto:dmarc@example.com"]})
    assert "address that AEGIS does not read" in page(**{"tls-rpt": ["mailto:other@example.com"]})
    connect_mailbox(store)
    assert "address that AEGIS does not read" not in page(**{"tls-rpt": ["mailto:dmarc@example.com"]})
    joined = page(**{"tls-rpt": ["mailto:other@example.com"]})
    assert "rua=mailto:other@example.com,mailto:dmarc@example.com" in joined
    testing = {"tls-rpt": ["mailto:dmarc@example.com"], "mta-sts": "testing"}
    assert "MTA-STS is in test mode" in page(**testing)
    save(store, tls(days_ago=20))
    save(store, tls(rid="t2"))
    text = page(**testing)
    assert "You can enforce MTA-STS" in text and "mode: enforce\nmx: mail.example.com" in text and "100 connections of the last 14 days" in text
    assert "Reached" in page(**{**testing, "mta-sts": "enforce"})
    assert "receives no mail" in page(incoming={"hosts": [], "signed": "unsigned", "dane": []})
    microsoft = page(incoming={"hosts": ["example-com.mail.protection.outlook.com"], "signed": "ok", "dane": []})
    assert "Enable-SmtpDaneInbound -DomainName example.com" in microsoft and "openssl" not in microsoft


def test_reporters_of_tls_reports_can_be_chosen(admin):  # noqa: F811
    store = admin.app_.state.store
    sync.add_domain(store, D)
    connect_mailbox(store)
    with Parser() as p, store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=0, secret=?, config=?", (store.encrypt({"password": "x"}), json.dumps(EWS)))
        [r] = p.parse(mail(tls()))["tls"]
        sync.save_tls(db, 1, D, r)
        sync.save_report(db, 1, D, {**p.parse(reports.mail(reports.xml(org="Example Sender")))["reports"][0], "sent_by": "sender.example"})
        sync.save_tls(db, 1, D, {**r, "org": "Only TLS"})
    text = admin.get("/mailboxes/1").text
    assert text.count("Example Sender from") == 1 and "TLS reports only" in text
    value = '["Only TLS", "sender.example"]'
    admin.post("/mailboxes/1/reporters", data={"shown": [value], "reporter": [value]})
    with store.db() as db:
        assert incoming.summary(db, D)["trusted"] == 1
    admin.post("/mailboxes/1/delete", data={"confirm": "yes"})
    with store.db() as db:
        assert incoming.summary(db, D)["trusted"] == 1, "the choice stays when the mailbox is gone"
        assert monitor.gather(db, D).tls["ok"] == 100
