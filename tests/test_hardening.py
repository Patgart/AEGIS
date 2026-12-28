import io
import re
import sqlite3
import subprocess
import sys
import tarfile

import pytest
from fastapi.testclient import TestClient

from aegis import codes, command, store as store_module, web
from aegis.store import Store

PASSWORD = "long enough pw"


@pytest.fixture
def app(tmp_path):
    app = web.create_app(tmp_path / "d", tmp_path / "s")
    with TestClient(app, headers={"Origin": "http://testserver"}) as c:
        c.post("/setup", data={"code": app.state.setup_code, "name": "admin", "password": PASSWORD})
        yield app, c


def browser(app):
    return TestClient(app, headers={"Origin": "http://testserver"})


def turn_on(app, c):
    secret = re.search(r"app: <code>([A-Z2-7]{32})</code>", c.post("/account/code", data={"password": PASSWORD}).text)[1]
    # The step before the present one, so that the present code is still unused.
    page = c.post("/account/code/confirm", data={"code": codes.code(secret, int(codes.time.time() // 30) - 1)}).text
    return secret, re.search(r"<pre[^>]*>([^<]+)</pre>", page)[1].split()


def test_known_values():
    """RFC 6238, appendix B, last six digits"""
    secret = codes.base64.b32encode(b"12345678901234567890").decode()
    for at, value in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
        assert codes.code(secret, at // 30) == value
        assert codes.match(secret, value, 0, at) == at // 30
        assert codes.match(secret, value, at // 30, at) == 0
        assert codes.match(secret, value, 0, at + 90) == 0


def test_code_is_needed_and_works_once(app):
    app, c = app
    assert c.post("/account/code", data={"password": "wrong"}).status_code == 400
    old = browser(app)
    old.post("/login", data={"name": "admin", "password": PASSWORD})
    secret, recovery = turn_on(app, c)
    assert len(recovery) == 8 and "Sign in" in old.get("/").text and c.get("/users").status_code == 200
    with app.state.store.db() as db:
        dump = "\n".join(db.iterdump())
    assert secret not in dump and recovery[0] not in dump
    b = browser(app)
    r = b.post("/login", data={"name": "admin", "password": PASSWORD})
    assert r.url.path == "/login/code"
    assert b.get("/users", follow_redirects=False).status_code == 303
    assert b.post("/login/code", data={"code": "000"}).status_code == 401
    code = codes.code(secret, int(codes.time.time() // 30))
    assert b.post("/login/code", data={"code": f"{code[:3]} {code[3:]}"}).url.path == "/"
    b2 = browser(app)
    b2.post("/login", data={"name": "admin", "password": PASSWORD})
    assert b2.post("/login/code", data={"code": code}).status_code == 401
    assert b2.post("/login/code", data={"code": recovery[0].upper()}).url.path == "/"
    b3 = browser(app)
    b3.post("/login", data={"name": "admin", "password": PASSWORD})
    assert b3.post("/login/code", data={"code": recovery[0]}).status_code == 401
    assert "7 recovery codes" in b2.get("/account").text


def test_code_cannot_be_guessed_or_skipped(app):
    app, c = app
    turn_on(app, c)
    b = browser(app)
    assert b.post("/login/code", data={"code": "123456"}, follow_redirects=False).headers["location"] == "/login"
    for _ in range(5):
        b.post("/login", data={"name": "admin", "password": PASSWORD})
        b.post("/login/code", data={"code": "abc"})
    b.post("/login", data={"name": "admin", "password": PASSWORD})  # the right password must not reset the count
    assert b.post("/login/code", data={"code": "abc"}).status_code == 429


def test_password_link_does_not_skip_the_code(app, tmp_path, monkeypatch, capsys):
    app, c = app
    link = re.search(r"/join/[\w-]+", c.post("/users/invite", data={"email": "a@example.com"}).text)[0]
    anna = browser(app)
    anna.post(link, data={"name": "anna", "password": PASSWORD})
    turn_on(app, anna)
    assert anna.post("/users/2/code").status_code == 403
    link = re.search(r"/join/[\w-]+", c.post("/users/2/password").text)[0]
    b = browser(app)
    assert b.post(link, data={"password": "another long pw"}).url.path == "/login/code"
    assert b.get("/account", follow_redirects=False).status_code == 303
    c.post("/users/2/code")
    assert b.post("/login", data={"name": "anna", "password": "another long pw"}).url.path == "/"
    turn_on(app, c)
    monkeypatch.setenv("AEGIS_DATA", str(tmp_path / "d"))
    monkeypatch.setenv("AEGIS_SECRETS", str(tmp_path / "s"))
    command.main(["reset", "admin"])
    link = re.search(r"/join/[\w-]+", capsys.readouterr().out)[0]
    assert browser(app).post(link, data={"password": "another long pw"}).url.path == "/"
    with pytest.raises(SystemExit):
        command.main(["reset", "nobody"])


def test_turning_codes_off(app):
    app, c = app
    turn_on(app, c)
    assert c.post("/account/code/off", data={"password": "wrong"}).status_code == 400
    c.post("/account/code/off", data={"password": PASSWORD})
    assert browser(app).post("/login", data={"name": "admin", "password": PASSWORD}).url.path == "/"


def filled(folder):
    s = Store(folder / "d", folder / "s")
    with s.db() as db:
        db.execute("INSERT INTO users (name, password_hash) VALUES ('admin','x')")
        db.execute("INSERT INTO mailboxes (name, kind, config, secret) VALUES ('m','ews','{}',?)", (s.encrypt({"password": "geheim"}),))
    return s


def test_backup_and_restore(tmp_path):
    s = filled(tmp_path / "old")
    out = io.BytesIO()
    command.backup(s.data_dir, tmp_path / "old/s", out)
    new = tmp_path / "new"
    Store(new / "d", new / "s")  # a fresh installation with other keys
    command.restore(new / "d", new / "s", io.BytesIO(out.getvalue()))
    restored = Store(new / "d", new / "s")
    with restored.db() as db:
        assert restored.decrypt(db.execute("SELECT secret FROM mailboxes").fetchone()[0]) == {"password": "geheim"}
    assert (new / "d/backups/replaced.db").exists()
    assert not [p for p in (new / "d").rglob("*") if p.is_file() and p.stat().st_mode & 0o077 and p.name != "lock"
                and not p.name.endswith(("-wal", "-shm"))]


def test_restore_refuses(tmp_path):
    s = filled(tmp_path)
    before = s.path.read_bytes()

    def tar(**files):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as t:
            for name, data in files.items():
                info = tarfile.TarInfo(name.replace("__", ".").replace("UP", "../"))
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        return io.BytesIO(out.getvalue())

    keys = {"session__key": b"a", "credentials__key": b"b"}
    for source in (io.BytesIO(b"nonsense" * 200), tar(UPevil=b"x"), tar(**keys), tar(aegis__db=b"broken" * 999, **keys)):
        with pytest.raises(SystemExit):
            command.restore(s.data_dir, tmp_path / "s", source)
    assert s.path.read_bytes() == before
    held = command.lock(s.data_dir)
    with pytest.raises(SystemExit, match="running"):
        command.restore(s.data_dir, tmp_path / "s", tar())
    held.close()


def test_copy_before_update_and_way_back(tmp_path, monkeypatch):
    filled(tmp_path)
    for version in ("9.1", "9.2", "9.3"):
        monkeypatch.setattr(store_module, "__version__", version)
        s = Store(tmp_path / "d", tmp_path / "s")
        Store(tmp_path / "d", tmp_path / "s")  # an ordinary restart makes no copy
        with s.db() as db:
            db.execute("INSERT INTO users (name, password_hash) VALUES (?,'x')", (version,))
    assert {p.name for p in (tmp_path / "d/backups").iterdir()} == {"before-9.2.db", "before-9.3.db"}
    command.undo_update(tmp_path / "d")
    with sqlite3.connect(tmp_path / "d/aegis.db") as db:
        assert {r[0] for r in db.execute("SELECT name FROM users")} == {"admin", "9.1", "9.2"}


def test_commands_start(tmp_path):
    r = subprocess.run([sys.executable, "-m", "aegis", "nonsense"], capture_output=True, text=True)
    assert r.returncode == 1 and "backup" in r.stderr
