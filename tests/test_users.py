import re
import time

import pytest
from conftest import trusted_report
from dnsserver import DnsServer, healthy
from fastapi.testclient import TestClient

from aegis import alerts, claims, monitor, sync, web

PASSWORD = "long enough pw"


@pytest.fixture
def site(tmp_path, monkeypatch):
    server = DnsServer({**healthy("one.com"), **healthy("two.com")})
    monkeypatch.setattr(monitor, "Dns", lambda _: server.client())
    app = web.create_app(tmp_path / "d", tmp_path / "s")

    class Site:
        store, dns = app.state.store, server

        def browser(self):
            return TestClient(app, headers={"Origin": "http://testserver"})

        def person(self, name, role="user"):
            r = self.admin.post("/users/invite", data={"email": f"{name}@example.com", "role": role})
            link = re.search(r"http://testserver(/join/[\w-]+)", r.text)[1]
            b = self.browser()
            assert b.post(link, data={"name": name, "password": PASSWORD}).status_code == 200
            b.link = link
            return b

        def prove(self, browser, domain):
            text = browser.post("/domains", data={"name": domain}).text
            code = re.search(r"aegis-verify=\w+", text)[0]
            server.records[f"_aegis.{domain}", "TXT"] = [f'"{code}"']
            return browser.post(f"/claims/{domain}/check")

    with TestClient(app, headers={"Origin": "http://testserver"}) as c:
        s = Site()
        s.admin = c
        c.post("/setup", data={"code": app.state.setup_code, "name": "admin", "password": PASSWORD})
        yield s
    server.close()


def report(store, domain, ip):
    now = web.now()
    with store.db() as db:
        trusted_report(db, sync.owner(db, domain), {
            "policy_domain": domain, "org": "r", "report_id": ip, "begin": now - 9, "end": now, "policy": {"p": "none"},
            "records": [{"ip": ip, "count": 4, "disposition": None, "dkim_aligned": True, "spf_aligned": False,
                         "header_from": domain, "dkim": [], "spf": []}]})


def test_invitation_works_once(site):
    anna = site.person("anna")
    assert "Mailboxes" not in anna.get("/").text
    assert site.browser().get(anna.link).status_code == 404
    assert site.browser().post(anna.link, data={"name": "x", "password": PASSWORD}).status_code == 404
    assert site.browser().get("/join/unknown").status_code == 404
    r = site.admin.post("/users/invite", data={"email": "b@example.com", "role": "user"})
    link = re.search(r"/join/([\w-]+)", r.text)
    assert link[1].encode() not in site.store.path.read_bytes()
    assert site.browser().post(link[0], data={"name": "anna", "password": PASSWORD}).status_code == 400  # name is taken
    with site.store.db() as db:
        db.execute("UPDATE invitations SET expires=1")
    assert site.browser().get(link[0]).status_code == 404


def test_users_cannot_open_administrator_pages(site):
    anna = site.person("anna")
    site.admin.post("/domains", data={"name": "one.com"})
    allowed = {"/", "/summary", "/account", "/account/password", "/account/alerts", "/account/weekly", "/account/code", "/account/code/confirm", "/account/code/off", "/login/code", "/domains", "/logout", "/claims/{name}",
               "/claims/{name}/check", "/claims/{name}/remove", "/login", "/setup", "/healthz", "/join/{token}", "/static"}
    tried = 0
    for route in site.admin.app.routes:
        path = getattr(route, "path", "")
        if path in allowed:
            continue
        for method in route.methods - {"HEAD"}:
            url = path.replace("{name}", "one.com").replace("{domain_name}", "one.com").replace("{mailbox_id}", "1").replace("{user_id}", "1").replace("{invitation_id}", "1")
            data = {"sender": "x", "person": "1", "decision": "approve", "confirm": "yes", "email": "x@example.com", "role": "admin", "names": "", "use": "people", "change": "1", "key": "k"}
            r = anna.request(method, url, **({"data": data} if method == "POST" else {}), follow_redirects=False)
            assert r.status_code in (403, 404), (method, path, r.status_code)
            tried += 1
    assert tried > 15
    assert "one.com" in site.admin.get("/").text


