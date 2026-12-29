import json
from datetime import timedelta

import jwt
import pytest
import reports
import servers
from servers import NOW, Mail

from aegis import net, sync
from aegis.connectors import connect, ews, graph, imap
from aegis.connectors.base import StepError, split_folder

READ_ONLY = {"CreateAssociated": False, "CreateContents": False, "CreateHierarchy": False, "Delete": False,
             "Modify": False, "Read": True, "ViewPrivateItems": False}


def mails():
    r = reports
    return [
        Mail("A+/=1", "Report Domain: example.com", r.mail(r.xml(report_id="a")), 2, ["x!example.com!1!2.xml.gz"]),
        Mail("B+/=2", "Report Domain: example.com", r.mail(r.xml(report_id="a")), 3, ["x!example.com!1!2.xml.gz"]),
        Mail("C", "Weekly file", r.mail(r.xml(report_id="c"), "zip"), 4, ["x!example.com!1!2.zip"]),
        Mail("D", "Private: salary & <bonus>", b"Subject: secret\r\n\r\nsecret", 5, ["salary.zip"]),
        Mail("E", "Report Domain: other.example", r.mail(r.xml("other.example", "e")), 6, ["x!other.example!1!2.gz"]),
        Mail("F", "Report Domain: example.com", r.mail(r.xml(report_id="old", days_ago=299)), 300, ["y.gz"]),
        Mail("G", "Report Domain: example.com", r.mail(r.xml(report_id="ancient")), 500, ["y.gz"]),
    ]


@pytest.fixture
def exchange(tmp_path, monkeypatch):
    path, pem, fingerprint = servers.make_cert(tmp_path)
    users = tmp_path / "ntlm"
    users.write_text("EXAMPLE:svc-aegis:right-password\n")
    monkeypatch.setenv("NTLM_USER_FILE", str(users))
    state = {"mailbox": "dmarc@example.com", "mails": mails(), "rights": dict(READ_ONLY), "other_open": False,
             "operations": [], "bodies": [], "page": 2}
    server = servers.ews_server(path, fingerprint, state)
    monkeypatch.setattr(net, "check_host", lambda *_: None)
    original = ews.EwsConnector.__init__

    def init(self, config, secret):
        original(self, config, secret)
        self.url = f"https://{self.host}:{server.port}/EWS/Exchange.asmx"

    monkeypatch.setattr(ews.EwsConnector, "__init__", init)
    config = {"server": "localhost", "mailbox": "dmarc@example.com", "folder": "", "control_mailbox": "boss@example.com",
              "username": "EXAMPLE\\svc-aegis", "auth": "ntlm", "ca": pem}
    yield state, config, {"password": "right-password"}
    server.close()


@pytest.fixture
def online(monkeypatch):
    state = {"mailbox": "dmarc@example.com", "mails": mails(), "other_status": 403, "bodies": [], "methods": [],
             "roles": []}
    server = servers.graph_server(state)
    monkeypatch.setattr(graph, "GRAPH", state["base"])

    def sign_in(self):
        self.token, self.token_until = "token", float("inf")

    monkeypatch.setattr(graph.GraphConnector, "_sign_in", sign_in)
    monkeypatch.setattr(graph, "token_roles", lambda _: state["roles"])
    yield state, {"mailbox": "dmarc@example.com", "folder": "", "control_mailbox": "boss@example.com",
                  "tenant_id": "t", "app_id": "a", "object_id": "o"}, graph.new_certificate()
    server.close()


def add(store, kind, config, secret):
    with store.db() as db:
        return db.execute("INSERT INTO mailboxes (name, kind, config, secret) VALUES ('m',?,?,?)",
                          (kind, json.dumps(config), store.encrypt(secret))).lastrowid


def box(store, i):
    with store.db() as db:
        return dict(db.execute("SELECT * FROM mailboxes WHERE id=?", (i,)).fetchone())


def statuses(store):
    with store.db() as db:
        return {r[0]: r[1] for r in db.execute("SELECT status, count(*) FROM messages GROUP BY status")}


def failing_step(kind, config, secret):
    with pytest.raises(StepError) as e, connect(kind, config, secret) as c:
        list(c.checks())
    return e.value


# --- the same path through storage for both kinds of Exchange -------------------------------

