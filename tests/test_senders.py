import json
import re
import time
from pathlib import Path

import pytest
from conftest import connect_mailbox, trusted_report
from dnsserver import DnsServer, healthy

from aegis import chart, checks, explain, senders, sync, trial, watch
from aegis.monitor import Monitor
from aegis.web import state

D = "example.com"
DAY = 86400


def report(store, ip, mails, ok=True, dkim=(), spf=(), policy="none", days=range(1, 40, 2)):
    now = int(time.time())
    with store.db() as db:
        for day in days:
            end = now - day * DAY
            trusted_report(db, D, {
                "policy_domain": D, "org": "r", "report_id": f"{ip}{day}", "begin": end - 86000, "end": end, "policy": {"p": policy},
                "records": [{"ip": ip, "count": mails, "disposition": "none", "dkim_aligned": ok, "spf_aligned": False, "header_from": D,
                             "dkim": [{"domain": d, "selector": s, "result": r} for d, s, r in dkim],
                             "spf": [{"domain": d, "scope": "mfrom", "result": r} for d, r in spf]}]})


@pytest.fixture
def site(store):
    zone = healthy()
    zone["_dmarc." + D, "TXT"] = [f'"v=DMARC1; p=none; rua=mailto:dmarc@{D}; pct=100; fo=1"']
    zone["7.1.8.8.in-addr.arpa", "PTR"] = ["out1.mailer.net."]
    zone["8.1.8.8.in-addr.arpa", "PTR"] = ["out2.mailer.net."]
    zone["out1.mailer.net", "A"], zone["out2.mailer.net", "A"] = ["8.8.1.7"], ["8.8.1.8"]
    zone["9.1.8.8.in-addr.arpa", "PTR"] = ["mail.example.com."]  # a false claim
    server = DnsServer(zone)
    sync.add_domain(store, D)
    connect_mailbox(store)

    class Site:
        dns, monitor, use = server, Monitor(store, server.client), ""

        def look(self):
            while senders.look_up(store, server.client):
                pass
            self.monitor.check(D)
            with store.db() as db:
                current = state(db.execute("SELECT * FROM domain_state").fetchone())
                found = senders.groups(db, D, current["facts"]["in_spf"])
                step = senders.advice(db, D, current, found, self.use)
            return {g["sender"]: g for g in found}, step

        def decide(self, sender, decision):
            with store.db() as db:
                db.execute("INSERT OR REPLACE INTO decisions VALUES (?,?,?,'x',1)", (D, sender, decision))

    yield Site()
    server.close()


def test_servers_are_grouped_only_by_confirmed_names(store, site):
    for ip in ("8.8.1.7", "8.8.1.8", "8.8.1.9"):
        report(store, ip, 100)
    found, _ = site.look()
    assert set(found) == {"mailer.net", "8.8.1.0/24"}
    assert found["mailer.net"]["count"] == 2 and found["mailer.net"]["works"] and not found["mailer.net"]["ask"]


def test_unanswered_lookup_is_repeated_and_keeps_the_name(store, site):
    report(store, "8.8.1.7", 100)
    site.look()
    with store.db() as db:
        db.execute("UPDATE hosts SET due=1 + due - 30*86400")
    del site.dns.records["7.1.8.8.in-addr.arpa", "PTR"]
    site.dns.records["7.1.8.8.in-addr.arpa", "FAIL"] = [""]
    with store.db() as db:
        db.execute("UPDATE hosts SET due=?", (int(time.time()) - 5,))
    assert "mailer.net" in site.look()[0]


def test_guesses(store, site):
    report(store, "9.9.9.9", 50, ok=False, spf=[("bounce.other.org", "pass")])  # listed in SPF
    report(store, "8.8.1.7", 50, ok=False, dkim=[(D, "s1", "fail"), ("list.org", "x", "pass")])
    report(store, "8.8.5.5", 50, ok=False)
    found, step = site.look()
    assert {k: g["guess"] for k, g in found.items()} == {"9.9.9.0/24": "own", "mailer.net": "forwarder", "8.8.5.0/24": "foreign"}
    assert found["9.9.9.0/24"]["envelope"] == ["bounce.other.org"] and found["mailer.net"]["signed"] == ["list.org"]
    assert step["state"] == "wait" and step["ask"] == 3


