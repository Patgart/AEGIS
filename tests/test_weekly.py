import json
import time

import pytest
import servers
from conftest import trusted_report
from test_alerts import config, finding, read

from aegis import alerts, net, status, weekly
from aegis.connectors.base import StepError

D, DAY = "example.com", 86400
MONDAY = 1767571200 + 6 * 3600  # 2026-01-05 06:00 UTC


def report(domain=D, rid="r1", fail=0):
    begin = int(time.time()) // DAY * DAY - 2 * DAY
    row = {"ip": "192.0.2.1", "count": 90, "disposition": "none", "spf_aligned": True, "dkim_aligned": True, "header_from": domain, "dkim": [], "spf": []}
    return {"org": "receiver.example", "report_id": rid, "begin": begin, "end": begin + DAY - 1, "policy_domain": domain, "policy": {"p": "none"},
            "records": [row] + ([{**row, "ip": "192.0.2.9", "count": fail, "spf_aligned": False, "dkim_aligned": False}] if fail else [])}


def domain(db, name=D, policy="none", checked=None):
    db.execute("INSERT INTO domains (name, added_at) VALUES (?, 1)", (name,))
    result = {"areas": {"forgery": {"state": "warn", "text": "x"}}, "facts": {"dmarc": {"policy": policy, "record": f"v=DMARC1; p={policy}", "from": name}, "in_spf": []}, "internal": False}
    db.execute("INSERT OR REPLACE INTO domain_state (domain, checked_at, result) VALUES (?,?,?)", (name, checked or int(time.time()), json.dumps(result)))


@pytest.fixture
def smtp(monkeypatch):
    monkeypatch.setattr(net, "check_host", lambda *_: None)
    s = servers.SmtpServer()
    yield s
    s.close()


def test_when_it_is_due():
    assert weekly.last_date(0, MONDAY) == MONDAY and weekly.last_date(0, MONDAY - 1) == MONDAY - 7 * DAY
    assert weekly.last_date(6, MONDAY) == MONDAY - DAY and weekly.last_date(1, MONDAY) == MONDAY - 6 * DAY


def test_text(store):
    with store.db() as db:
        assert weekly.compose(db, None, "") is None
        domain(db)
        domain(db, "calm.example", "reject")
        trusted_report(db, D, report(fail=10))
        db.execute("INSERT INTO findings (domain, key, area, severity, title, text, fix, record, since, seen) VALUES (?,?,?,?,?,?,?,?,?,?)", (D, "k", "mail", "high", "A big problem", "t", "f", "", 1, 1))
        db.execute("INSERT INTO findings (domain, key, area, severity, title, text, fix, record, since, seen) VALUES (?,?,?,?,?,?,?,?,?,?)", (D, "m", "mail", "medium", "A small one", "t", "f", "", 1, 1))
        db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at, outcome) VALUES (?,?,?,?,?,?,?)",
                   (D, "SPF", D, "[]", "[]", int(time.time()) - 20 * DAY, '{"state": "harm"}'))
        subject, text = weekly.compose(db, None, "https://aegis.example")
    assert subject == "AEGIS weekly status: 1 serious problem"
    assert "90.0 % of 100 mails" in text and "High: A big problem" in text and "A small one" not in text and "1 medium point" in text
    assert "SPF of example.com, since then, fewer mails pass DMARC" in text and "https://aegis.example" in text
    assert text.index("NEEDS YOU") < text.index(D) < text.index("NOTHING TO DO NOW") < text.index("calm.example")
    for word in ("mailbox", "version", "running"):
        assert word not in text.lower(), "the mail is about the domains only"


def test_a_newer_version_is_named_for_administrators(store, smtp, monkeypatch):
    clock = [MONDAY - DAY]
    monkeypatch.setattr(weekly, "now", lambda: clock[0])
    with store.db() as db:
        domain(db)
        db.execute("INSERT INTO users (name, password_hash, role, email, weekly) VALUES ('eve','x','user','eve@example.com',1)")
        db.execute("INSERT INTO claims (user_id, domain, code, created_at, proven_at) VALUES (1, 'example.com', 'c', 1, 2)")
    alerts.save(store, config(smtp))
    store.set_setting("version_seen", '{"version": "99.0.0"}')
    weekly.run(store, alerts.settings(store), alerts.send)
    for look, named in (("on", {"admin@example.com"}), ("off", set())):
        store.set_setting("version_check", look)
        smtp.mails.clear()
        clock[0] += 7 * DAY
        weekly.run(store, alerts.settings(store), alerts.send)
        assert len(smtp.mails) == 2 and {read(m)[0]["To"] for m in smtp.mails if "99.0.0" in read(m)[1]} == named


def test_people_get_their_domains_once_a_week(store, smtp, monkeypatch):
    clock = [MONDAY - 3 * DAY]
    monkeypatch.setattr(weekly, "now", lambda: clock[0])
    with store.db() as db:
        domain(db)
        domain(db, "other.example")
        db.execute("INSERT INTO users (name, password_hash, role, email, weekly) VALUES ('eve','x','member','eve@example.com',1)")
        db.execute("INSERT INTO users (name, password_hash, role, email, weekly) VALUES ('bob','x','member','bob@example.com',0)")
        db.execute("INSERT INTO claims (user_id, domain, code, created_at, proven_at) VALUES (1, 'other.example', 'c', 1, 2)")
    alerts.save(store, config(smtp))

    def run():
        smtp.mails.clear()
        weekly.run(store, alerts.settings(store), alerts.send)
        return {read(m)[0]["To"]: read(m)[1] for m in smtp.mails}

    assert run() == {}, "the first mail waits for the regular day"
    clock[0] = MONDAY + 5
    mails = run()
    assert set(mails) == {"admin@example.com", "eve@example.com"}
    assert "example.com" not in mails["eve@example.com"].replace("eve@example.com", "") and "other.example" in mails["eve@example.com"]
    assert run() == {}
    clock[0] += 7 * DAY
    smtp.refuse = True
    with pytest.raises(StepError):
        run()
    smtp.refuse = False
    assert len(run()) == 2 and run() == {}, "a failed mail is sent later, once"
    store.set_setting("weekly", '{"on": false, "day": 0}')
    clock[0] += 7 * DAY
    assert set(run()) == {"eve@example.com"}


def test_a_failing_weekly_mail_does_not_stop_alerts(store, smtp, monkeypatch):
    alerts.save(store, config(smtp))
    monkeypatch.setattr(weekly, "run", lambda *_: (_ for _ in ()).throw(StepError("x", "no", "")))
    finding(store)
    alerts.Alerter(store).run()
    alerts.Alerter(store).run()
    assert len(smtp.mails) == 1


def test_next_step_words():
    base = {"checked": True, "internal": False, "findings": [], "acknowledged": [], "step": None}
    say = lambda **more: status.next_step({**base, **more})  # noqa: E731
    step = {"state": "ready", "policy": "none", "target": "quarantine", "ask": 0, "untrusted": False, "todo": []}
    assert say(step=step) == ("act", "Ready: the policy can change from none to quarantine.")
    assert say(step={**step, "state": "wait", "ask": 1, "todo": ["Wait."]})[1] == "Not ready for quarantine yet. Decide about 1 sender. 1 more point is open."
    assert say(findings=[{"key": "dmarc-missing"}])[0] == "act" and say(checked=False)[0] == "none"
