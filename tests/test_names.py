import json
import time

import pytest
from conftest import trusted_report
from dnsserver import DnsServer, healthy
from test_checks import found, run
from test_web import admin, client  # noqa: F401  fixtures
from test_weekly import report

from aegis import checks, monitor, names, senders, sync
from aegis.checks import Reports
from aegis.web_fetch import FetchError

D = "example.com"
BIND = """$ORIGIN example.com.
$TTL 3600
@   IN SOA ns1.example.net. root.example.net. 1 2 3 4 5
    IN NS ns1.example.net.
    IN MX 10 mail
mail IN A 192.0.2.1
     IN AAAA 2001:db8::1
shop IN CNAME shops.example.net.
*.wild IN A 192.0.2.2
_dmarc IN TXT "v=DMARC1; p=none"
sub IN NS ns1.other.example.
"""


@pytest.fixture
def server():
    s = DnsServer(healthy())
    yield s
    s.close()


@pytest.mark.parametrize("text", [
    BIND, BIND.replace("$ORIGIN example.com.\n", ""),
    "Name,Type,Value\nshop,CNAME,x.example.net\nsub.example.com,NS,ns1\nmail.example.com.,A,192.0.2.1\n@,A,192.0.2.1\nbad name here\n",
    '"shop"\t"CNAME"\t"x"\nsub 3600 IN NS ns1.\nmail A 192.0.2.1\nother.org. A 192.0.2.1'])
def test_names_from_a_zone(text):
    assert names.from_zone(text, D) == ["shop.example.com", "sub.example.com", "mail.example.com"]


def test_zone_without_names_and_hostile_ones():
    for text in ("", "hello", "$INCLUDE /etc/passwd", "$GENERATE 1-100000000 a$ A 192.0.2.1", "\x00" * 1000):
        with pytest.raises(ValueError):
            names.from_zone(text, D)


def test_zone_is_added_to_the_names(admin, monkeypatch):  # noqa: F811
    sync.add_domain(admin.app_.state.store, D)
    with admin.app_.state.store.db() as db:
        db.execute("INSERT INTO domain_state (domain, due, checked_at, result) VALUES (?,?,1,?)", (D, 2**40, json.dumps({"areas": {}, "facts": {}, "internal": False})))
    text = admin.post(f"/domains/{D}/zone", data={"zone": BIND}).text
    assert "3 new names were added, 0 were known" in text
    assert "0 new names were added, 3 were known" in admin.post(f"/domains/{D}/zone", data={"zone": BIND}).text
    assert "No name below" in admin.post(f"/domains/{D}/zone", data={"zone": "x"}).text
    big = "\n".join(f"n{i} A 192.0.2.1" for i in range(20_000)) + "\nlast CNAME x.example.net."
    assert len(big) > 200_000 and "names are left out" in admin.post(f"/domains/{D}/zone", data={"zone": big}).text
    with admin.app_.state.store.db() as db:
        kept = {r[0] for r in db.execute("SELECT name FROM extra_names")}
    assert len(kept) == names.MAX_EXTRA and f"last.{D}" in kept
    assert admin.post(f"/domains/{D}/names", data={"names": "x" * 300_000}).status_code == 413


def test_certificate_logs_only_when_switched_on(store, monkeypatch):
    asked, clock = [], [1_800_000_000]
    answer = [{"name_value": "*.shop.example.com\nold.example.com", "common_name": "example.com", "not_after": "2020-01-01"},
              {"name_value": "New.example.com\nother.org", "common_name": None, "not_after": "2026-01-01"}]

    def fetch(_, url, *a, **k):
        asked.append(url)
        if isinstance(answer, Exception):
            raise answer
        return 200, json.dumps(answer).encode()

    monkeypatch.setattr(names, "fetch", fetch)
    monkeypatch.setattr(names, "now", lambda: clock[0])
    sync.add_domain(store, D)
    assert not names.look(store, None) and asked == []
    store.set_setting("certificate_logs", "on")
    assert names.look(store, None) and not names.look(store, None) and asked == ["https://crt.sh/?q=%25.example.com&output=json&deduplicate=Y"]
    with store.db() as db:
        assert monitor.gather(db, D).logged == [f"new.{D}", f"old.{D}", f"shop.{D}"]
    clock[0] += names.WEEK
    asked.clear()
    whole = fetch
    monkeypatch.setattr(names, "fetch", lambda _, url, *a, **k: whole(_, url) if "exclude=expired" in url else (502, b""))
    assert names.look(store, None) and len(asked) == 1, "when the service cannot answer everything, ask only for valid certificates"
    clock[0] += names.WEEK
    monkeypatch.setattr(names, "fetch", fetch)
    answer = FetchError("busy")
    assert names.look(store, None)
    with store.db() as db:
        row = db.execute("SELECT * FROM log_looks").fetchone()
        assert row["error"] == "busy" and row["at"] == clock[0] - names.WEEK and row["due"] == clock[0] + names.AGAIN
        assert len(monitor.gather(db, D).logged) == 3, "the names stay when the service fails"
    store.set_setting("certificate_logs", "off")
    with store.db() as db:
        assert monitor.gather(db, D).logged == []