def test_small_senders_need_no_decision(store, site):
    report(store, "8.8.1.7", 1000)
    report(store, "8.8.5.5", 1, ok=False, days=[1, 2])
    found, step = site.look()
    assert found["8.8.5.0/24"]["small"] and step["state"] == "ready", step


def test_the_way_to_quarantine(store, site):
    report(store, "8.8.1.7", 100)
    report(store, "9.9.9.9", 50, ok=False)
    report(store, "8.8.5.5", 40, ok=False)
    site.decide("8.8.5.0/24", "foreign")
    assert site.look()[1]["state"] == "wait"
    site.decide("9.9.9.0/24", "own")
    step = site.look()[1]
    assert step["state"] == "wait" and any("Repair your own" in t for t in step["todo"])
    site.decide("9.9.9.0/24", "forwarder")
    step = site.look()[1]
    assert step["state"] == "ready", step
    assert step["record"] == f'_dmarc.{D}. TXT "v=DMARC1; p=quarantine; rua=mailto:dmarc@{D}; fo=1"'
    assert step["lost"]["foreign"] == 40 * 15 and step["failed"] == 90 * 15


@pytest.mark.parametrize("case", ["young", "few", "old", "finding", "change", "unknown"])
def test_no_advice_to_tighten_too_early(store, site, case):
    report(store, "8.8.1.7", 100, days={"young": range(1, 20), "few": [1, 2, 35], "old": range(5, 40)}.get(case, range(1, 40)))
    if case == "finding":
        site.dns.records[D, "TXT"] = ['"v=spf1 mx -all"', '"v=spf1 -all"']
    if case == "unknown":
        site.dns.records["s1._domainkey." + D, "FAIL"] = [""]
        report(store, "8.8.1.8", 100, dkim=[(D, "s1", "pass")])
    if case == "change":
        with store.db() as db:
            db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES (?,'SPF',?,'[]','[]',?)", (D, D, int(time.time()) - DAY))
    step = site.look()[1]
    assert step["state"] == "wait" and len(step["todo"]) == 1, step


def test_from_quarantine_onwards(store, site):
    name = "_dmarc." + D
    site.dns.records[name, "TXT"] = [f'"v=DMARC1; p=quarantine; rua=mailto:dmarc@{D}"']
    report(store, "8.8.1.7", 100, days=range(20, 60))
    report(store, "8.8.1.8", 100, policy="quarantine", days=range(1, 19))
    assert site.look()[1]["state"] == "choose"
    site.use = "people"
    assert site.look()[1]["state"] == "done"
    site.use = "systems"
    step = site.look()[1]
    assert step["target"] == "reject" and step["state"] == "wait" and step["age"] in (18, 19), step  # one second below 19 days
    site.dns.records[name, "TXT"] = [f'"v=DMARC1; p=reject; t=y; rua=mailto:dmarc@{D}"']
    step = site.look()[1]
    assert step["target"] == "reject" and "t=y" not in step["record"]
    site.dns.records[name, "TXT"] = [f'"v=DMARC1; p=reject; rua=mailto:dmarc@{D}"']
    assert site.look()[1]["state"] == "done"


def test_reject_needs_signatures(store, site):
    site.dns.records["_dmarc." + D, "TXT"] = [f'"v=DMARC1; p=quarantine; rua=mailto:dmarc@{D}"']
    report(store, "8.8.1.7", 100, policy="quarantine", days=range(1, 40))
    site.use = "systems"
    with store.db() as db:
        db.execute("UPDATE records SET dkim_aligned=1, spf_aligned=1")
    assert site.look()[1]["state"] == "ready"
    with store.db() as db:
        db.execute("UPDATE records SET dkim_aligned=0")
    step = site.look()[1]
    assert step["state"] == "wait" and "mailer.net sign with DKIM" in step["todo"][0], step


def test_domain_that_never_sends(store, site):
    site.use = "none"
    step = site.look()[1]
    assert step["state"] == "ready" and "p=reject" in step["record"] and not step["seen"]
    report(store, "8.8.5.5", 40, ok=False)
    assert site.look()[1]["state"] == "ready"
    report(store, "8.8.1.7", 100)
    step = site.look()[1]
    assert step["state"] == "wait" and "mailer.net" in step["todo"][0]


