import io
import json
import re
import tarfile
import time

import pytest
from conftest import trusted_report
from dnsserver import DnsServer, healthy
from fastapi.testclient import TestClient
from test_weekly import report as weekly_report

from aegis import alerts, monitor, news, sync, web
from aegis.connectors.base import StepError

HEADERS = {"Origin": "http://testserver"}
EWS = {"kind": "ews", "server": "mail.example.com", "mailbox": "dmarc@example.com", "username": "EXAMPLE\\svc",
       "password": "top-secret", "auth": "ntlm", "folder": "", "control_mailbox": "", "ca": ""}
GRAPH = {"kind": "graph", "mailbox": "dmarc@example.com", "control_mailbox": "boss@example.com", "folder": "",
         **{f: "00000000-0000-0000-0000-00000000000" + str(i) for i, f in enumerate(("tenant_id", "app_id", "object_id"))}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    server = DnsServer(healthy("xn--bcher-kva.example.com"))
    monkeypatch.setattr(monitor, "Dns", lambda _: server.client())
    app = web.create_app(tmp_path / "d", tmp_path / "s")
    with TestClient(app, headers=HEADERS) as c:
        c.app_, c.dns = app, server
        yield c
    server.close()


@pytest.fixture
def admin(client):
    r = client.post("/setup", data={"code": client.app_.state.setup_code, "name": "admin", "password": "long enough pw"})
    assert r.status_code == 200 and "Mailboxes" in r.text
    return client


def test_nothing_is_open_without_login(client):
    for route in client.app_.routes:
        path = getattr(route, "path", "")
        if path in ("/static", "/healthz", "/login", "/setup", "/join/{token}", "/login/code"):
            continue
        for method in route.methods - {"HEAD"}:
            r = client.request(method, path.replace("{mailbox_id}", "1").replace("{name}", "example.com"), follow_redirects=False)
            assert (r.status_code, r.headers.get("location")) == (303, "/login"), (method, path)


def test_setup_works_once_and_needs_the_code(client):
    assert client.post("/setup", data={"code": "x", "name": "a", "password": "long enough pw"}).status_code == 400
    data = {"code": client.app_.state.setup_code, "name": "a", "password": "long enough pw"}
    assert client.post("/setup", data=data).status_code == 200
    client.cookies.clear()
    r = client.post("/setup", data={**data, "name": "b"}, follow_redirects=False)
    assert r.headers["location"] == "/login"


def test_login_logout_and_throttle(admin):
    cookie = admin.cookies["aegis"]
    admin.post("/logout")
    admin.cookies.set("aegis", cookie)
    assert "Sign in" in admin.get("/").text, "an old cookie must not work after signing out"
    admin.cookies.clear()
    for _ in range(5):
        assert admin.post("/login", data={"name": "admin", "password": "no"}).status_code == 401
    assert admin.post("/login", data={"name": "admin", "password": "long enough pw"}).status_code == 429


def test_a_stranger_cannot_lock_out_a_known_browser(admin):
    admin.post("/logout")
    stranger = TestClient(admin.app_, headers=HEADERS)
    for _ in range(5):
        stranger.post("/login", data={"name": "admin", "password": "no"})
    assert stranger.post("/login", data={"name": "admin", "password": "long enough pw"}).status_code == 429
    stranger.cookies.set("aegis_device", "forged")
    assert stranger.post("/login", data={"name": "admin", "password": "long enough pw"}).status_code == 429
    assert admin.post("/login", data={"name": "admin", "password": "long enough pw"}, follow_redirects=False).headers["location"] == "/"
    admin.post("/logout")
    for _ in range(5):
        assert admin.post("/login", data={"name": "admin", "password": "no"}).status_code == 401
    assert admin.post("/login", data={"name": "admin", "password": "long enough pw"}).status_code == 429, "a known browser is limited too"


@pytest.mark.parametrize("origin", ["http://evil.example", "null", ""])
def test_cross_site_posts_are_refused(admin, origin):
    assert admin.post("/domains", data={"name": "example.com"}, headers={"Origin": origin}).status_code == 403


def wait_for(admin, path, words):
    for _ in range(100):
        text = admin.get(path).text
        if words in text:
            return text
        time.sleep(0.1)
    raise AssertionError(text)


def test_domain(admin):
    name = "xn--bcher-kva.example.com"
    admin.dns.records[f"_dmarc.{name}", "TXT"] = ['"v=DMARC1; p=none; rua=mailto:<script>@example.com"']
    r = admin.post("/domains", data={"name": " Bücher.example.com. "})
    assert name in r.text
    text = wait_for(admin, f"/domains/{name}", "What to fix")
    assert "Forged mail is only reported" in text and "<script>" not in text
    assert admin.post("/domains", data={"name": "<script>"}).status_code == 400
    text = admin.get("/").text
    assert name in text and "1 medium" in text and "Nothing critical or high" in text
    assert admin.post(f"/domains/{name}/names", data={"names": "other.org"}).status_code == 400
    assert admin.post(f"/domains/{name}/names", data={"names": f"shop.{name}\r\nb.{name}"}).status_code == 200
    assert f"b.{name}\nshop.{name}" in admin.get(f"/domains/{name}/dns").text
    assert admin.post(f"/domains/{name}/delete").status_code == 400
    assert f"{name} and its reports were removed" in admin.post(f"/domains/{name}/delete", data={"confirm": "yes"}).text
    assert name not in admin.get("/").text


def test_leftovers_of_a_removed_domain_are_not_shown(admin):
    with admin.app_.state.store.db() as db:
        db.execute("INSERT INTO findings (domain, key, area, severity, title, text, fix, record, since, seen) VALUES ('gone.example.com','spf-all','forgery','critical','t','t','f','',1,1)")
    assert "gone.example.com" not in admin.get("/").text


def test_old_results_are_not_shown_as_good(admin):
    store, name = admin.app_.state.store, "xn--bcher-kva.example.com"
    admin.post("/domains", data={"name": name})
    assert "Forged mail rejected" in wait_for(admin, f"/domains/{name}", "What to fix")
    with store.db() as db:
        db.execute("UPDATE domain_state SET checked_at=checked_at-20000")
    text = admin.get("/").text
    assert "Forged mail rejected" not in text and "Not checked recently" in text


def test_dns_servers(admin):
    assert admin.post("/settings", data={"servers": "dns.google"}).status_code == 400
    assert admin.post("/settings", data={"servers": "9.9.9.9, 2620:fe::fe"}).status_code == 200
    assert "9.9.9.9 2620:fe::fe" in admin.get("/settings").text


def test_mailbox_password_is_never_shown(admin):
    r = admin.post("/mailboxes", data=EWS)
    assert "Add-MailboxFolderPermission" in r.text and "Not" not in re.findall(r"<title>.*", r.text)[0]
    for path in ("/", "/mailboxes/1", "/mailboxes/1/edit", "/mailboxes/1/result.txt"):
        assert "top-secret" not in admin.get(path).text
    assert b"top-secret" not in (admin.app_.state.store.path).read_bytes()
    # The stored password must not be sent to another server.
    r = admin.post("/mailboxes/1/edit", data={**EWS, "password": "", "server": "evil.example"})
    assert r.status_code == 400 and "enter the password again" in r.text
    assert admin.post("/mailboxes/1/edit", data={**EWS, "password": "", "folder": "Reports"}).status_code == 200


def test_certificate_name_option_is_off_unless_ticked(admin):
    admin.post("/mailboxes", data=EWS)
    assert 'value="yes" checked' not in admin.get("/mailboxes/1/edit").text
    admin.post("/mailboxes/1/edit", data={**EWS, "password": "", "any_name": "yes"})
    assert 'value="yes" checked' in admin.get("/mailboxes/1/edit").text
    admin.post("/mailboxes/1/edit", data={**EWS, "password": ""})
    assert 'value="yes" checked' not in admin.get("/mailboxes/1/edit").text


def test_failed_test_keeps_the_connection_off(admin):
    admin.post("/mailboxes", data={**EWS, "server": "localhost"})
    r = admin.post("/mailboxes/1/test")
    assert "not allowed as a mail server address" in r.text and "until every step passes" in r.text
    text = admin.get("/mailboxes/1/result.txt").text
    assert "FAILED connect" in text and "localhost" not in text and "dmarc@example.com" not in text


def test_graph_certificate_is_the_one_shown_before(admin):
    first = admin.get("/mailboxes/certificate.cer").text
    r = admin.post("/mailboxes", data=GRAPH)
    assert "New-ManagementRoleAssignment" in r.text and "PRIVATE KEY" not in r.text + first
    assert admin.get("/mailboxes/1/certificate.cer").text == first
    assert admin.get("/mailboxes/certificate.cer").text != first


def test_values_cannot_break_out_of_the_script(admin):
    for bad in ({"server": "https://x/"}, {"mailbox": "a'b@example.com"}, {"folder": "x'; Remove-Mailbox"}, {"folder": "a$(x)"}):
        assert admin.post("/mailboxes", data={**EWS, **bad}).status_code == 400
    text = web.script("ews", {**EWS, "username": "EX\\o'neil’; calc"})
    assert "'EX\\o''neil’’; calc'" in text


def test_report_text_is_escaped(admin):
    store = admin.app_.state.store
    sync.add_domain(store, "example.com")
    now = web.now()
    with store.db() as db:
        trusted_report(db, "example.com", {
            "policy_domain": "example.com", "org": "<script>alert(1)</script>", "report_id": "1", "begin": now - 9, "end": now,
            "policy": {"p": "<b>"}, "records": [{"ip": "<i>", "count": 4, "disposition": None, "dkim_aligned": True,
                                                 "spf_aligned": False, "header_from": None, "dkim": [], "spf": []}]})
    text = "".join(admin.get(f"/domains/example.com{view}").text for view in ("", "/senders", "/dns", "/reports", "/manage"))
    assert "alert(1)" in text
    assert "<script>" not in text and "<b>" not in text and "<i>" not in text and "100.0 %" in text


def test_reporters_are_trusted_one_by_one(admin):
    store, now = admin.app_.state.store, web.now()
    sync.add_domain(store, "example.com")
    admin.post("/mailboxes", data=EWS)
    with store.db() as db:
        db.execute("UPDATE mailboxes SET enabled=1")
        for org, address, mails in (("big", "big.example", 95), ('small "<i>"', "small.example", 5)):
            sync.save_report(db, 1, "example.com", {
                "policy_domain": "example.com", "org": org, "report_id": org, "begin": now - 9, "end": now, "policy": {"p": "none"},
                "sent_by": address, "auth": "pass", "records": [
                    {"ip": "8.8.8.8", "count": mails, "disposition": None, "dkim_aligned": True, "spf_aligned": False, "header_from": None,
                     "dkim": [], "spf": []}]})

    def chosen():
        with store.db() as db:
            return {tuple(r) for r in db.execute("SELECT org, sent_by FROM reporters")}

    text = admin.get("/mailboxes/1").text
    assert "cover <strong>0.0 %" in text and "<i>" not in text and "1 of 1" in text
    big, small = '["big", "big.example"]', json.dumps(['small "<i>"', "small.example"])
    text = admin.post("/mailboxes/1/reporters", data={"shown": [big, small], "reporter": [big, '["x", "y"]']}).text
    assert chosen() == {("big", "big.example")} and "cover <strong>95.0 %" in text and "That is enough" in text
    admin.post("/mailboxes/1/reporters", data={"shown": [small], "reporter": [small]})
    assert len(chosen()) == 2, "a reporter that was not shown keeps its state"
    admin.post("/mailboxes/1/reporters", data={"shown": [big, small]})
    assert not chosen()
    assert admin.post("/mailboxes/1/reporters", data={"shown": ["{"]}).status_code == 400
    assert "All trusted" in admin.post("/mailboxes/1/trust", data={"trusted": "yes"}).text


def test_senders_as_a_file(admin):
    store, now = admin.app_.state.store, web.now()
    sync.add_domain(store, "example.com")
    with store.db() as db:
        trusted_report(db, "example.com", {
            "policy_domain": "example.com", "org": "r", "report_id": "1", "begin": now - 9, "end": now, "policy": {"p": "none"}, "records": [
                {"ip": ip, "count": 4, "disposition": None, "dkim_aligned": True, "spf_aligned": False, "header_from": None, "dkim": [], "spf": []}
                for ip in ("8.8.8.8", "=1+1")]})
    r = admin.get("/domains/example.com/senders.csv")
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert "8.8.8.0/24,Google LLC (United States),,4,4,0,0,4,1,8.8.8.8" in r.text and "\n'=1+1," in r.text


def test_use_comments_and_report_search(admin):
    store, now = admin.app_.state.store, web.now()
    sync.add_domain(store, "example.com")
    with store.db() as db:
        for org, ip, ok in (("Alpha", "8.8.8.8", True), ("Beta", "9.9.9.9", False)):
            trusted_report(db, "example.com", {
                "policy_domain": "example.com", "org": org, "report_id": org, "begin": now - 9, "end": now, "policy": {"p": "none"}, "records": [
                    {"ip": ip, "count": 4, "disposition": None, "dkim_aligned": ok, "spf_aligned": False, "header_from": None, "dkim": [], "spf": []}]})
        db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES ('example.com','SPF','example.com','[]','[]',?)", (now,))
    page = "/domains/example.com/reports"
    for query, shown in (("", "2 of 2"), ("?reporter=Alpha", "1 of 2"), ("?failing=yes", "1 of 2"), ("?ip=9.9.9.9", "1 of 2")):
        assert f"{shown} reports" in admin.get(page + query).text, query
    assert "No report matches" in admin.get(page + "?reporter=Alpha&failing=yes").text
    assert "Enter one complete IP address" in admin.get(page + "?ip=9.9").text
    admin.post("/domains/example.com/check")
    wait_for(admin, "/domains/example.com/dns", "Changes seen")
    r = admin.post("/domains/example.com/changes", data={"change": 1, "note": "<b>New</b> provider"})
    assert "&lt;b&gt;New&lt;/b&gt; provider" in r.text and "Change comment" in r.text
    assert admin.post("/domains/example.com/use", data={"use": "x"}).status_code == 400
    assert admin.post("/domains/example.com/use", data={"use": "people"}).status_code == 200
    assert "4 of 8 mails fail" in admin.get("/").text


def test_alert_settings(admin, monkeypatch):
    sent = []
    monkeypatch.setattr(web.alerts, "send", lambda c, to, *_: sent.append((c["password"], to)))
    good = {"server": "mail.example.com", "port": "587", "security": "starttls", "username": "u", "password": "mail-secret",
            "sender": "a@example.com", "recipient": "b@example.com", "url": "http://localhost:8080", "ca": ""}
    for bad in ({"port": "22"}, {"recipient": "x"}, {"security": "none"}, {"url": "javascript:alert(1)"}, {"password": ""}):
        assert admin.post("/settings/alerts", data={**good, **bad}).status_code == 400, bad
    assert sent == []
    r = admin.post("/settings/alerts", data=good)
    assert ">On<" in r.text and "mail-secret" not in r.text
    assert admin.post("/settings/alerts", data={**good, "password": ""}).status_code == 200
    assert admin.post("/settings/alerts", data={**good, "password": "", "server": "evil.example"}).status_code == 400
    assert sent == [("mail-secret", "b@example.com")] * 2
    assert ">Off<" in admin.post("/settings/alerts/off").text


def test_removed_mailbox_does_not_make_reports_trusted(admin):
    store, now = admin.app_.state.store, web.now()
    sync.add_domain(store, "example.com")
    admin.post("/mailboxes", data=EWS)

    def save(mailbox, org):
        with store.db() as db:
            sync.save_report(db, mailbox, "example.com", {
                "policy_domain": "example.com", "org": org, "report_id": org, "begin": now - 9, "end": now, "policy": {"p": "none"}, "sent_by": org,
                "records": [{"ip": "8.8.8.8" if org == "good" else "7.7.7.7", "count": 40, "disposition": None, "dkim_aligned": True, "spf_aligned": False, "header_from": None,
                             "dkim": [], "spf": []}]})

    def trusted():
        with store.db() as db:
            return {r[0] for r in db.execute(f"SELECT org FROM reports r WHERE {web.senders.TRUSTED}")}

    save(1, "good")
    save(1, "bad")
    admin.post("/mailboxes/1/reporters", data={"shown": ['["good", "good"]'], "reporter": ['["good", "good"]']})
    assert trusted() == {"good"}
    admin.post("/mailboxes/1/delete", data={"confirm": "yes"})
    assert trusted() == {"good"}
    admin.post("/mailboxes", data=EWS)
    save(1, "bad")  # read again by the new connection
    admin.post("/mailboxes/1/trust", data={"trusted": "yes"})
    assert trusted() == {"good", "bad"}


def test_change_is_confirmed_on_the_page(admin):
    store, now = admin.app_.state.store, web.now()
    sync.add_domain(store, "example.com")
    admin.post("/domains/example.com/check")
    wait_for(admin, "/domains/example.com/dns", "Records")
    with store.db() as db:
        old = db.execute("SELECT value FROM dns_records WHERE kind='MX'").fetchone()[0]
        db.executemany("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES ('example.com',?,'example.com','[\"10 old.example.com\"]',?,?)",
                       [("MX", old, now), ("SPF", "[]", now)])
    admin.post("/domains/example.com/check")
    wait_for(admin, "/domains/example.com", "We made this change")
    assert "The mail servers changed" in admin.get("/").text
    assert admin.post("/domains/example.com/changes/confirm", data={"change": 2}).status_code == 404
    assert "We made this change" not in admin.post("/domains/example.com/changes/confirm", data={"change": 1}).text
    assert "Confirmed by" in admin.get("/domains/example.com/dns").text


def test_parts_of_a_large_provider_are_decided_on_the_page(admin):
    store, now = admin.app_.state.store, web.now()
    sync.add_domain(store, "example.com")
    with store.db() as db:
        trusted_report(db, "example.com", {
            "policy_domain": "example.com", "org": "r", "report_id": "1", "begin": now - 9, "end": now, "policy": {"p": "none"}, "records": [
                {"ip": "8.8.8.8", "count": n, "disposition": None, "dkim_aligned": ok, "spf_aligned": False, "header_from": name, "dkim": [], "spf": []}
                for n, ok, name in ((150000, True, "example.com"), (2250, False, "invoices.example.com"), (30, False, "<i>|x"))]})
        db.execute("INSERT INTO hosts VALUES ('8.8.8.8','',?)", (now + 9999,))
    page = "/domains/example.com/senders"
    text = admin.get(page).text
    assert "From invoices.example.com" in text and "2,250 mails fail" in text and "<i>" not in text and "Not decided" in text
    for key in ("8.8.8.0/24|invoices.example.com||", "8.8.8.0/24|||"):
        assert f'value="{key}"' in text
        assert admin.post(page, data={"sender": key, "decision": "foreign"}).status_code == 200
    assert "No sender needs a decision" in (text := admin.get(page).text) and "1 sender you decided about" in text
    admin.post(page, data={"sender": key, "decision": "undo"})
    assert "Is this mail yours?" in admin.get(page).text
    assert admin.post(page, data={"sender": "8.8.8.0/24|other||", "decision": "own"}).status_code == 400


def test_certificate_is_renewed_without_a_gap(admin, monkeypatch):
    store, used = admin.app_.state.store, []

    class Connection:
        def __init__(self, kind, config, secret):
            used.append(secret["thumbprint"])

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def checks(self):
            if len(used) == 1:
                raise StepError("sign-in", "Microsoft does not accept this certificate.")
            return []
    monkeypatch.setattr(web, "connect", Connection)
    admin.post("/mailboxes", data={**GRAPH, "name": "Cloud"})

    def secret():
        with store.db() as db:
            return store.decrypt(db.execute("SELECT secret FROM mailboxes").fetchone()[0])
    with store.db() as db:
        db.execute("UPDATE mailboxes SET trusted=1")
        db.execute("INSERT INTO reporters VALUES (1,'google.com','google.com')")
    old = secret()
    assert admin.get("/mailboxes/1/next-certificate.cer").status_code == admin.post("/mailboxes/1/certificate/use").status_code == 404
    text = admin.post("/mailboxes/1/certificate").text
    following = secret()["next"]
    assert following["thumbprint"] in text and "PRIVATE" not in text and secret()["thumbprint"] == old["thumbprint"]
    r = admin.get("/mailboxes/1/next-certificate.cer")
    assert r.text == following["certificate"] and "PRIVATE" not in r.text
    r = admin.post("/mailboxes/1/certificate/use")
    assert r.status_code == 400 and "does not work yet" in r.text and secret()["thumbprint"] == old["thumbprint"]
    r = admin.post("/mailboxes/1/certificate/use")
    assert "Renewed" in r.text and secret() == following and used == [following["thumbprint"]] * 2
    with store.db() as db:
        assert db.execute("SELECT trusted FROM mailboxes").fetchone()[0] == 1 and db.execute("SELECT count(*) FROM reporters").fetchone()[0] == 1


def test_new_versions_and_old_images_are_shown_but_not_mailed(admin, monkeypatch, tmp_path):
    store, answers = admin.app_.state.store, [(200, b'"""AEGIS"""\n\n__version__ = "99.0.1"\n')]
    asked = []
    monkeypatch.setattr(news, "fetch", lambda dns, url, *_: (asked.append(url), answers[-1])[1])

    def look(later=0):
        monkeypatch.setattr(news, "now", lambda: int(time.time()) + later)
        news.look(store, None)
    look(2 * news.EVERY)
    look(2 * news.EVERY)
    assert len(asked) == 1 and "AEGIS 99.0.1 is available" in admin.get("/").text
    assert [i["level"] for i in alerts.system_items(store)] == [0]
    answers.append((404, b""))
    look(4 * news.EVERY)
    assert "The last look failed" in admin.get("/settings").text and "99.0.1" in admin.get("/").text
    admin.post("/settings/versions")
    look(6 * news.EVERY)
    assert len(asked) == 2 and "99.0.1" not in admin.get("/").text
    (tmp_path / "built").write_text(str(int(time.time()) - 60 * 86400))
    monkeypatch.setenv("AEGIS_BUILT", str(tmp_path / "built"))
    assert "lacks recent security updates" in admin.get("/").text


def test_subdomains_stand_below_their_main_domain():
    rows = web.families([{"name": n} for n in (
        "alone.b.com", "example.co.uk", "mail.a.com", "news.z.net", "shop.z.net", "a.com", "x.mail.a.com", "other.co.uk", "co.uk")])
    assert [(r["name"], r.get("below"), r.get("missing", False)) for r in rows] == [
        ("a.com", False, False), ("mail.a.com", True, False), ("x.mail.a.com", True, False), ("alone.b.com", False, False),
        ("co.uk", False, False), ("example.co.uk", False, False), ("other.co.uk", False, False),
        ("z.net", None, True), ("news.z.net", True, False), ("shop.z.net", True, False)]


def test_settings_answer_beside_the_form_that_was_sent(admin):
    text = admin.post("/settings", data={"servers": "dns.google"}).text
    assert text.index('id="dns"') < text.index("Enter up to four IP addresses") < text.index('id="versions"')
    text = admin.post("/settings/alerts", data={"server": "?"}).text
    assert text.index('id="alerts"') < text.index("Enter the name of the mail server")
    text = admin.post("/settings", data={"servers": "9.9.9.9"}).text
    assert text.index('id="dns"') < text.index(">Done<") < text.index('id="versions"')
    text = admin.post("/settings/versions", data={"look": "yes"}).text
    assert text.index('id="versions"') < text.index(">Done<") < text.index('id="alerts"')
    assert ">Done<" not in admin.get("/settings").text, "it is said only once"


def test_wrong_entries_stay_beside_their_field(admin):
    r = admin.post("/domains", data={"name": "not a domain"})
    assert r.status_code == 400 and 'value="not a domain"' in r.text and "not a valid domain name" in r.text
    name = "xn--bcher-kva.example.com"
    assert "AEGIS now watches" in admin.post("/domains", data={"name": name}).text
    wait_for(admin, f"/domains/{name}", "What to fix")
    r = admin.post(f"/domains/{name}/names", data={"names": f"shop.{name} other.org"})
    assert r.status_code == 400 and f"shop.{name}\nother.org" in r.text and "other.org is not below" in r.text
    assert "refresh" not in r.text
    r = admin.post("/users/invite", data={"email": "nobody", "role": "admin"})
    assert r.status_code == 400 and 'value="nobody"' in r.text and '<option value="admin" selected>' in r.text


def test_issues_on_the_start_page_are_folded(admin):
    name = "xn--bcher-kva.example.com"
    for record in f"_dmarc.{name}", name:
        admin.dns.records.pop((record, "TXT"), None)
    admin.dns.records[name, "TXT"] = ['"v=spf1 +all"']
    admin.post("/domains", data={"name": name})
    wait_for(admin, f"/domains/{name}", "What to fix")
    text = admin.get("/").text
    assert text.count('<details name="issue"') >= 2 and text.count('<details name="issue" open') == 1 and "Why this matters" in text
    first = re.search(r'class="panel" id="(\w+)"', text)[1]
    assert f'id="{first}"' in admin.get(f"/domains/{name}").text, "links from the overview to an issue also work on the page of the domain"
    only = admin.get("/?severity=high").text
    assert 'class="irow"><span class="sev g-high"' in only and 'class="irow"><span class="sev g-medium"' not in only


def test_actions_are_confirmed_once(admin):
    name = "xn--bcher-kva.example.com"
    admin.post("/domains", data={"name": name})
    wait_for(admin, f"/domains/{name}", "What to fix")
    for path, data, words in ((f"/domains/{name}/check", {"view": "dns"}, "check has started"), (f"/domains/{name}/names", {"names": ""}, "names are saved"),
                              (f"/domains/{name}/use", {"use": "people"}, "use of the domain is saved"),
                              (f"/domains/{name}/delete", {"confirm": "yes"}, "its reports were removed")):
        r = admin.post(path, data=data)
        assert r.status_code == 200 and words in r.text, path
        assert words not in admin.get(r.url.path).text, path


def test_backup_download_and_export(admin):
    page = admin.get("/settings").text
    assert "No folder is connected" in page and "Weekly status mail" in page
    r = admin.post("/settings/backup", data={"password": "wrong"})
    assert r.status_code == 400 and "current password is wrong" in r.text
    r = admin.post("/settings/backup", data={"password": "long enough pw"})
    assert r.headers["content-type"] == "application/x-tar" and int(r.headers["content-length"]) == len(r.content)
    assert tarfile.open(fileobj=io.BytesIO(r.content)).getnames() == ["aegis.db", "session.key", "credentials.key"]
    with admin.app_.state.store.db() as db:
        db.execute("INSERT INTO domains (name, added_at) VALUES ('example.com', 1)")
        trusted_report(db, "example.com", {**weekly_report(), "org": "=evil"})
    text = admin.get("/settings/reports.csv").text
    assert len(text.splitlines()) == 2 and "'=evil" in text and "192.0.2.1" in text


def test_weekly_mail_settings(admin, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send", lambda config, to, subject, text: sent.append((to, subject)))
    assert "Enter the mail server" in admin.post("/settings/weekly/send").text
    alerts.save(admin.app_.state.store, {"server": "s", "sender": "a@example.com", "recipient": "b@example.com", "url": ""})
    assert "Add a domain first" in admin.post("/settings/weekly/send").text
    with admin.app_.state.store.db() as db:
        db.execute("INSERT INTO domains (name, added_at) VALUES ('example.com', 1)")
    assert "The mail went to b@example.com" in admin.post("/settings/weekly/send").text and len(sent) == 1
    assert admin.post("/settings/weekly", data={"day": "9"}).status_code == 400
    r = admin.post("/settings/weekly", data={"day": "4"})
    assert "The setting is saved" in r.text and '<option value="4" selected>Friday' in r.text
    assert "is off" in admin.post("/account/weekly", data={"on": "yes"}).text, "nothing to send to without an address"