@pytest.mark.parametrize("kind", ["ews", "graph"])
def test_whole_way(store, request, kind):
    state, config, secret = request.getfixturevalue("exchange" if kind == "ews" else "online")
    i = add(store, kind, config, secret)
    assert sync.run_test(store, i), box(store, i)["test_result"]
    assert box(store, i)["enabled"] == 1
    syncer = sync.Syncer(store)
    syncer.sync(i)
    assert box(store, i)["last_error"] is None
    # Nobody added a domain yet: names and dates only. The private mail was never fetched.
    assert statuses(store) == {"unclaimed": 5, "ignored": 1}
    assert "D" not in state["bodies"] and "G" not in state["bodies"]
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 0

    sync.add_domain(store, "example.com")
    syncer.sync(i)
    assert statuses(store) == {"report": 3, "duplicate": 1, "unclaimed": 1, "ignored": 1}
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM records").fetchone()[0] == 6
        assert "salary" not in " ".join(db.iterdump())

    before = len(state["bodies"])
    syncer.sync(i)
    assert len(state["bodies"]) == before, "known mail must not be fetched twice"

    sync.remove_domain(store, "example.com")
    syncer.sync(i)
    assert statuses(store) == {"unclaimed": 5, "ignored": 1}
    if kind == "ews":
        assert set(state["operations"]) <= {"GetFolder", "FindFolder", "FindItem", "GetItem"}
    else:
        assert set(state["methods"]) == {"GET"}


@pytest.mark.parametrize("kind", ["ews", "graph"])
def test_one_bad_message_does_not_block_the_others(store, request, kind, monkeypatch):
    state, config, secret = request.getfixturevalue("exchange" if kind == "ews" else "online")
    state["broken"] = {"B+/=2"}
    sync.add_domain(store, "example.com")
    i, syncer = add(store, kind, config, secret), sync.Syncer(store)
    syncer.sync(i)
    assert statuses(store) == {"report": 3, "ignored": 1, "unclaimed": 1}
    assert box(store, i)["last_error"] is None and box(store, i)["last_ok"]
    state["broken"] = {}
    with store.db() as db:
        assert db.execute("SELECT tries FROM retries").fetchone()[0] == 1
        sync.request_full_scan(db)
    syncer.sync(i)  # too early for another try
    assert statuses(store)["report"] == 3
    with store.db() as db:
        db.execute("UPDATE retries SET tried=tried-?", (sync.RETRY + 1,))
        sync.request_full_scan(db)
    syncer.sync(i)
    assert statuses(store) == {"report": 3, "duplicate": 1, "ignored": 1, "unclaimed": 1}
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM retries").fetchone()[0] == 0


def test_a_failing_server_ends_the_pass_but_the_next_gets_further(store, online):
    state, config, secret = online
    state["broken"] = {m.id for m in state["mails"] if m.id != "F"}
    sync.add_domain(store, "example.com")
    i, syncer = add(store, "graph", config, secret), sync.Syncer(store)
    syncer.sync(i)
    assert box(store, i)["last_error"] and not box(store, i)["last_ok"] and statuses(store) == {}
    syncer.sync(i)
    assert statuses(store) == {"report": 1} and box(store, i)["last_error"] is None


@pytest.mark.parametrize("days", [1, 900])
def test_reports_from_the_future_are_refused(store, online, days):
    state, config, secret = online
    state["mails"] = [Mail("A", "Report Domain: example.com", reports.mail(reports.xml(days_ago=-days)), 2, ["x!example.com!1!2.gz"])]
    sync.add_domain(store, "example.com")
    i = add(store, "graph", config, secret)
    sync.Syncer(store).sync(i)
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 0
        status, detail = db.execute("SELECT status, detail FROM messages").fetchone()
        assert status == "error" and "in the future" in detail


def test_domain_added_during_a_pass_causes_another(store, exchange, monkeypatch):
    _, config, secret = exchange
    i = add(store, "ews", config, secret)
    syncer = sync.Syncer(store)
    original, done = syncer._message, []

    def message(*args):
        if len(done) == 4:
            sync.add_domain(store, "example.com")
        done.append(1)
        return original(*args)

    monkeypatch.setattr(syncer, "_message", message)
    syncer.sync(i)
    assert box(store, i)["full_scan_at"] is None
    syncer.sync(i)
    assert box(store, i)["full_scan_at"]
    assert statuses(store) == {"report": 3, "duplicate": 1, "unclaimed": 1, "ignored": 1}