def test_mail_handed_back_is_not_counted_twice(store, site):
    through_spf(store, "9.9.9.9", 1000, envelope_to=D)
    through_spf(store, "8.8.1.7", 1000, envelope_to=D)
    site.look()

    def returned():
        with store.db() as db:
            assert senders.returned(db) == senders.returned(db, D)
            return senders.returned(db, D).get(D)
    assert returned() is None
    site.decide("9.9.9.0/24", "gateway")
    mails = returned()
    assert mails[0] == mails[1] == site.look()[0]["9.9.9.0/24"]["home"]
    through_spf(store, "9.9.9.9", 200, org="google.com")
    assert returned() == mails, "outside receivers report each mail once"


def test_unused_spf_entries(store, site):
    site.dns.records[D, "TXT"] = ['"v=spf1 include:used.net include:old.net include:dead.net -all"']
    site.dns.records["used.net", "TXT"] = ['"v=spf1 ip4:8.8.1.0/24 -all"']
    site.dns.records["old.net", "TXT"] = ['"v=spf1 ip4:7.7.7.0/24 -all"']
    site.dns.records["dead.net", "FAIL"] = [""]
    through_spf(store, "8.8.1.7", 100)

    def unused():
        with store.db() as db:
            return senders.unused_includes(db, site.dns.client(), D, site.dns.records[D, "TXT"][0].strip('"'))
    assert unused() == [], "too short a time"
    report(store, "8.8.1.7", 1, days=[45])
    assert unused() == ["old.net"]


def test_placeholder_is_no_dkim_key():
    entry = json.dumps([{"domain": D, "selector": "none", "result": "pass"}, {"domain": D, "selector": "s1", "result": "pass"}])
    assert list(checks.dkim_passes(entry, D)) == [f"s1._domainkey.{D}"]


def test_every_finding_is_explained():
    folder = Path(checks.__file__).parent
    source = (folder / "checks.py").read_text() + (folder / "watch.py").read_text()
    keys = set(re.findall(r'\.add\(f?"([a-z-]+)', source))
    assert len(keys) > 20 and all(explain.why(k) for k in keys), [k for k in keys if not explain.why(k)]
    known = {p for _, _, prefixes, _, _ in explain.POINTS for p in prefixes}
    assert keys - {k.partition(":")[0] for k in known} == {"watch"}
    assert all(explain.why(key) and key in known for key, *_ in watch.CRUCIAL.values())


def test_points_never_show_doubt_as_good(store, site):
    report(store, "8.8.1.7", 100, dkim=[(D, "s1", "pass")])
    site.dns.records[D, "FAIL"] = [""]
    site.look()
    with store.db() as db:
        current = state(db.execute("SELECT * FROM domain_state").fetchone())
        points = explain.points(current, db.execute("SELECT * FROM findings").fetchall(), db.execute("SELECT * FROM dns_records").fetchall())
    results = {p["title"]: p["short"] for p in points}
    assert results["SPF record"] == results["Mail servers"] == "Not fully checked"


def test_points_need_evidence(store, site):
    site.look()
    with store.db() as db:
        current = state(db.execute("SELECT * FROM domain_state").fetchone())
        points = explain.points(current, db.execute("SELECT * FROM findings").fetchall(), db.execute("SELECT * FROM dns_records").fetchall())
    results = {p["title"]: p["tag"] for p in points}
    assert {results[t] for t in ("Subdomains", "SPF covers your senders", "DKIM keys", "Reports arrive")} == {"info"}
    assert results["SPF record"] == "good"


def test_untrusted_mailbox_gives_no_basis_for_advice(store, site):
    report(store, "8.8.1.7", 100)
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=0")
        db.execute("UPDATE reports SET mailbox_id=1")
    step = site.look()[1]
    assert step["state"] == "wait" and len(step["untrusted"]) == 1 and not step["todo"]
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=1")
    assert site.look()[1]["state"] == "ready"


def from_reporter(store, org, sent_by, ip, mails, ok=True, days=range(1, 40, 2)):
    now = int(time.time())
    with store.db() as db:
        for day in days:
            sync.save_report(db, 1, D, {
                "policy_domain": D, "org": org, "report_id": f"{sent_by}{day}", "begin": now - day * DAY - 86399, "end": now - day * DAY,
                "policy": {"p": "none"}, "sent_by": sent_by, "auth": "pass",
                "records": [{"ip": ip, "count": mails, "disposition": "none", "dkim_aligned": ok, "spf_aligned": False, "header_from": D,
                             "dkim": [], "spf": []}]})


