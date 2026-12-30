import json
import time

import pytest
from conftest import trusted_report
from test_alerts import config, smtp  # noqa: F401  fixture
from test_alerts import finding as alert_finding
from test_monitor import rows, watched  # noqa: F401  fixture
from test_users import site  # noqa: F401  fixture
from test_web import admin, client  # noqa: F401  fixtures
from test_weekly import domain, report

from aegis import alerts, checks, status, weekly

D = "example.com"
KEY = "dead:alias:lyncdiscover.example.com"
TITLE = "lyncdiscover.example.com leads nowhere"


def put(db, key=KEY, severity="medium", title=TITLE, area="names", name=D):
    db.execute("INSERT INTO findings (domain, key, area, severity, title, text, fix, record, since, seen, about) VALUES (?,?,?,?,?,'t','f','',1,1,'[]')",
               (name, key, area, severity, title))


def accept(db, key=KEY, severity="medium", area="names", about="[]"):
    db.execute("INSERT INTO acknowledged VALUES (?,?,?,?,?,'anna','',1)", (D, key, area, severity, about))


@pytest.fixture
def one(admin):  # noqa: F811
    """A domain with one finding, without the background check that would replace it."""
    admin.app_.state.monitor.request = lambda *_: None
    with admin.app_.state.store.db() as db:
        domain(db, D, "reject")
        areas = {a: {"state": "ok", "text": "OK", "reasons": []} for a in checks.AREAS} | {"names": {"state": "medium", "text": "1 medium", "reasons": []}}
        db.execute("UPDATE domain_state SET due=?, result=json_set(result,'$.areas',json(?))", (int(time.time()) + 9999, json.dumps(areas)))
        put(db)
    return admin


def navigation(text):
    return text.split('<ul class="doms">')[1].split("</ul>")[0]


def test_acknowledge_and_open_again(one):
    text = one.get("/").text
    assert TITLE in text and "1 open" in text and "worst: medium" in navigation(text)
    form = {"key": KEY, "severity": "medium", "note": "  Teams  needs it "}
    told = one.post(f"/domains/{D}/acknowledge", data={**form, "back": "all"})
    assert told.url.path == "/" and f"Acknowledged: {TITLE}" in told.text
    text = one.get("/").text
    assert TITLE not in text and "1 open" not in text and "no open issue" in navigation(text)
    assert "1 acknowledged issue is" in text and f"/domains/{D}#acknowledged" in text and "1 medium" not in text
    page = one.get(f"/domains/{D}").text
    assert TITLE in page and "By admin" in page and "Teams needs it" in page and 'id="acknowledged"' in page and "No other issue" in page
    assert "1 acknowledged" in page, "the area must not look OK"
    summary = one.get(f"/domains/{D}/summary").text
    assert "1 acknowledged issue is not counted here" in summary and "Teams needs it" in summary
    back = one.post(f"/domains/{D}/acknowledge", data={"key": KEY, "undo": "yes"})
    assert back.url.path == f"/domains/{D}" and "open again" in back.text and 'id="acknowledged"' not in back.text
    assert TITLE in one.get("/").text


def test_what_cannot_be_acknowledged(one):
    with one.app_.state.store.db() as db:
        put(db, "change-ns:1", "high", "The name servers changed", "dns")
    url = f"/domains/{D}/acknowledge"
    assert one.post(url, data={"key": "change-ns:1", "severity": "high"}).status_code == 400
    assert "no longer present" in one.post(url, data={"key": "gone", "severity": "high"}).text
    assert "changed in the meantime" in one.post(url, data={"key": KEY, "severity": "critical"}).text
    assert one.post(url, data={"key": KEY, "severity": "medium", "back": "//evil.example"}, follow_redirects=False).headers["location"] == "/"
    with one.app_.state.store.db() as db:
        assert db.execute("SELECT count(*) FROM acknowledged").fetchone()[0] == 1


def test_only_for_people_who_see_the_domain(site):  # noqa: F811
    anna = site.person("anna")
    site.admin.post("/domains", data={"name": "one.com"})
    assert anna.post("/domains/one.com/acknowledge", data={"key": "k", "severity": "high"}).status_code == 404


def test_it_lasts_until_something_is_new(watched):  # noqa: F811
    store, server, m, clock = watched
    alias, key = (f"lyncdiscover.{D}", "CNAME"), f"dead:alias:lyncdiscover.{D}"

    def look():
        clock[0] += 3600
        m.check(D)
        return [f["key"] for f in rows(store, "SELECT * FROM findings")], [a["key"] for a in rows(store, "SELECT * FROM acknowledged")]

    def accepted():
        with store.db() as db:
            f = db.execute("SELECT * FROM findings WHERE key=?", (key,)).fetchone()
            db.execute("DELETE FROM acknowledged")
            accept(db, key, f["severity"], f["area"], f["about"])

    server.records[alias] = ["gone.example.com."]
    assert look() == ([key], [])
    accepted()
    assert look() == ([key], [key])
    server.records[alias] = ["other.example.com."]
    assert look() == ([key], []), "it leads to another name now"
    accepted()
    server.records[f"lyncdiscover.{D}", "FAIL"] = [""]
    assert look() == ([key], [key]), "a failed lookup proves nothing"
    clock[0] += 90000
    assert look() == ([], [key])
    del server.records[f"lyncdiscover.{D}", "FAIL"]
    assert look() == ([key], [key])
    del server.records[alias]
    assert look() == ([], []), "solved"
    server.records[alias] = ["other.example.com."]
    assert look() == ([key], []), "it came back"


def test_a_worse_finding_is_open_again(store):
    from aegis.monitor import Monitor

    def after(severity, about, was=("medium", '["a"]')):
        r = checks.Result()
        r.add("k", "mail", severity, "t", "t", "f", about=about)
        with store.db() as db:
            db.execute("DELETE FROM acknowledged")
            accept(db, "k", was[0], "mail", was[1])
            Monitor._acknowledged(db, D, r, set())
            return [a["about"] for a in db.execute("SELECT * FROM acknowledged")]

    assert after("medium", ["a"]) and after("medium", []) and not after("high", ["a"]) and not after("medium", ["a", "b"])
    assert after("medium", ["a"], ("high", '["a", "b"]')), "less than before is fine"
    assert after("medium", ["b"], ("medium", None)) == ['["b"]'], "acknowledged before the first check of this version"


def test_no_alert_and_no_false_good_news(store, smtp):  # noqa: F811
    alerts.save(store, config(smtp))
    alerter = alerts.Alerter(store)
    alert_finding(store, "known")
    with store.db() as db:
        accept(db, "known", "high", "mail")
    alerter.run()
    assert smtp.mails == []
    alert_finding(store, "b")
    alerter.run()
    with store.db() as db:
        accept(db, "b", "high", "mail")
    alerter.run()
    assert len(smtp.mails) == 1, "an acknowledged problem is not resolved"


def test_mail_and_protection_stay_honest(store):
    with store.db() as db:
        domain(db, D, "reject")
        trusted_report(db, D, report())
        put(db, "spf-all", "high", "SPF allows everybody", "forgery")
        accept(db, "spf-all", "high", "forgery")
        [s] = status.collect(db)
        _, text = weekly.compose(db, None, "")
    assert not s["serious"] and s["protection"][0] == "bad", "to accept a hole does not close it"
    assert "SPF allows everybody" not in text and "1 acknowledged issue is left out" in text
