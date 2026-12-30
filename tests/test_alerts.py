import email
import email.policy
import json

import pytest
import servers
from conftest import connect_mailbox

from aegis import alerts, net, sync
from aegis.connectors import graph
from aegis.connectors.base import StepError

D = "example.com"


@pytest.fixture
def smtp(monkeypatch):
    monkeypatch.setattr(net, "check_host", lambda *_: None)
    s = servers.SmtpServer()
    yield s
    s.close()


def config(server, **more):
    return {"server": "localhost", "port": str(server.port), "security": "none", "username": "", "password": "", "ca": "",
            "any_name": "", "sender": "aegis@example.com", "recipient": "admin@example.com", "url": "http://localhost:8080", **more}


def finding(store, key="k", severity="high", confirmed=True, domain=D):
    with store.db() as db:
        db.execute("INSERT OR REPLACE INTO findings (domain, key, area, severity, title, text, fix, record, since, seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (domain, key, "mail", severity, f"Title {key}", "Text ü", "Fix", "", 1000, 1000))
        db.execute("INSERT OR REPLACE INTO domain_state (domain, checked_at) VALUES (?,?)", (domain, 2000 if confirmed else 1000))


def read(raw):
    m = email.message_from_bytes(raw, policy=email.policy.default)
    return m, m.get_content()


def test_one_mail_per_change(store, smtp):
    alerter = alerts.Alerter(store)
    finding(store, "a")
    alerter.run()
    assert smtp.mails == []  # not configured
    alerts.save(store, config(smtp))
    finding(store, "b", "critical")
    finding(store, "m", "medium")
    alerter.run()
    alerter.run()
    assert len(smtp.mails) == 1
    m, text = read(smtp.mails[0])
    assert m["Subject"] == "AEGIS: 1 critical, 1 high problems" and m["To"] == "admin@example.com"
    assert text.index("Title b") < text.index("Title a") and "Title m" not in text and "Text ü" in text
    finding(store, "a", "critical")
    alerter.run()
    assert "Title a" in read(smtp.mails[1])[1] and "Title b" not in read(smtp.mails[1])[1]
    with store.db() as db:
        db.execute("DELETE FROM findings WHERE key='a'")
    alerter.run()
    alerter.run()
    assert len(smtp.mails) == 3 and read(smtp.mails[2])[0]["Subject"] == "AEGIS: 1 resolved"


def test_unconfirmed_finding_waits_and_is_not_resolved(store, smtp):
    alerts.save(store, config(smtp))
    alerter = alerts.Alerter(store)
    finding(store, "a", confirmed=False)
    alerter.run()
    assert smtp.mails == []
    finding(store, "a")
    alerter.run()
    finding(store, "a", confirmed=False)
    alerter.run()
    assert len(smtp.mails) == 1


def test_failed_sending_is_shown_and_repeated(store, smtp):
    alerts.save(store, config(smtp))
    alerter = alerts.Alerter(store)
    finding(store)
    smtp.refuse = True
    alerter.run()
    assert "refused the message" in json.loads(store.setting("alert_error"))["text"]
    smtp.refuse = False
    alerter.run()
    assert len(smtp.mails) == 1 and not store.setting("alert_error")


def test_removed_domain_sends_nothing(store, smtp):
    alerts.save(store, config(smtp))
    alerter = alerts.Alerter(store)
    sync.add_domain(store, D)
    finding(store)
    alerter.run()
    sync.remove_domain(store, D)
    alerter.run()
    assert len(smtp.mails) == 1


def test_lost_mailbox_and_certificate(store, smtp):
    alerts.save(store, config(smtp))
    old, cert = alerts.now() - 7200, graph.new_certificate()
    with store.db() as db:
        db.execute("INSERT INTO mailboxes (name, kind, config, secret, enabled, last_ok, last_error) VALUES ('Box','ews','{}',?,1,?,?)",
                   (store.encrypt({"password": "x"}), old, json.dumps({"step": "s", "text": "No answer.", "detail": ""})))
        db.execute("INSERT INTO mailboxes (name, kind, config, secret, enabled, last_ok) VALUES ('Cloud','graph','{}',?,1,?)",
                   (store.encrypt(cert), alerts.now()))
    alerter = alerts.Alerter(store)
    alerter.run()
    assert "Box is not being read" in read(smtp.mails[0])[1] and "Cloud" not in read(smtp.mails[0])[1]
    for days, count in ((59, 2), (40, 2), (29, 3), (20, 3), (6, 4)):
        with store.db() as db:
            db.execute("UPDATE mailboxes SET secret=? WHERE name='Cloud'",
                       (store.encrypt({**cert, "expires": alerts.now() + days * 86400 + 60}),))
        alerter.run()
        assert len(smtp.mails) == count, days
    with store.db() as db:
        db.execute("UPDATE mailboxes SET last_error=NULL WHERE name='Box'")
    alerter.run()
    assert "RESOLVED" in read(smtp.mails[-1])[1]


@pytest.mark.parametrize("starttls", [True, False])
def test_encryption_and_sign_in(tmp_path, monkeypatch, starttls):
    monkeypatch.setattr(net, "check_host", lambda *_: None)
    path, pem, _ = servers.make_cert(tmp_path)
    s = servers.SmtpServer(path, starttls, "right")
    c = config(s, security="starttls" if starttls else "tls", ca=pem, username="u", password="right")
    alerts.send(c, "a@example.com", "s", "t")
    assert len(s.mails) == 1
    for change, step in (({"ca": ""}, "tls"), ({"password": "wrong"}, "sign-in")):
        with pytest.raises(StepError) as e:
            alerts.send({**c, **change}, "a@example.com", "s", "t")
        assert e.value.step == step
    s.close()


def test_missing_starttls_is_refused(smtp):
    with pytest.raises(StepError, match="does not offer"):
        alerts.send(config(smtp, security="starttls"), "a@example.com", "s", "t")
    assert smtp.mails == []


def test_a_further_change_is_not_called_resolved(store, smtp):
    alerts.save(store, config(smtp))
    alerter = alerts.Alerter(store)
    finding(store, "change-ns:1")
    alerter.run()
    with store.db() as db:
        db.execute("DELETE FROM findings")
    finding(store, "change-ns:2", confirmed=False)
    alerter.run()
    finding(store, "change-ns:2")
    alerter.run()
    assert len(smtp.mails) == 2 and "RESOLVED" not in read(smtp.mails[1])[1]
    with store.db() as db:
        db.execute("DELETE FROM findings")
    alerter.run()
    assert "RESOLVED" in read(smtp.mails[2])[1]


def test_mailbox_without_a_trusted_reporter_is_announced(store):
    now = alerts.now()
    connect_mailbox(store)
    sync.add_domain(store, D)
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=0")
        assert not alerts.system_items(store)
        sync.save_report(db, 1, D, {"policy_domain": D, "org": "r", "report_id": "1", "begin": now - 9, "end": now, "policy": {}, "records": []})
    assert [i["key"] for i in alerts.system_items(store)] == ["mailbox-trust:1"]
    with store.db() as db:
        db.execute("INSERT INTO reporters VALUES (1,'r','')")
    assert not alerts.system_items(store)
