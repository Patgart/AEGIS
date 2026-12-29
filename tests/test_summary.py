import json
import time

from conftest import trusted_report
from test_users import site  # noqa: F401  fixture
from test_web import admin, client  # noqa: F401  fixtures
from test_weekly import domain, report

from aegis import status

D = "example.com"


def finding(db, name, key, severity, title):
    db.execute("INSERT INTO findings VALUES (?,?,?,?,?,?,?,?,?,?)", (name, key, "mail", severity, title, "t", "f", "", 1, 1))


def test_for_all_and_for_one_domain(admin):  # noqa: F811
    assert "No domain has been added yet" in admin.get("/summary").text
    with admin.app_.state.store.db() as db:
        domain(db, D, "reject")
        domain(db, "other.example")
        trusted_report(db, D, report(fail=10))
        finding(db, D, "mx-dead:x", "high", "A dead server")
        finding(db, D, "rua-missing", "medium", "A small point")
        db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES (?,?,?,?,?,?)", (D, "SPF", D, "[]", "[]", int(time.time())))
    text = admin.get("/summary").text
    assert "1 of 2" in text and "90.0 %" in text and "A dead server" in text and "A small point" not in text and "Sending servers try this server" in text
    one = admin.get(f"/domains/{D}/summary").text
    assert "Forged mail is refused" in one and "A small point" in one and "other.example" not in one and "SPF" in one
    assert "/summary" in admin.get("/").text and f"/domains/{D}/summary" in admin.get(f"/domains/{D}").text


def test_people_see_only_their_domains(site):  # noqa: F811
    anna = site.person("anna")
    site.admin.post("/domains", data={"name": "one.com"})
    assert "one.com" in site.admin.get("/summary").text and "one.com" not in anna.get("/summary").text
    assert anna.get("/domains/one.com/summary").status_code == 404


def test_protection_is_never_overstated(store):
    def says(policy, key=None, checked=None):
        with store.db() as db:
            for table in ("domains", "domain_state", "findings"):
                db.execute(f"DELETE FROM {table}")
            domain(db, D, policy, checked)
            if key:
                finding(db, D, key, "high", "x")
            [s] = status.collect(db)
        return s["protection"]

    assert says("reject")[0] == says("quarantine")[0] == "good" and says("none")[0] == "warn" and says("")[0] == "bad"
    for key in ("spf-all", "dmarc-testing", "dmarc-pct", "dmarc-subdomains", "dmarc-multiple"):
        assert says("reject", key)[0] != "good", key
    with store.db() as db:
        db.execute("UPDATE domain_state SET checked_at=NULL, result=?", (json.dumps(None),))
        assert status.collect(db)[0]["protection"] == ("info", "Not known yet")