def trust(store, *pairs):
    with store.db() as db:
        db.execute("DELETE FROM reporters")
        db.executemany("INSERT INTO reporters VALUES (1,?,?)", pairs)


def test_advice_uses_only_trusted_reporters(store, site):
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=0")
    from_reporter(store, "big", "big.example", "8.8.1.7", 1000)
    from_reporter(store, "small", "small.example", "8.8.5.5", 10, ok=False)
    step = site.look()[1]
    assert step["state"] == "wait" and step["trusted"] == 0 and step["ask"] == 0
    trust(store, ("big", "other.example"))
    assert site.look()[1]["trusted"] == 0, "a known name from another address must not count"
    trust(store, ("small", "small.example"))
    step = site.look()[1]
    assert step["untrusted"] and step["trusted"] < 0.02 and step["ask"] == 1
    trust(store, ("big", "big.example"))
    found, step = site.look()
    assert step["state"] == "ready" and step["ask"] == 0 and found["8.8.5.0/24"]["ask"], step
    from_reporter(store, "big", "forged.example", "8.8.6.6", 100, ok=False)
    step = site.look()[1]
    assert step["state"] == "wait" and step["untrusted"] and step["ask"] == 0


def test_a_working_sender_that_starts_to_fail(store, site):
    report(store, "8.8.1.7", 100, days=range(6, 40))
    report(store, "9.9.9.9", 100, days=range(6, 40))
    site.look()
    assert "sender-drop" not in keys(store)
    report(store, "9.9.9.9", 100, days=[1, 2, 3])
    with store.db() as db:
        db.execute("INSERT INTO reports (id, domain, policy_domain, org, report_id, begin, end, policy) VALUES (9999,?,?,'x','x',?,?,'{}')",
                   (D, D, int(time.time()) - 2 * DAY, int(time.time()) - DAY))
        db.execute("INSERT INTO records (report, ip, count, dkim_aligned, spf_aligned) VALUES (9999,'8.8.1.7',30,0,0)")
        db.execute("UPDATE reports SET vouched=1")
    step = site.look()[1]
    with store.db() as db:
        f = db.execute("SELECT * FROM findings WHERE key='sender-drop'").fetchone()
    assert f["severity"] == "high" and "mailer.net fell from 100 % to 0 %" in f["text"] and "9.9.9" not in f["text"]
    assert any("now fails" in t for t in step["todo"])
    site.decide("mailer.net", "gateway")
    site.look()
    assert "sender-drop" not in keys(store)


def test_a_new_failing_sender(store, site):
    report(store, "8.8.1.7", 100, days=range(1, 20))
    report(store, "8.8.5.5", 50, ok=False, days=[1, 2, 3])
    site.look()
    assert "sender-new" not in keys(store), "without older reports every sender looks new"
    report(store, "8.8.1.8", 100, days=range(20, 40))
    report(store, "8.8.6.6", 50, ok=False, days=range(1, 40))
    site.look()
    with store.db() as db:
        text = db.execute("SELECT text FROM findings WHERE key='sender-new'").fetchone()["text"]
    assert "8.8.5.0/24 (150 failing mails)" in text and "8.8.6" not in text
    site.decide("8.8.5.0/24", "foreign")
    site.look()
    assert "sender-new" not in keys(store)


def test_repair_names_the_cause(store, site):
    report(store, "8.8.1.7", 50, ok=False, dkim=[("mailer.net", "x", "pass")])
    report(store, "8.8.5.5", 50, ok=False, dkim=[(D, "s1", "fail")])
    report(store, "9.9.9.9", 50, ok=False, spf=[("bounce.other.org", "pass")])
    report(store, "8.8.6.6", 50, ok=False)
    found, _ = site.look()
    for sender, words in {"mailer.net": "signs with mailer.net", "8.8.5.0/24": "no longer fits", "9.9.9.0/24": "uses bounce.other.org",
                          "8.8.6.0/24": "SPF does not allow"}.items():
        assert words in found[sender]["repair"], sender


