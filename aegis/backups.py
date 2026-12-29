"""Copies of the whole installation: once a day into a folder of the computer, or for download."""

import json
import logging
import os
import shutil
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .store import now, snapshot

log = logging.getLogger("aegis.backups")

KEYS = ("session.key", "credentials.key")
EVERY = 86400
RETRY = 3600
KEEP = 7


def write(data, keys, out) -> None:
    """The database and the keys as one tar file, also while AEGIS runs."""
    for left in Path(data).glob("backup-*"):  # from a copy that a restart interrupted
        if left.stat().st_mtime < now() - EVERY:
            shutil.rmtree(left, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=data, prefix="backup-") as folder:
        copy = Path(folder) / "aegis.db"
        snapshot(Path(data) / "aegis.db", copy)
        with tarfile.open(fileobj=out, mode="w|") as tar:
            for path in (copy, *(Path(keys) / k for k in KEYS)):
                tar.add(path, path.name)


def folder() -> Path | None:
    """The folder for daily copies. Only a mounted one counts, because a folder inside the container is lost with it."""
    path = Path(os.environ.get("AEGIS_BACKUP", "/backup"))
    return path if os.path.ismount(path) else None


def state(store) -> dict:
    return json.loads(store.setting("backup_state", "{}"))


def files(target) -> list[Path]:
    """Own copies, oldest first. Other files in the folder are never touched."""
    return sorted(target.glob("aegis-20[0-9][0-9]-[0-9][0-9]-[0-9][0-9].tar"))


def daily(store) -> None:
    """Write a copy when the last one is a day old."""
    target, known = folder(), state(store)
    if target is None:
        if known:
            store.set_setting("backup_state", "{}")
        return
    if known.get("done", 0) + EVERY > now() or known.get("tried", 0) + RETRY > now():
        return
    known["tried"] = now()
    partial = target / "aegis-partial.tmp"
    try:
        with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
            write(store.data_dir, store.secrets_dir, out)
            out.flush()
            os.fsync(out.fileno())
        name = f"aegis-{datetime.now(UTC):%Y-%m-%d}.tar"
        os.replace(partial, target / name)
        for old in files(target)[:-KEEP]:
            old.unlink()
        known = {"tried": now(), "done": now(), "name": name, "size": (target / name).stat().st_size, "error": ""}
    except Exception as e:
        log.warning("The daily backup failed: %s", e)
        known["error"] = (e.strerror if isinstance(e, OSError) and e.strerror else type(e).__name__)[:200]
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
    store.set_setting("backup_state", json.dumps(known))