def test_logged_names_are_checked(server):
    server.records[f"old.{D}", "CNAME"] = ["gone.example.org."]
    assert found(run(server, Reports(logged=[f"old.{D}"]))).keys() == {f"dead:alias:old.{D}"}


def test_a_dead_server_does_not_hold_up_many_names(server):
    for i in range(40):
        server.records[f"s{i}.{D}", "FAIL"] = []
    r = run(server, extra_names=[f"s{i}.{D}" for i in range(40)])
    assert "of" in r.unknown["names"][0] and len([1 for n, k in server.asked if k == "CNAME" and n.startswith("s")]) < 40


@pytest.mark.parametrize("record,now,state", [
    ("v=DMARC1; p=none; rua=mailto:dmarc@example.com", "none", "ready"), ("v=DMARC1; p=quarantine; rua=mailto:dmarc@example.com", "quarantine", "ready"),
    ("v=DMARC1; p=reject; rua=mailto:dmarc@example.com", "reject", "done"), ("v=DMARC1; p=none; np=reject; rua=mailto:dmarc@example.com", "reject", "done"),
    ("v=DMARC1; p=reject; sp=none; rua=mailto:dmarc@example.com", "none", "ready")])
def test_np(server, record, now, state):
    server.records[f"_dmarc.{D}", "TXT"] = [f'"{record}"']
    fact = run(server, Reports(days=20)).facts["np"]
    assert (fact["now"], fact["state"]) == (now, state)


def test_np_names_what_would_be_refused(server):
    server.records[f"_dmarc.{D}", "TXT"] = ['"v=DMARC1; p=none; rua=mailto:dmarc@example.com"']
    froms = [(f"app.{D}", 10, 4), (f"www.{D}", 10, 4), (f"fine.{D}", 10, 0), ("bad name", 1, 1)]
    fact = run(server, Reports(days=20, froms=froms)).facts["np"]
    assert fact["state"] == "look" and fact["names"] == [{"name": f"app.{D}", "mails": 10, "failed": 4}]
    assert run(server, Reports(days=3)).facts["np"]["state"] == "wait"
    server.records[f"*.{D}", "CNAME"] = ["www.example.com."]
    assert run(server, Reports(days=20, froms=froms)).facts["np"]["state"] == "wildcard"


def test_np_record():
    assert senders.record_with_np("v=DMARC1; p=none; sp=none; np=none; rua=mailto:a@b.example;") == "v=DMARC1; p=none; sp=none; np=reject; rua=mailto:a@b.example"
    assert senders.record_with_np("v=DMARC1;p=none") == "v=DMARC1; p=none; np=reject"


def test_np_on_the_page(admin):  # noqa: F811
    store = admin.app_.state.store
    sync.add_domain(store, D)
    r = report()
    r["records"].append({**r["records"][0], "header_from": f"App.{D}.", "count": 7, "spf_aligned": False, "dkim_aligned": False})
    with store.db() as db:
        trusted_report(db, D, r)
        assert monitor.gather(db, D).froms == [(f"app.{D}", 7, 7)]
        facts = {"dmarc": {"policy": "none", "record": "v=DMARC1; p=none", "from": D}, "np": {"now": "none", "state": "look", "names": [{"name": f"app.{D}", "mails": 7, "failed": 7}]}}
        db.execute("INSERT INTO domain_state (domain, due, checked_at, result) VALUES (?,?,?,?)",
                   (D, 2**40, int(time.time()), json.dumps({"areas": {a: {"state": "ok", "text": "OK", "reasons": []} for a in checks.AREAS}, "facts": facts, "internal": False})))
    text = admin.get(f"/domains/{D}").text
    assert "Protect invented subdomains" in text and "app.example.com, 7 failing mails" in text and "np=reject" in text and "<ins>" in text