def test_sender_without_signature(store, site):
    now = int(time.time()) - DAY
    with store.db() as db:
        trusted_report(db, D, {
            "policy_domain": D, "org": "r", "report_id": "x", "begin": now - 86399, "end": now, "policy": {"p": "none"},
            "records": [{"ip": "9.9.9.9", "count": 500, "disposition": "none", "dkim_aligned": False, "spf_aligned": True, "header_from": D,
                         "dkim": [], "spf": [{"domain": D, "scope": "mfrom", "result": "pass"}]}]})
    site.look()
    with store.db() as db:
        assert "sender-spf-only" in {r["key"] for r in db.execute("SELECT key FROM findings")}


def through_spf(store, ip, mails, org="Enterprise Outlook", **more):
    end = int(time.time()) - DAY
    with store.db() as db:
        trusted_report(db, D, {
            "policy_domain": D, "org": org, "report_id": ip + org, "begin": end - 86399, "end": end, "policy": {"p": "none"},
            "records": [{"ip": ip, "count": mails, "disposition": "none", "dkim_aligned": False, "spf_aligned": True, "header_from": D,
                         "dkim": [], "spf": [{"domain": D, "scope": "mfrom", "result": "pass"}], **more}]})


def keys(store):
    with store.db() as db:
        return {r["key"] for r in db.execute("SELECT key FROM findings")}


def test_security_service_that_hands_mail_back_needs_no_signature(store, site):
    through_spf(store, "9.9.9.9", 1000, envelope_to=D)
    found = site.look()[0]["9.9.9.0/24"]
    assert found["check"] and not found["direct"] and found["home"] == found["named"] == 1000 and "sender-spf-only" in keys(store)
    site.decide("9.9.9.0/24", "gateway")
    assert site.look()[0]["9.9.9.0/24"]["gateway"] and "sender-spf-only" not in keys(store)
    through_spf(store, "9.9.9.9", 200, org="google.com")
    assert site.look()[0]["9.9.9.0/24"]["direct"] and "sender-spf-only" in keys(store), "mail to outside receivers still needs DKIM"


def test_known_security_service_is_recognised_only_when_its_mail_passes(store, site, monkeypatch):
    monkeypatch.setitem(senders.GATEWAYS, "mailer.net", ("Example Shield", "seal.example"))
    through_spf(store, "8.8.1.7", 1000)
    found, step = site.look()
    assert found["mailer.net"]["gateway"] and not found["mailer.net"]["check"] and "sender-spf-only" not in keys(store)
    site.decide("mailer.net", "own")
    assert not site.look()[0]["mailer.net"]["gateway"] and "sender-spf-only" in keys(store)
    with store.db() as db:
        db.execute("DELETE FROM decisions")
    report(store, "8.8.1.8", 500, ok=False)
    found, step = site.look()
    assert found["mailer.net"]["ask"] and found["mailer.net"]["guess"] == "gateway" and not found["mailer.net"]["gateway"]


def set_mailbox(store, read):
    with store.db() as db:
        db.execute("UPDATE mailboxes SET last_ok=?, full_scan_at=?, config=?", (read, read, json.dumps({"mailbox": "dmarc@reports.net"})))


def test_unread_mailbox_is_never_shown_as_good(store, site):
    report(store, "8.8.1.7", 100, dkim=[(D, "s1", "pass")])
    set_mailbox(store, int(time.time()) - 2 * DAY)
    site.look()
    with store.db() as db:
        current = state(db.execute("SELECT * FROM domain_state").fetchone())
        assert current["areas"]["mail"]["state"] == "unknown" and "more than a day" in current["areas"]["mail"]["reasons"][0]
        db.execute("UPDATE mailboxes SET last_ok=?", (int(time.time()),))
    assert site.look()[1]["state"] == "ready"


def test_reports_that_go_elsewhere(store, site):
    set_mailbox(store, int(time.time()))
    site.look()
    with store.db() as db:
        found = {r["key"]: r for r in db.execute("SELECT * FROM findings")}
        assert f"rua=mailto:dmarc@{D},mailto:dmarc@reports.net; pct=100" in found["rua-elsewhere"]["record"]
        assert f'{D}._report._dmarc.reports.net. TXT "v=DMARC1"' in found["rua-elsewhere"]["record"]
        db.execute("UPDATE mailboxes SET full_scan_at=NULL")  # still importing
    site.look()
    with store.db() as db:
        assert not db.execute("SELECT 1 FROM findings WHERE key='rua-elsewhere'").fetchone()