def test_more_specific_domain_takes_its_reports(store, exchange):
    state, config, secret = exchange
    state["mails"] = [Mail("S", "Report Domain: shop.example.com", reports.mail(reports.xml("shop.example.com")))]
    i = add(store, "ews", config, secret)
    sync.add_domain(store, "example.com")
    sync.add_domain(store, "ample.com")
    sync.Syncer(store).sync(i)

    def owner():
        with store.db() as db:
            return db.execute("SELECT domain FROM reports").fetchone()[0]

    assert owner() == "example.com"
    sync.add_domain(store, "shop.example.com")
    assert owner() == "shop.example.com"


# --- local Exchange -------------------------------------------------------------------------

def test_ews_checks_and_version(exchange):
    _, config, secret = exchange
    with connect("ews", config, secret) as c:
        checks = list(c.checks())
    assert all(x.ok for x in checks) and "15.2.2562.53" in checks[0].detail


def test_ews_failures_name_the_step(exchange, tmp_path):
    state, config, secret = exchange
    assert failing_step("ews", config, {"password": "wrong"}).step == "sign-in"
    assert failing_step("ews", {**config, "ca": ""}, secret).step == "tls"
    assert failing_step("ews", {**config, "ca": "nonsense"}, secret).step == "tls"
    other_ca = servers.make_cert(tmp_path, "other.example")[1]
    assert failing_step("ews", {**config, "ca": other_ca}, secret).step == "tls"
    assert failing_step("ews", {**config, "mailbox": "none@example.com"}, secret).step == "access"
    assert failing_step("ews", {**config, "folder": "Missing"}, secret).step == "folder"
    state["other_open"] = True
    assert failing_step("ews", config, secret).step == "limit"


def test_ews_wrong_name_in_certificate(exchange, monkeypatch):
    _, config, secret = exchange
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, real=__import__("socket").getaddrinfo, **k: real("127.0.0.1", *a[1:], **k))
    e = failing_step("ews", {**config, "server": "wrong.example"}, secret)
    assert e.step == "tls" and "not issued for wrong.example" in e.advice
    # The option skips only the name. An unknown issuer is still refused.
    relaxed = {**config, "server": "wrong.example", "any_name": "yes"}
    with connect("ews", relaxed, secret) as c:
        assert [x.step for x in c.checks() if x.ok is None] == ["tls"]
    assert failing_step("ews", {**relaxed, "ca": ""}, secret).step == "tls"


def test_name_option_applies_to_the_tls_context():
    for any_name in (False, True):
        context = net.tls_context(any_name=any_name)
        assert context.check_hostname is not any_name and context.verify_mode is net.ssl.CERT_REQUIRED


def test_ews_notes_write_access_and_finds_subfolder(exchange):
    state, config, secret = exchange
    state["rights"]["Delete"] = True
    with connect("ews", {**config, "folder": "Inbox/Reports"}, secret) as c:
        checks = list(c.checks())
    assert [x.detail for x in checks if x.ok is None] == ["Delete"]


# --- Exchange Online ------------------------------------------------------------------------

def test_graph_refuses_too_wide_access(online):
    state, config, secret = online
    state["roles"] = ["Mail.Read"]
    assert failing_step("graph", config, secret).step == "limit"
    state["roles"] = []
    for status in (200, 404):
        state["other_status"] = status
        assert failing_step("graph", config, secret).step == "limit"


def test_graph_waits_when_busy(online):
    state, config, secret = online
    state["busy"] = 2
    with connect("graph", {**config, "folder": "Reports"}, secret) as c:
        assert all(x.ok for x in c.checks())


def test_graph_token_roles():
    assert graph.token_roles(jwt.encode({"roles": ["Mail.Read"]}, "k" * 32)) == ["Mail.Read"]
    assert graph.token_roles("opaque") == []


class Microsoft:
    """Answers the sign-in library like login.microsoftonline.com."""

    def __init__(self, cert, error=None):
        self.cert, self.error, self.posted = cert, error, None

    def request(self, session, method, url, **kwargs):
        base = "https://login.microsoftonline.com/11111111-1111-1111-1111-111111111111"
        if method.upper() == "GET":
            body = {"issuer": f"{base}/v2.0", "token_endpoint": f"{base}/oauth2/v2.0/token",
                    "authorization_endpoint": f"{base}/oauth2/v2.0/authorize", "tenant_discovery_endpoint": f"{base}/v2.0/x", "metadata": []}
        else:
            self.posted = kwargs["data"]
            body = self.error or {"access_token": "token", "expires_in": 3600, "token_type": "Bearer"}
        r = graph.requests.Response()
        r.status_code, r._content = (400 if "error" in body else 200), json.dumps(body).encode()
        return r


@pytest.mark.parametrize("code,words", [(None, ""), ("AADSTS700027", "certificate"), ("AADSTS700016", "application ID"),
                                        ("AADSTS90002", "tenant ID")])
