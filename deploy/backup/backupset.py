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


# --- archive (age, test use of the pinned binary; see docs/THIRD_PARTY.md) -----------------------

AGE_ENV = "AEGIS_AGE_BIN"
OPERATOR_FORMAT = "aegis-backup-operator/1"


def _age_binary() -> str:
    binary = os.environ.get(AGE_ENV, "")
    if not binary or not Path(binary).is_file():
        raise BackupRefused(f"{AGE_ENV} does not name the pinned age binary")
    return binary


def operator_record(manifest: dict[str, Any], archive_sha256: str) -> dict[str, Any]:
    """The record an operator keeps beside an archive: identity of the set, not its contents."""
    return {
        "format": OPERATOR_FORMAT,
        "set_id": manifest["set_id"],
        "kind": manifest["kind"],
        "release": manifest.get("release"),
        "created": manifest.get("created"),
        "archive_sha256": archive_sha256,
    }


def archive_set(directory: Path, archive: Path, recipient: str) -> dict[str, Any]:
    """Verify the set, tar it deterministically, encrypt it to one age recipient. Returns the record."""
    import io
    import subprocess
    import tarfile

    manifest = verify_set(directory)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for path in sorted(directory.rglob("*")):
            if path.is_file() and not path.is_symlink():
                info = tarfile.TarInfo(path.relative_to(directory).as_posix())
                data = path.read_bytes()
                info.size = len(data)
                info.mtime = 0
                info.mode = 0o600
                tar.addfile(info, io.BytesIO(data))
    plain = archive.with_suffix(".tar")
    plain.write_bytes(buffer.getvalue())
    try:
        subprocess.run([_age_binary(), "-r", recipient, "-o", str(archive), str(plain)], check=True)
    finally:
        plain.unlink()
    return operator_record(manifest, _sha256(archive))


def unarchive_set(archive: Path, identity: Path, dest: Path, expected_sha256: str) -> dict[str, Any]:
    """Check the archive digest, decrypt with the identity, extract safely and verify the set."""
    import io
    import subprocess
    import tarfile

    if _sha256(archive) != expected_sha256:
        raise BackupRefused("archive digest does not match the operator record")
    if dest.exists() and any(dest.iterdir()):
        raise BackupRefused("restore destination is not empty")
    result = subprocess.run([_age_binary(), "-d", "-i", str(identity), str(archive)], capture_output=True, check=False)
    if result.returncode != 0:
        raise BackupRefused("archive does not decrypt with this identity")
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r") as tar:
        for member in tar.getmembers():
            name = Path(member.name)
            if not member.isfile() or name.is_absolute() or ".." in name.parts:
                raise BackupRefused("archive contains an entry that is not a plain file in the set")
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            source = tar.extractfile(member)
            if source is None:
                raise BackupRefused("archive entry cannot be read")
            target.write_bytes(source.read())
    return verify_set(dest)