def test_daily_chart(store, site):
    report(store, "8.8.1.7", 9000)
    report(store, "8.8.5.5", 3, ok=False, days=[5])
    now = int(time.time())
    with store.db() as db:
        db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES (?,'SPF',?,'[]','[]',?)", (D, D, now - 5 * DAY))
        found = chart.daily(db, D, now)
        assert chart.daily(db, "other.com", now) is None
    assert [p["top"] for p in found["panels"]] == ["10K", "5"] and len(found["marks"]) == 1
    assert sum(t["failed"] for t in found["table"]) == 3 and sum(bool(b["path"]) for b in found["panels"][1]["bars"]) == 1
    assert all(chart.LEFT <= b["x"] <= chart.WIDTH for p in found["panels"] for b in p["bars"])


def test_reports_of_untrusted_reporters_raise_no_alarm(store, site):
    """The same reports raise the alarms once their reporter is trusted."""
    def forged(days, ip, ok, dkim, spf):
        end = int(time.time())
        with store.db() as db:
            for day in days:
                sync.save_report(db, 1, D, {
                    "policy_domain": D, "org": "forger", "report_id": f"{ip}{day}", "begin": end - day * DAY - 86399, "end": end - day * DAY,
                    "policy": {"p": "none"}, "sent_by": "forger.example", "auth": "pass", "records": [
                        {"ip": ip, "count": 200, "disposition": "none", "dkim_aligned": ok and bool(dkim), "spf_aligned": ok, "header_from": D,
                         "dkim": dkim, "spf": spf}]})

    report(store, "8.8.1.7", 100, days=range(1, 40))
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=0")
    forged(range(6, 40), "7.7.7.7", True, [{"domain": D, "selector": "gone", "result": "pass"}], [{"domain": D, "scope": "mfrom", "result": "pass"}])
    forged(range(1, 4), "7.7.7.7", False, [], [])
    forged(range(1, 4), "7.7.8.8", False, [], [])
    found, _ = site.look()
    assert keys(store) == {"dmarc-none"}
    assert found["7.7.7.0/24"]["untrusted"] == found["7.7.7.0/24"]["mails"], "the page still shows and labels them"
    assert "change nothing in DNS" in found["7.7.8.0/24"]["repair"]
    trust(store, ("forger", "forger.example"))
    site.look()
    assert {"spf-misses-sender", "sender-new", "sender-drop"} <= keys(store)


def test_report_under_a_trusted_name_that_fails_dmarc_does_not_count(store, site):
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=0")
    from_reporter(store, "big", "big.example", "8.8.1.7", 100)
    trust(store, ("big", "big.example"))
    from_reporter(store, "big", "big.example", "7.7.7.7", 100, ok=False, days=[2, 4])
    with store.db() as db:
        db.execute("UPDATE reports SET auth='fail' WHERE id IN (SELECT report FROM records WHERE ip='7.7.7.7')")
        assert {g["sender"] for g in senders.groups(db, D, only_trusted=True)} == {"8.8.1.0/24"}
        db.execute("UPDATE reports SET auth='fail'")  # the mail server marks all of them, so the mark says nothing
        assert len(senders.groups(db, D, only_trusted=True)) == 2


def test_without_a_trusted_reporter_nothing_is_called_good(store, site):
    report(store, "8.8.1.7", 100, dkim=[(D, "s1", "pass")])
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=0")
        db.execute("UPDATE reports SET mailbox_id=1")
    site.look()
    with store.db() as db:
        current = state(db.execute("SELECT * FROM domain_state").fetchone())
    assert current["areas"]["mail"]["reasons"] == [checks.UNTRUSTED] and "rua-elsewhere" not in keys(store)


def mixed(store, *parts, good=10000):
    """One provider with good mail and failing parts: (mails, From domain, signing domain, technical sender, own signature broken)"""
    end = int(time.time()) - DAY
    rows = [(good, D, None, None, False, True), *((*p, False) for p in parts)]
    with store.db() as db:
        trusted_report(db, D, {
            "policy_domain": D, "org": "r", "report_id": f"mixed{len(parts)}{good}{parts}", "begin": end - 86399, "end": end, "policy": {"p": "none"},
            "records": [{"ip": "8.8.1.7", "count": n, "disposition": "none", "dkim_aligned": ok, "spf_aligned": False, "header_from": name,
                         "dkim": [{"domain": d, "selector": "x", "result": r} for d, r in ((signed, "pass"), (broken and D, "fail")) if d],
                         "spf": [{"domain": envelope, "scope": "mfrom", "result": "pass"}] if envelope else []}
                        for n, name, signed, envelope, broken, ok in rows]})