def test_graph_sign_in_uses_the_certificate(monkeypatch, code, words):
    cert = graph.new_certificate()
    ms = Microsoft(cert, code and {"error": "invalid_client", "error_description": f"{code}: refused"})
    monkeypatch.setattr(graph.requests.Session, "request", lambda self, method, url, **k: ms.request(self, method, url, **k))
    c = graph.GraphConnector({"tenant_id": "11111111-1111-1111-1111-111111111111", "app_id": "app"}, cert)
    if code:
        with pytest.raises(StepError) as e:
            c._sign_in()
        assert e.value.step == "sign-in" and words in e.value.advice
        return
    c._sign_in()
    assert c.token == "token"
    key = graph.x509.load_pem_x509_certificate(cert["certificate"].encode()).public_key()
    claims = jwt.decode(ms.posted["client_assertion"], key, algorithms=["PS256", "RS256"], options={"verify_aud": False})
    assert claims["iss"] == "app" and ms.posted["scope"] == "https://graph.microsoft.com/.default"


# --- IMAP and shared rules ------------------------------------------------------------------

class FakeImap:
    def __init__(self, *_, **__):
        self.selected = None

    def login(self, user, password):
        if password != "right":
            raise imap.imaplib.IMAP4.error("no")

    def select(self, name, readonly):
        assert readonly
        return "OK", [b"3"]

    def response(self, _):
        return "UIDVALIDITY", [b"9"]

    def logout(self):
        pass

    def uid(self, command, *args):
        raw = reports.mail(reports.xml())
        if command == "SEARCH":
            return "OK", [b"3 5"]
        if "RFC822.SIZE" in args[1]:
            return "OK", [b"1 (UID 5 RFC822.SIZE %d)" % len(raw)]
        if "BODY.PEEK[]" in args[1]:
            return "OK", [(b"1 (UID 5 BODY[] {%d}" % len(raw), raw), b")"]
        head = b'%d (UID %d INTERNALDATE "%s" BODYSTRUCTURE ("application" "gzip" ("name" "%s")) BODY[HEADER.FIELDS (SUBJECT)] {9}'
        date = f"{NOW - timedelta(days=1):%d-%b-%Y %H:%M:%S +0000}".encode()
        return "OK", [(head % (1, 5, date, b"r!example.com!1!2.gz"), b"Subject: =?utf-8?q?M=C3=A4rz?=\r\n\r\n"), b")",
                      (head % (2, 3, date, b"holiday.zip"), b"Subject: Photos\r\n\r\n"), b")"]


def test_imap(store, monkeypatch):
    monkeypatch.setattr(imap.imaplib, "IMAP4_SSL", FakeImap)
    monkeypatch.setattr(net, "check_host", lambda *_: None)
    config = {"server": "imap.example.com", "username": "u", "folder": "", "ca": ""}
    assert failing_step("imap", config, {"password": "wrong"}).step == "sign-in"
    i = add(store, "imap", config, {"password": "right"})
    assert sync.run_test(store, i)
    sync.add_domain(store, "example.com")
    sync.Syncer(store).sync(i)
    assert statuses(store) == {"report": 1, "ignored": 1}


def test_imap_folder_names():
    assert imap._mailbox_name('Entwürfe & "x"') == '"Entw&APw-rfe &- \\"x\\""'


def test_addresses_that_lead_back_are_refused(monkeypatch):
    for host in ("localhost", "127.0.0.1", "169.254.169.254", "0.0.0.0", "::1", "::ffff:127.0.0.1"):
        with pytest.raises(StepError):
            net.check_host(host, 443)
    net.check_host("10.1.2.3", 443)


def test_split_folder():
    assert split_folder("") == split_folder("INBOX") == (False, [])
    assert split_folder("Inbox/A") == split_folder("A") == (False, ["A"])
    assert split_folder("/A/B/") == (True, ["A", "B"])


def test_interrupted_pass_continues_after_a_restart(store, exchange):
    _, config, secret = exchange
    i = add(store, "ews", config, secret)
    with store.db() as db:
        db.execute("UPDATE mailboxes SET enabled=1, last_try=?, progress='x'", (sync.now(),))
    syncer = sync.Syncer(store)
    syncer.start()
    for _ in range(100):
        if box(store, i)["last_ok"]:
            break
        sync.threading.Event().wait(0.1)
    syncer.stop()
    assert box(store, i)["last_ok"] and box(store, i)["progress"] is None
