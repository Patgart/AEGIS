"""Commands for the container: python -m aegis backup | restore | undo-update | reset NAME"""

import fcntl
import hashlib
import os
import secrets
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path

from .store import Store, now, snapshot

KEYS = ("session.key", "credentials.key")


def folders():
    return Path(os.environ.get("AEGIS_DATA", "/data")), Path(os.environ.get("AEGIS_SECRETS", "/secrets"))


def lock(data):
    """Held by the running server. Two servers, or a restore below a running one, would damage the data."""
    data.mkdir(parents=True, exist_ok=True)
    handle = open(data / "lock", "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("AEGIS is running. Stop it first: docker compose stop")
    return handle


def backup(data, keys, out):
    if out.isatty():
        sys.exit("Send the output to a file: docker compose exec -T aegis /app/bin/python -m aegis backup > aegis-backup.tar")
    with tempfile.TemporaryDirectory(dir=data) as folder:
        copy = Path(folder) / "aegis.db"
        snapshot(data / "aegis.db", copy)
        with tarfile.open(fileobj=out, mode="w|") as tar:
            for path in (copy, *(keys / k for k in KEYS)):
                tar.add(path, path.name)


def replace_database(data, new):
    """Check the file and put it in place. The present database is kept in backups."""
    with sqlite3.connect(new) as db:
        try:
            fine = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and db.execute("SELECT count(*) FROM users").fetchone()
        except sqlite3.DatabaseError:
            fine = False
    db.close()
    if not fine:
        sys.exit("This is not an intact AEGIS database. Nothing was changed.")
    current = data / "aegis.db"
    if current.exists():
        (data / "backups").mkdir(mode=0o700, exist_ok=True)
        snapshot(current, data / "backups" / "replaced.db")
    for ending in ("-wal", "-shm"):
        (data / f"aegis.db{ending}").unlink(missing_ok=True)
    os.chmod(new, 0o600)
    os.replace(new, current)


def restore(data, keys, source):
    held = lock(data)
    with tempfile.TemporaryDirectory(dir=data) as folder:
        found = {}
        try:
            with tarfile.open(fileobj=source, mode="r|") as tar:
                for member in tar:
                    if member.name not in ("aegis.db", *KEYS) or not member.isfile():
                        sys.exit("This file is not an AEGIS backup. Nothing was changed.")
                    found[member.name] = Path(folder) / member.name
                    with open(found[member.name], "wb") as f:
                        shutil.copyfileobj(tar.extractfile(member), f)
        except tarfile.TarError:
            sys.exit("This file is not an AEGIS backup. Nothing was changed.")
        if len(found) != 3:
            sys.exit("The backup is incomplete. Nothing was changed.")
        replace_database(data, found["aegis.db"])
        keys.mkdir(parents=True, exist_ok=True)
        for name in KEYS:
            fresh = keys / f"{name}.new"
            fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(found[name].read_bytes())
            os.replace(fresh, keys / name)
    held.close()
    print("Restored. Start AEGIS again: docker compose up -d")


def undo_update(data):
    held = lock(data)
    copies = sorted((data / "backups").glob("before-*.db"), key=lambda p: p.stat().st_mtime)
    if not copies:
        sys.exit("There is no copy from before an update.")
    with tempfile.TemporaryDirectory(dir=data) as folder:
        new = Path(folder) / "aegis.db"
        snapshot(copies[-1], new)
        replace_database(data, new)
    held.close()
    print(f"The database is again as in {copies[-1].name}. Start the earlier version of AEGIS now.")


def reset(data, keys, name):
    store, token = Store(data, keys), secrets.token_urlsafe(32)
    with store.db() as db:
        user = db.execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
        if user is None:
            sys.exit(f"There is no user {name}. Known: {', '.join(r[0] for r in db.execute('SELECT name FROM users'))}")
        db.execute("DELETE FROM invitations WHERE user_id=?", (user["id"],))
        db.execute("INSERT INTO invitations VALUES (?,?,?,?,?)",
                   (hashlib.sha256(token.encode()).hexdigest(), user["email"], user["role"], now() + 86400, user["id"]))
        db.execute("UPDATE users SET totp=NULL, totp_new=NULL, recovery=NULL WHERE id=?", (user["id"],))
    print(f"One-time codes of {name} are off. Open this address of AEGIS within a day to set a new password:\n/join/{token}")


def main(arguments) -> None:
    data, keys = folders()
    match arguments:
        case ["backup"]:
            backup(data, keys, sys.stdout.buffer)
        case ["restore"]:
            restore(data, keys, sys.stdin.buffer)
        case ["undo-update"]:
            undo_update(data)
        case ["reset", name]:
            reset(data, keys, name)
        case _:
            sys.exit(__doc__)