def test_proof_opens_only_that_domain(site):
    anna, bert = site.person("anna"), site.person("bert")
    for name, ip in (("one.com", "8.8.1.1"), ("two.com", "8.8.2.2")):
        site.admin.post("/domains", data={"name": name})
        report(site.store, name, ip)
    text = anna.post("/domains", data={"name": "one.com"}).text
    assert "Prove that you control" in text and "8.8.1.1" not in text
    assert anna.get("/domains/one.com").status_code == 404
    assert "not there yet" in anna.post("/claims/one.com/check").text
    assert "What to fix" in site.prove(anna, "one.com").text
    assert "8.8.1.1" in anna.get("/domains/one.com/senders").text
    home = anna.get("/").text
    assert "one.com" in home and "two.com" not in home
    assert anna.get("/domains/two.com").status_code == anna.get("/domains/none.com").status_code == 404
    assert anna.get("/domains/two.com/senders.csv").status_code == 404
    for view in web.VIEWS:
        assert anna.get(f"/domains/two.com/{view}").status_code == 404
        assert view == "overview" or anna.get(f"/domains/one.com/{view}").status_code == 200
    # Bert sees Anna's record in public DNS, but his code is a different one.
    assert "not there yet" in (bert.post("/domains", data={"name": "one.com"}), bert.post("/claims/one.com/check"))[1].text
    assert bert.get("/domains/one.com").status_code == 404
    assert anna.post("/domains/one.com/delete", data={"confirm": "yes"}).status_code == 403
    anna.post("/claims/one.com/remove")
    assert anna.get("/domains/one.com").status_code == 404
    assert "8.8.1.1" in site.admin.get("/domains/one.com/senders").text


def test_unproven_domain_changes_nothing_for_others(site):
    anna = site.person("anna")
    site.admin.post("/domains", data={"name": "one.com"})
    report(site.store, "shop.one.com", "8.8.3.3")
    anna.post("/domains", data={"name": "shop.one.com"})
    assert "8.8.3.3" in site.admin.get("/domains/one.com/senders").text
    site.prove(anna, "shop.one.com")
    assert "8.8.3.3" in anna.get("/domains/shop.one.com/senders").text
    site.admin.post("/domains/shop.one.com/delete", data={"confirm": "yes"})
    assert "8.8.3.3" in site.admin.get("/domains/one.com/senders").text, "reports must go back to the domain above"


def test_background_finds_the_proof_and_shows_a_preview(site, monkeypatch):
    monkeypatch.setattr(claims, "RETRY", -5)
    anna = site.person("anna")
    del site.dns.records["_dmarc.two.com", "TXT"]
    text = anna.post("/domains", data={"name": "two.com"}).text
    for _ in range(50):
        if "no valid DMARC record" in anna.get("/claims/two.com").text:
            break
        time.sleep(0.1)
    else:
        raise AssertionError
    with site.store.db() as db:
        assert db.execute("SELECT count(*) FROM domains").fetchone()[0] == 0
    site.dns.records["_aegis.two.com", "TXT"] = [f'"{re.search(r"aegis-verify=[0-9a-f]+", text)[0]}"']
    site.admin.app.state.monitor.wake()
    for _ in range(50):
        if anna.get("/domains/two.com").status_code == 200:
            return
        time.sleep(0.1)
    raise AssertionError


def test_administrator_decides(site):
    anna = site.person("anna")
    anna.post("/domains", data={"name": "one.com"})
    anna.post("/domains", data={"name": "two.com"})
    with site.store.db() as db:
        person = db.execute("SELECT id FROM users WHERE name='anna'").fetchone()[0]
    site.admin.post("/claims/one.com/decide", data={"person": person, "decision": "approve"})
    site.admin.post("/claims/two.com/decide", data={"person": person, "decision": "refuse"})
    assert anna.get("/domains/one.com").status_code == 200
    assert anna.get("/claims/two.com").status_code == 404
    assert "approved by an administrator" in site.admin.get("/domains/one.com/manage").text
    site.admin.post("/claims/one.com/decide", data={"person": person, "decision": "revoke"})
    assert anna.get("/domains/one.com").status_code == 404
    assert site.admin.get("/domains/one.com").status_code == 200


def test_removed_user_and_new_password(site):
    anna = site.person("anna")
    with site.store.db() as db:
        person = db.execute("SELECT id FROM users WHERE name='anna'").fetchone()[0]
    r = site.admin.post(f"/users/{person}/password")
    link = re.search(r"/join/[\w-]+", r.text)[0]
    b = site.browser()
    assert "New password for anna" in b.get(link).text
    b.post(link, data={"name": "admin", "password": "another long pw"})
    assert "Sign in" in anna.get("/").text, "old sessions end"
    assert b.get("/users").status_code == 403
    assert site.admin.post("/users/1/delete", data={"confirm": "yes"}).status_code == 400
    site.admin.post(f"/users/{person}/delete", data={"confirm": "yes"})
    assert "Sign in" in b.get("/").text
    site.person("carl")  # may receive the same number in the database
    assert "Sign in" in b.get("/").text