def test_large_provider_does_not_hide_a_failing_service(store, site):
    report(store, "8.8.1.7", 10000)
    mixed(store, (2250, f"invoices.{D}", "tenant.org", "bounce.tenant.org", False), (15, D, None, "other.org", False))
    found, step = site.look()
    g = found["mailer.net"]
    assert g["works"] and g["ask"] == 1 and step["ask"] == 1 and step["state"] == "wait", step
    [part] = g["parts"]
    assert (part["from_"], part["signed"], part["envelope"], part["failed"]) == (f"invoices.{D}", ["tenant.org"], ["tenant.org"], 2250)
    site.decide("mailer.net", "foreign")
    assert site.look()[1]["ask"] == 1, "an old decision about the whole provider must not cover it"
    site.decide(part["key"], "own")
    step = site.look()[1]
    assert step["ask"] == 0 and any(f"invoices.{D} through mailer.net" in t for t in step["todo"]) and step["lost"]["own"] == 2250
    site.decide(part["key"], "foreign")
    step = site.look()[1]
    assert step["state"] == "ready" and step["lost"]["foreign"] == 2265
    with store.db() as db:
        effect = trial.effect(db, D, "DMARC", "_dmarc." + D, site.dns.client(), site.dns.client(), "", "")
    assert effect["failing"] == {"foreign": 2265}


def test_scattered_failures_are_collected(store, site):
    report(store, "8.8.1.7", 1000)
    mixed(store, *((9, f"invoices.{D}", None, f"b.s{i}.org", False) for i in range(5)), *((1, f"x{i}.{D}", None, None, False) for i in range(25)))
    [a, b] = site.look()[0]["mailer.net"]["parts"]
    assert (a["from_"], a["failed"], a["various"]) == (f"invoices.{D}", 45, True) and (b["from_"], b["failed"]) == ("", 25)


def test_forwarded_mail_of_a_large_provider(store, site):
    report(store, "8.8.1.7", 1000)
    mixed(store, (600, D, None, "list.org", True), (30, D, None, "tenant.org", False))
    found, _ = site.look()
    assert [p["guess"] for p in found["mailer.net"]["parts"]] == ["forwarder", "own"] and found["mailer.net"]["ask"] == 2
    site.decide("mailer.net", "forwarder")
    assert [p["decision"] for p in site.look()[0]["mailer.net"]["parts"]] == ["forwarder", ""]


def test_drop_of_one_service_inside_a_large_provider(store, site):
    report(store, "8.8.1.7", 10000, days=range(1, 40))
    now = int(time.time())
    with store.db() as db:
        for day in range(1, 40):
            trusted_report(db, D, {
                "policy_domain": D, "org": "r", "report_id": f"news{day}", "begin": now - day * DAY - 86399, "end": now - day * DAY, "policy": {"p": "none"},
                "records": [{"ip": "8.8.1.7", "count": 30, "disposition": "none", "dkim_aligned": day > 4, "spf_aligned": False,
                             "header_from": f"news.{D}", "dkim": [], "spf": []}]})
    site.look()
    with store.db() as db:
        assert f"news.{D} through mailer.net fell" in db.execute("SELECT text FROM findings WHERE key='sender-drop'").fetchone()["text"]


def test_picture_of_one_sender(store, site):
    """The four shares tell a missing signature from one under a foreign name."""
    end = int(time.time())
    with store.db() as db:
        sync.save_report(db, 1, D, {
            "policy_domain": D, "org": "google.com", "report_id": "how", "begin": end - 86399, "end": end, "policy": {"p": "none"}, "records": [
                {"ip": "8.8.7.7", "count": 100, "disposition": "none", "dkim_aligned": False, "spf_aligned": False, "header_from": D,
                 "dkim": [{"domain": "service.net", "result": "fail"}, {"domain": "service.net", "result": "pass"}],
                 "spf": [{"domain": "service.net", "result": "softfail"}]}]})
        found = {g["sender"]: g for g in senders.groups(db, D)}["8.8.7.0/24"]
    assert (found["sealed"], found["dkim"], found["sent"], found["spf"]) == (100, 0, 0, 0)
    assert found["how"].startswith("The signature is valid, but never under your own")


