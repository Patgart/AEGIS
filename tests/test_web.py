import re

import pytest
from fastapi.testclient import TestClient

from aegis import dnscheck, sync, web

HEADERS = {"Origin": "http://testserver"}
EWS = {"kind": "ews", "server": "mail.example.com", "mailbox": "dmarc@example.com", "username": "EXAMPLE\\svc",
       "password": "top-secret", "auth": "ntlm", "folder": "", "control_mailbox": "", "ca": ""}
GRAPH = {"kind": "graph", "mailbox": "dmarc@example.com", "control_mailbox": "boss@example.com", "folder": "",
         **{f: "00000000-0000-0000-0000-00000000000" + str(i) for i, f in enumerate(("tenant_id", "app_id", "object_id"))}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(dnscheck, "snapshot", lambda d: {
        "dmarc": {"values": ["v=DMARC1; p=none"], "error": None}, "spf": {"values": [], "error": None},
        "mx": {"values": [], "error": "LifetimeTimeout"}})
    app = web.create_app(tmp_path / "d", tmp_path / "s")
    with TestClient(app, headers=HEADERS) as c:
        c.app_ = app
        yield c


@pytest.fixture
def admin(client):
    r = client.post("/setup", data={"code": client.app_.state.setup_code, "name": "admin", "password": "long enough pw"})
    assert r.status_code == 200 and "Mailboxes" in r.text
    return client


def test_nothing_is_open_without_login(client):
    for route in client.app_.routes:
        path = getattr(route, "path", "")
        if path in ("/static", "/healthz", "/login", "/setup"):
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


@pytest.mark.parametrize("origin", ["http://evil.example", "null", ""])
def test_cross_site_posts_are_refused(admin, origin):
    assert admin.post("/domains", data={"name": "example.com"}, headers={"Origin": origin}).status_code == 403


def test_domain(admin):
    r = admin.post("/domains", data={"name": " Bücher.example. "})
    assert "xn--bcher-kva.example" in r.text and "p=none" in r.text and "Could not check" in r.text
    assert admin.post("/domains", data={"name": "<script>"}).status_code == 400
    assert "xn--bcher-kva.example" in admin.get("/").text
    assert admin.post("/domains/xn--bcher-kva.example/delete").status_code == 400
    assert "xn--bcher" not in admin.post("/domains/xn--bcher-kva.example/delete", data={"confirm": "yes"}).text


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
        sync.save_report(db, None, "example.com", {
            "policy_domain": "example.com", "org": "<script>alert(1)</script>", "report_id": "1", "begin": now - 9, "end": now,
            "policy": {"p": "<b>"}, "records": [{"ip": "<i>", "count": 4, "disposition": None, "dkim_aligned": True,
                                                 "spf_aligned": False, "header_from": None, "dkim": [], "spf": []}]})
    text = admin.get("/domains/example.com").text
    assert "<script>" not in text and "<b>" not in text and "<i>" not in text and "100.0 %" in text
