import io
import os
import sqlite3
import stat
import tarfile

import pytest

from aegis import alerts, backups


@pytest.fixture
def target(tmp_path, monkeypatch):
    folder = tmp_path / "backup"
    folder.mkdir()
    monkeypatch.setenv("AEGIS_BACKUP", str(folder))
    return folder


def test_only_a_mounted_folder_counts(store, target):
    backups.daily(store)
    assert backups.folder() is None and not list(target.iterdir()) and backups.state(store) == {}


def test_daily_copies(store, target, monkeypatch):
    monkeypatch.setattr(os.path, "ismount", lambda p: True)
    for day in range(1, 9):
        (target / f"aegis-2020-01-0{day}.tar").write_text("old")
    (target / "mine.tar").write_text("not from AEGIS")
    store.set_setting("mark", "here")
    backups.daily(store)
    names = sorted(p.name for p in target.iterdir())
    assert len(names) == 8 and "mine.tar" in names and "aegis-2020-01-02.tar" not in names and "aegis-2020-01-03.tar" in names
    copy = target / backups.state(store)["name"]
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    with tarfile.open(copy) as tar:
        assert tar.getnames() == ["aegis.db", "session.key", "credentials.key"]
        (target / "check.db").write_bytes(tar.extractfile("aegis.db").read())
    assert sqlite3.connect(target / "check.db").execute("SELECT value FROM settings WHERE key='mark'").fetchone() == ("here",)
    before = copy.stat().st_mtime_ns
    backups.daily(store)
    assert copy.stat().st_mtime_ns == before, "one copy a day"
    assert not list(store.data_dir.glob("backup-*"))


def test_a_failure_is_reported_and_tried_again(store, target, monkeypatch):
    monkeypatch.setattr(os.path, "ismount", lambda p: True)
    clock = [1_800_000_000]
    monkeypatch.setattr(backups, "now", lambda: clock[0])
    good = backups.write

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backups, "write", full)
    backups.daily(store)
    assert backups.state(store)["error"] == "No space left on device" and not list(target.iterdir())
    monkeypatch.setattr(alerts, "now", lambda: clock[0])
    assert [i["key"] for i in alerts.system_items(store)] == ["backup-failed"]
    monkeypatch.setattr(backups, "write", good)
    clock[0] += 60
    backups.daily(store)
    assert backups.state(store)["error"], "not again within the hour"
    clock[0] += 3600
    backups.daily(store)
    assert backups.state(store)["error"] == "" and len(list(target.iterdir())) == 1


def test_written_copy_is_complete(store):
    out = io.BytesIO()
    backups.write(store.data_dir, store.secrets_dir, out)
    out.seek(0)
    assert tarfile.open(fileobj=out).getnames() == ["aegis.db", "session.key", "credentials.key"]