def test_goal_follows_the_use():
    def goal(use, policy, more="", source=D):
        return senders.goal(D, use, {"policy": policy, "from": source, "record": f"v=DMARC1; p={policy}{more}"})
    assert goal("", "none") == "" and goal("people", "none", source="com") == "" and senders.goal(D, "people", None) == ""
    assert goal("people", "none") == "quarantine" and goal("systems", "quarantine") == "reject"
    assert goal("people", "quarantine") == goal("people", "reject") == goal("none", "reject") == "reached"
    assert goal("people", "quarantine", "; t=y") == goal("people", "quarantine", "; pct=50") == "quarantine"


def test_advice_names_the_policy_after_an_spf_change(store, site):
    report(store, "8.8.1.7", 100)
    with store.db() as db:
        db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES (?,'SPF',?,'[]','[]',?)", (D, D, int(time.time()) - DAY))
    step = site.look()[1]
    assert any("last SPF change" in t for t in step["todo"])
    assert step["policy"] and step["target"] and step["old"].startswith(f"_dmarc.{D}. TXT")


def test_a_domain_looks_unused_only_without_any_sign_of_mail(store, site):
    def unused():
        found = site.look()[0]
        with store.db() as db:
            return senders.looks_unused(state(db.execute("SELECT * FROM domain_state").fetchone()), list(found.values()))
    assert unused()
    report(store, "8.8.5.5", 50, ok=False)
    assert unused(), "forged mail says nothing about the owner"
    report(store, "8.8.1.7", 1)
    assert not unused()


def test_page_explains_why_the_two_numbers_of_senders_differ(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from aegis import monitor, web
    server = DnsServer({**healthy(), ("_dmarc." + D, "TXT"): [f'"v=DMARC1; p=none; rua=mailto:dmarc@{D}"']})
    monkeypatch.setattr(monitor, "Dns", lambda _: server.client())
    app = web.create_app(tmp_path / "d", tmp_path / "s")
    with TestClient(app, headers={"Origin": "http://testserver"}) as c:
        c.post("/setup", data={"code": app.state.setup_code, "name": "admin", "password": "long enough pw"})
        store = app.state.store
        c.post("/domains", data={"name": D})
        report(store, "8.8.5.5", 50, ok=False)
        report(store, "5.5.5.5", 50, ok=False)
        while senders.look_up(store, server.client):
            pass
        for _ in range(100):
            if "What to fix" in (text := c.get(f"/domains/{D}").text):
                break
            time.sleep(0.1)
        assert "2 senders need your decision" in text and "In all reports" not in text
        with store.db() as db:
            db.execute("UPDATE reports SET vouched=0 WHERE id IN (SELECT report FROM records WHERE ip='5.5.5.5')")
        text = c.get(f"/domains/{D}").text
        assert "Decide about 1 sender<" in text and "In all reports, 2 senders need your decision. 1 of them counts only" in text
        r = c.post(f"/domains/{D}/senders", data={"sender": "8.8.5.0/24", "decision": "foreign"})
        assert f"8.8.5.0/24 is now marked: {senders.DECISIONS['foreign']}" in r.text
        both = ["8.8.5.0/24", "5.5.5.0/24"]
        assert "2 senders are now marked: Ours" in c.post(f"/domains/{D}/senders", data={"sender": both, "decision": "own"}).text
        assert c.post(f"/domains/{D}/senders", data={"sender": [*both, "unknown.net"], "decision": "foreign"}).status_code == 400
        assert c.post(f"/domains/{D}/senders", data={"decision": "own"}).status_code == 400
        with store.db() as db:
            assert {(r["sender"], r["decision"]) for r in db.execute("SELECT * FROM decisions")} == {(s, "own") for s in both}, "one wrong sender changes nothing"
        assert "The decisions about 2 senders were undone" in c.post(f"/domains/{D}/senders", data={"sender": both, "decision": "undo"}).text
        text = c.get(f"/domains/{D}?policy=reject").text
        assert 'id="map"' in text and "failing mails would be refused" in text and "AEGIS publishes nothing" in text
    server.close()
