# SPDX-License-Identifier: AGPL-3.0-only
"""Backup set writer, verifier and bounded quarantine for format aegis-backup/1 (WP-009, DEV-901).

Offline tooling. It does not touch aegisctl, Compose, db-init, the image or product settings.
A set is a directory holding manifest.json and the member files it lists. Completeness is
checked against the directory itself: every file except the manifest must be listed, and every
listed file must exist with the recorded size and SHA-256. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

FORMAT = "aegis-backup/1"
MANIFEST = "manifest.json"
KINDS = frozenset({"full", "database", "configuration"})
QUARANTINE_LIMIT = 8  # bounded: the oldest entry is never evicted, a new one is refused when full


class BackupRefused(Exception):
    """The set cannot be used. The message names the rule that failed."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _keyring_rules(keyring: dict[str, Any]) -> None:
    for field in ("active_id", "live_ids", "historical"):
        if field not in keyring:
            raise BackupRefused(f"keyring section lacks {field}")
    live = set(keyring["live_ids"])
    historical = {entry["key_id"] for entry in keyring["historical"]}
    if keyring["active_id"] not in live:
        raise BackupRefused("active key id is not a live id")
    if live & historical:
        raise BackupRefused("a key id is both live and historical")
    for key_id in live | historical:
        if not (len(key_id) == 16 and all(c in "0123456789abcdef" for c in key_id)):
            raise BackupRefused("key id does not match the ring key id format")


def write_set(
    target: Path,
    kind: str,
    set_id: str,
    members: dict[str, bytes],
    keyring: dict[str, Any],
    release: str,
    database: dict[str, Any],
) -> dict[str, Any]:
    """Write a complete set into an empty directory and return its manifest."""
    if kind not in KINDS:
        raise BackupRefused("unknown backup kind")
    if target.exists() and any(target.iterdir()):
        raise BackupRefused("target directory is not empty")
    _keyring_rules(keyring)
    target.mkdir(parents=True, exist_ok=True)
    listed = []
    for name in sorted(members):
        if name == MANIFEST or ".." in Path(name).parts or Path(name).is_absolute():
            raise BackupRefused("member path is not allowed")
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(members[name])
        listed.append({"path": name, "size": path.stat().st_size, "sha256": _sha256(path)})
    manifest = {
        "format": FORMAT,
        "kind": kind,
        "set_id": set_id,
        "created": int(time.time()),
        "release": release,
        "database": database,
        "keyring": keyring,
        "members": listed,
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def verify_set(directory: Path) -> dict[str, Any]:
    """Return the manifest if the set is complete and unchanged, otherwise raise BackupRefused."""
    manifest_path = directory / MANIFEST
    if not manifest_path.is_file():
        raise BackupRefused("manifest is missing")
    try:
        manifest = json.loads(manifest_path.read_text())
    except (ValueError, UnicodeDecodeError) as error:
        raise BackupRefused("manifest is not valid JSON") from error
    if manifest.get("format") != FORMAT:
        raise BackupRefused("unknown format")
    for field in ("kind", "set_id"):
        if not manifest.get(field):
            raise BackupRefused(f"mandatory field {field} is missing")
    if manifest["kind"] not in KINDS:
        raise BackupRefused("unknown backup kind")
    _keyring_rules(manifest.get("keyring", {}))
    listed = {entry["path"]: entry for entry in manifest.get("members", [])}
    actual = {
        p.relative_to(directory).as_posix()
        for p in directory.rglob("*")
        if p.is_file() and p.relative_to(directory).as_posix() != MANIFEST
    }
    if actual - set(listed):
        raise BackupRefused("an unlisted file is present")
    if set(listed) - actual:
        raise BackupRefused("a listed member is missing")
    for name, entry in listed.items():
        path = directory / name
        if path.is_symlink() or path.stat().st_size != entry["size"] or _sha256(path) != entry["sha256"]:
            raise BackupRefused(f"member {name} changed")
    return manifest


def quarantine(directory: Path, root: Path, reason: str) -> Path:
    """Move a refused set into the quarantine root with its reason. Bounded to QUARANTINE_LIMIT."""
    root.mkdir(parents=True, exist_ok=True)
    entries = [p for p in root.iterdir() if p.is_dir()]
    if len(entries) >= QUARANTINE_LIMIT:
        raise BackupRefused("quarantine is full; an operator must clear it")
    dest = root / f"{int(time.time())}-{hashlib.sha256(directory.name.encode()).hexdigest()[:8]}"
    shutil.move(str(directory), str(dest))
    (dest / "reason.txt").write_text(reason + "\n")
    return dest


def remove_tree_guarded(directory: Path) -> None:
    """Remove a directory this tool wrote itself. Refuses anything that is not a backup set."""
    if not (directory / MANIFEST).is_file():
        raise BackupRefused("refusing to remove a directory without a manifest")
    shutil.rmtree(os.fspath(directory))
