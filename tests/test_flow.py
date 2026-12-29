import time

import pytest
from conftest import trusted_report

from aegis import flow, origin, sync

D = "example.com"


@pytest.fixture
def owners(monkeypatch):
    known = {"8.8.1.7": ("Alpha Net", "AS1", "Ireland"), "8.8.1.8": ("Alpha Net", "AS9", "Germany"), "8.8.5.5": ("Beta", "AS2", "Germany")}
    monkeypatch.setattr(origin, "of", lambda ip: origin.Origin(*known.get(ip, ())))


def report(store, ip, mails, org="r", ok=True, age=2):
    end = int(time.time()) - age * 86400
    with store.db() as db:
        trusted_report(db, D, {
            "policy_domain": D, "org": org, "report_id": f"{ip}{org}{ok}", "begin": end - 86399, "end": end, "policy": {"p": "none"},
            "records": [{"ip": ip, "count": mails, "disposition": "none", "dkim_aligned": ok, "spf_aligned": False, "header_from": D, "dkim": [], "spf": []}]})


def read(store):
    with store.db() as db:
        found = flow.networks(db, D, int(time.time()))
    return found, flow.picture(D, found)


def test_the_file_of_parsedmarc_names_network_and_country():
    assert origin.of("8.8.8.8") == ("Google LLC", "AS15169", "United States")
    assert origin.of("10.0.0.1") == origin.of("nonsense") == ("", "", "")
    assert origin.as_of() > "2025"


def test_without_the_file_everything_still_works(monkeypatch):
    monkeypatch.setattr(origin, "_file", lambda: None)
    assert origin.of("8.8.4.4") == ("", "", "") and origin.as_of() == ""
    origin.of.cache_clear()


def test_mail_is_counted_by_network_sender_and_reporter(store, owners):
    sync.add_domain(store, D)
    with store.db() as db:
        db.execute("INSERT INTO hosts VALUES ('8.8.1.7','out.mailer.net',0)")
    report(store, "8.8.1.7", 100, "big")
    report(store, "8.8.1.8", 40, "big", ok=False)
    report(store, "8.8.5.5", 10, "small")
    report(store, "1.2.3.4", 1, "small", ok=False)
    report(store, "8.8.5.5", 999, "old", age=45)
    found, picture = read(store)
    assert [(n["name"], n["mails"], n["passed"], n["dkim"], n["spf"], n["count"]) for n in found] == [
        ("Alpha Net", 140, 100, 100, 0, 2), ("Beta", 10, 10, 10, 0, 1), (flow.UNKNOWN, 1, 0, 0, 0, 1)]
    assert [s["sender"] for s in found[0]["senders"]] == ["mailer.net", "8.8.1.0/24"] and found[0]["countries"] == ["Ireland", "Germany"]
    assert found[0]["numbers"] == ["AS1", "AS9"]
    tips = [b["tip"] for b in picture["bands"]]
    assert "Alpha Net to big: 40 mails fail DMARC" in tips and "example.com to Alpha Net: 100 mails pass DMARC" in tips
    assert not any("0 mails" == t.split(": ")[1][:7] for t in tips)


def test_many_networks_and_reporters_are_collected(store, monkeypatch):
    monkeypatch.setattr(origin, "of", lambda ip: origin.Origin("N" + ip, ip, ""))
    sync.add_domain(store, D)
    for i in range(12):
        report(store, f"8.8.{i}.1", 100 - i, f"org{i}")
    _, picture = read(store)
    names = [b["name"] for b in picture["boxes"]]
    assert len(names) == 1 + flow.NETWORKS + flow.REPORTERS
    assert "6 other networks" in names and "6 other reporters" in names
    for x in {b["x"] for b in picture["boxes"]}:  # no mail is lost between the columns
        assert sum(b["mails"] for b in picture["boxes"] if b["x"] == x) == sum(100 - i for i in range(12))


def test_exactly_as_many_as_fit_are_not_collected(store, monkeypatch):
    monkeypatch.setattr(origin, "of", lambda ip: origin.Origin("N" + ip, ip, ""))
    sync.add_domain(store, D)
    for i in range(flow.NETWORKS):
        report(store, f"8.8.{i}.1", 5, f"org{i}")
    assert not any("other" in b["name"] for b in read(store)[1]["boxes"])


def test_no_reports_no_picture(store):
    sync.add_domain(store, D)
    assert read(store) == ([], None)


def test_internal_addresses_of_exchange_online_are_one_sender(store):
    sync.add_domain(store, D)
    for i in ("2603:10a6:10:5bb::33", "2603:10a6:158:400::138", "2603:10b6:140::30e"):
        report(store, i, 5)
    found, _ = read(store)
    assert [(n["name"], n["numbers"]) for n in found] == [("Microsoft Corporation", ["AS8075"])]
    assert [(s["sender"], s["count"]) for s in found[0]["senders"]] == [("2603:1000::/24", 3)]


def test_small_networks_are_set_apart():
    found = [{"mails": m} for m in (100000, 500, 90, 3)]
    assert flow.split(found) == (found[:2], found[2:])
    assert len(flow.split([{"mails": 5}] * 30)[0]) == flow.LARGE and flow.split([]) == ([], [])


def test_long_names_fit_into_their_box():
    assert flow._shorten("Telefonica") == "Telefonica" and flow._shorten("unknown-reporter.example") == "unknown-reporter.example"
    assert flow._shorten("CANON BUSINESS PROCESS SERVICES") == "CANON BUSINESS PR…"