def test_own_password(site):
    anna = site.person("anna")
    other = site.browser()
    other.post("/login", data={"name": "anna", "password": PASSWORD})
    assert anna.post("/account/password", data={"old": "wrong", "new": "another long pw"}).status_code == 400
    assert anna.post("/account/password", data={"old": PASSWORD, "new": "another long pw"}).status_code == 200
    assert anna.get("/account").status_code == 200 and "Sign in" in other.get("/").text


def test_one_name_cannot_lock_out_another(site):
    b = site.browser()
    for _ in range(6):
        b.post("/login", data={"name": "victim", "password": "x"})
    assert b.post("/login", data={"name": "victim", "password": "x"}).status_code == 429
    assert b.post("/login", data={"name": "admin", "password": PASSWORD}).status_code == 200


def test_alerts_reach_only_those_who_may_see_the_domain(site):
    anna, _ = site.person("anna"), site.person("bert")
    for name in ("one.com", "two.com"):
        site.admin.post("/domains", data={"name": name})
    site.prove(anna, "one.com")
    config = {"recipient": "admin@example.com"}
    assert alerts.recipients(site.store, config) == {"admin@example.com": None}
    anna.post("/account/alerts", data={"on": "yes"})
    assert alerts.recipients(site.store, config) == {"admin@example.com": None, "anna@example.com": {"one.com"}}


def test_trying_a_change(site):
    anna = site.person("anna")
    site.admin.post("/domains", data={"name": "one.com"})
    for _ in range(50):
        if "Try a change" in site.admin.get("/domains/one.com").text:
            break
        time.sleep(0.1)
    form = {"kind": "SPF", "name": "one.com", "value": "v=spf1 <b> -all"}
    assert anna.get("/domains/one.com/try").status_code == anna.post("/domains/one.com/try", data=form).status_code == 404
    assert "p=reject" in site.admin.get("/domains/one.com/try").text
    r = site.admin.post("/domains/one.com/try", data=form)
    assert r.status_code == 200 and "Do not publish this" in r.text and "<b> -all" not in r.text
    assert site.admin.post("/domains/one.com/try", data={**form, "name": "two.com"}).status_code == 404
    assert site.admin.post("/domains/one.com/try", data={"kind": "MX", "name": "one.com", "value": "x"}).status_code == 400


def test_totals_count_only_domains_one_may_see(site):
    for n, name in enumerate(("one.com", "two.com"), 1):
        site.admin.post("/domains", data={"name": name})
        report(site.store, name, f"192.0.2.{n}")
    page = site.admin.get("/").text
    assert "All mail" in page and "of 8 mails" in page and "Only DKIM" in page
    anna = site.person("anna")
    site.prove(anna, "one.com")
    page = anna.get("/").text
    assert "one.com" in page and "two.com" not in page and "of 8 mails" not in page


def test_use_can_be_set_without_dmarc_and_spf(site):
    """The choice was hidden without a DMARC record, although the finding about SPF asks for it."""
    for name in (("one.com", "TXT"), ("_dmarc.one.com", "TXT")):
        site.dns.records.pop(name)
    site.admin.post("/domains", data={"name": "one.com"})

    def wait(words):
        for _ in range(100):
            if words in (text := site.admin.get("/domains/one.com").text):
                return text
            time.sleep(0.1)
        raise AssertionError(text)
    text = wait("There is no SPF record")
    assert 'id="use"' in text and 'href="#use"' in text and "Suggestion" in text and "Confirm" in text
    assert "v=spf1 -all" not in text and "p=reject" not in text, "nothing that blocks mail before somebody confirms"
    site.admin.post("/domains/one.com/use", data={"use": "none"})
    text = wait("v=spf1 -all")
    assert "p=reject" in text and "Suggestion" not in text and 'id="use"' in text


def test_only_administrators_see_why_alerts_fail(site):
    anna = site.person("anna")
    site.store.set_setting("alert_error", '{"text": "mail.internal.example refused", "detail": ""}')
    assert "mail.internal.example" in site.admin.get("/").text
    text = anna.get("/").text
    assert "Alerts cannot be sent" in text and "mail.internal.example" not in text and "/settings" not in text
