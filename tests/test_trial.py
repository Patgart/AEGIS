import time

import pytest
from conftest import connect_mailbox, trusted_report
from dnsserver import DnsServer, healthy

from aegis import sync, trial

D = "example.com"
SPF = "v=spf1 mx ip4:9.9.9.0/24 -all"


def report(store, ip, mails, dkim=(), spf=(), sender=D):
    end = int(time.time()) - 86400
    good = [any(d == D or d.endswith("." + D) for d, *_, r in side if r == "pass") for side in (dkim, spf)]
    with store.db() as db:
        trusted_report(db, D, {
            "policy_domain": D, "org": "r", "report_id": ip, "begin": end - 86399, "end": end, "policy": {"p": "none"},
            "records": [{"ip": ip, "count": mails, "disposition": "none", "dkim_aligned": good[0], "spf_aligned": good[1], "header_from": sender,
                         "dkim": [{"domain": d, "selector": s, "result": r} for d, s, r in dkim],
                         "spf": [{"domain": d, "scope": "mfrom", "result": r} for d, r in spf]}]})


@pytest.fixture
def attempt(store):
    zone = healthy()
    zone["_dmarc." + D, "TXT"] = [f'"v=DMARC1; p=none; rua=mailto:dmarc@{D}"']
    server = DnsServer(zone)
    sync.add_domain(store, D)
    connect_mailbox(store)
    report(store, "9.9.9.1", 100, spf=[(D, "pass")])  # only SPF
    report(store, "9.9.9.2", 200, dkim=[(D, "s1", "pass")], spf=[(D, "pass")])
    report(store, "8.8.4.5", 30, spf=[(D, "pass")])  # the MX
    report(store, "7.7.7.7", 40, spf=[(D, "fail")])
    report(store, "6.6.6.6", 50, spf=[("other.org", "pass")])

    def run(kind, name, text):
        return trial.run(store, server.client(), lambda _: "no", D, kind, name, trial.clean(kind, text))

    run.server, run.store = server, store
    yield run
    server.close()


def test_present_record(attempt):
    r = attempt("SPF", D, SPF)
    assert r["same"] and r["verdict"][0] == "info" and not r["new"] and not r["solved"]
    assert (r["mail"]["mails"], r["mail"]["before"], r["mail"]["after"]) == (420, 330, 330)


def test_spf_loses_a_sender(attempt):
    r = attempt("SPF", D, "v=spf1 mx -all")
    assert r["verdict"][0] == "bad" and r["mail"]["after"] == 230
    assert [(s["sender"], s["mails"]) for s in r["mail"]["lost"]] == [("9.9.9.0/24", 100)]
    assert "spf-misses-sender" in {f["key"] for f in r["new"]}


def test_spf_gains_a_sender(attempt):
    r = attempt("SPF", D, f'{D}. 300 IN TXT "v=spf1 mx ip4:9.9.9.0/24 " "ip4:7.7.7.7 -all"')
    assert r["verdict"][0] == "good" and r["mail"]["gained"][0]["mails"] == 40 and not r["mail"]["lost"]


def test_unreadable_include_is_not_called_safe(attempt):
    attempt.server.records["gone.net", "FAIL"] = [""]
    r = attempt("SPF", D, "v=spf1 include:gone.net -all")
    assert r["verdict"][0] != "good" and r["mail"]["unclear"] == 130


def test_mx_changes_also_spf(attempt):
    attempt.server.records["mx.new.net", "A"] = ["8.8.4.9"]
    r = attempt("MX", D, "10 mx.new.net")
    assert [s["mails"] for s in r["mail"]["lost"]] == [30]
    assert {f["key"] for f in attempt("MX", D, "10 missing.new.net")["new"]} >= {"dead:mx:missing.new.net"}


def test_report_address_in_another_domain(attempt):
    r = attempt("DMARC", "_dmarc." + D, "v=DMARC1; p=none; rua=mailto:x@reports.net")
    assert r["permissions"][0]["record"] == f'{D}._report._dmarc.reports.net. TXT "v=DMARC1"' and r["permissions"][0]["state"] == "missing"
    assert not attempt("DMARC", "_dmarc." + D, f"v=DMARC1; p=none; rua=mailto:x@{D}")["permissions"]


def test_policy(attempt):
    name = "_dmarc." + D
    r = attempt("DMARC", name, f"v=DMARC1; p=quarantine; rua=mailto:dmarc@{D}")
    assert r["policies"] == ["none", "quarantine"] and r["verdict"][0] == "warn" and "90 mails" in r["verdict"][1]
    assert [f["key"] for f in r["solved"]] == ["dmarc-none"]
    with attempt.store.db() as db:
        db.executemany("INSERT INTO decisions VALUES (?,?,'foreign','x',1)", [(D, "7.7.7.0/24"), (D, "6.6.6.0/24")])
    assert attempt("DMARC", name, f"v=DMARC1; p=quarantine; rua=mailto:dmarc@{D}")["verdict"][0] == "good"
    assert attempt("DMARC", name, "")["verdict"][0] == "bad"


def test_strict_alignment(attempt):
    report(attempt.store, "9.9.9.3", 60, spf=[(f"bounce.{D}", "pass")])
    r = attempt("DMARC", "_dmarc." + D, f"v=DMARC1; p=none; aspf=s; rua=mailto:dmarc@{D}")
    assert sum(s["mails"] for s in r["mail"]["lost"]) == 60


def test_dkim(attempt):
    name = "s1._domainkey." + D
    report(attempt.store, "5.5.5.5", 70, dkim=[(D, "s1", "pass")])
    assert sum(s["mails"] for s in attempt("DKIM", name, "")["mail"]["lost"]) == 70
    r = attempt("DKIM", name, "v=DKIM1; p=OTHER")
    assert r["mail"]["unclear"] == 70 and not r["mail"]["lost"] and r["verdict"][0] == "warn"


def test_nothing_is_stored(attempt):
    with attempt.store.db() as db:
        before = list(db.iterdump())
    attempt("SPF", D, "v=spf1 -all")
    with attempt.store.db() as db:
        assert list(db.iterdump()) == before


@pytest.mark.parametrize("kind,text", [("MX", "mail.example.com"), ("MX", "10 -bad-"), ("SPF", "a\0b"), ("SPF", "x" * 9000), ("MX", "10 a.example.com\n" * 21)])
def test_bad_input(kind, text):
    with pytest.raises(ValueError):
        trial.clean(kind, text)


def test_no_mail_server():
    assert trial.clean("MX", "0 .") == ["0 ."]
