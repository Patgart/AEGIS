#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (COORD-20261220-PO-002): per-layer file inventory of a saved image.

Reads ``docker save`` output (Docker or OCI layout; plain or gzip layers) on stdin. For each layer,
in manifest order, it prints:
- the layer digest, the regular-file byte total, the entry count and whiteouts;
- the SHA-256 of a normalised listing (path, type, mode, uid:gid, size, link target; no timestamps);
- byte and entry totals per directory, at most ``depth`` levels deep (default 3).

Two builds whose contents differ only in timestamps give identical listing digests. When the digests
differ, the directory table localises the difference. Finally it applies the layers in order (OCI
whiteouts and opaque directories honoured) and prints one digest of the resulting root filesystem:
path, type, mode, owner, size, content SHA-256 and link target, without timestamps. Equal rootfs
digests mean the image filesystems are identical, however the layers were split.

With ``--base BASE.tar`` (``docker save`` of the base image) it also prints every root filesystem
entry that differs from the base image ("delta" lines: added, changed or removed). Paths under the
comma-separated ``--skip`` prefixes are left out of the delta lines, but never out of the digest.

It also prints entry count, bytes and digest per top-level directory ("subtree" lines, plus
``opt/venv``), so two builds can be compared for the application and virtualenv contents too.

With ``--export FLAT.tar`` (``docker export`` of a container created from the same image and never
started) it compares the layer-derived root filesystem with the engine's own flattened filesystem,
entry by entry, leaving out only the paths the engine adds to every container (RUNTIME_PATHS). It
prints "export-check MATCH" or each differing path, and then exits 1 (F-040 cross-check).
A path named with ``--known PATH`` is still printed ("export-known" line) but does not fail the
check; the suite names only ``etc/group-`` (see the WP-002 readiness packet, section 3).

Usage: docker save IMAGE | layer-inventory.py [depth] [--base BASE.tar] [--skip PREFIX,...]
       [--export FLAT.tar [--known PATH ...]]
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
from collections import defaultdict


def layer_names(outer: tarfile.TarFile) -> list[str]:
    names = set(outer.getnames())
    if "manifest.json" in names:
        manifest = json.load(outer.extractfile("manifest.json"))  # type: ignore[arg-type]
        return list(manifest[0]["Layers"])
    index = json.load(outer.extractfile("index.json"))  # type: ignore[arg-type]
    desc = index["manifests"][0]
    while True:
        blob = json.load(outer.extractfile("blobs/" + desc["digest"].replace(":", "/")))  # type: ignore[arg-type]
        if "layers" in blob:
            return ["blobs/" + layer["digest"].replace(":", "/") for layer in blob["layers"]]
        desc = blob["manifests"][0]


def norm(name: str) -> str:
    """Archive member name without a leading ``./`` or ``/`` and without a trailing ``/``; the root is ``""``."""
    while name.startswith(("./", "/")):
        name = name[1:] if name.startswith("/") else name[2:]
    name = name.rstrip("/")
    return "" if name == "." else name


def kind(member: tarfile.TarInfo) -> str:
    return (
        "f" if member.isreg() else "d" if member.isdir() else "l" if member.issym() else "h" if member.islnk() else "o"
    )


def record(member: tarfile.TarInfo, content: bytes | None, rootfs: dict[str, str]) -> str:
    """Normalised entry: type, mode, uid:gid, size, content SHA-256, link target (no timestamps).

    A hard link is recorded as the regular file it names, because which path of a link set is stored
    as the file depends on the archiver's traversal order (layer and engine export differ).
    """
    if member.islnk():
        target = rootfs.get(norm(member.linkname), "")
        fields = target.split("\t")
        if len(fields) == 6 and fields[0] == "f":
            return f"f\t{member.mode:o}\t{member.uid}:{member.gid}\t{fields[3]}\t{fields[4]}\t"
        return f"h\t{member.mode:o}\t{member.uid}:{member.gid}\t0\t\t{norm(member.linkname)}"
    digest = hashlib.sha256(content).hexdigest() if member.isreg() and content is not None else ""
    size = member.size if member.isreg() else 0
    return f"{kind(member)}\t{member.mode:o}\t{member.uid}:{member.gid}\t{size}\t{digest}\t{member.linkname}"


def apply(rootfs: dict[str, str], layer: tarfile.TarFile) -> None:
    """Apply one layer to ``rootfs`` (path -> normalised entry) per the OCI whiteout rules.

    Two passes (F-040): whiteouts and opaque markers act on the lower layers only, wherever they
    appear in the archive, so entries of the same layer survive a marker listed after them. An
    opaque marker at the archive root hides every inherited path. Then the layer's own entries are
    added in archive order.
    """
    members = list(layer)
    lower = list(rootfs)
    hidden: set[str] = set()
    for m in members:
        head, _, base = norm(m.name).rpartition("/")
        if base == ".wh..wh..opq":
            prefix = head + "/" if head else ""
            hidden.update(k for k in lower if k.startswith(prefix) and k != head)
        elif base.startswith(".wh."):
            gone = (head + "/" if head else "") + base[4:]
            hidden.update(k for k in lower if k == gone or k.startswith(gone + "/"))
    for key in hidden:
        del rootfs[key]
    for m in members:
        path = norm(m.name)
        if path.rpartition("/")[2].startswith(".wh."):
            continue
        if not m.isdir():
            for key in [k for k in rootfs if k.startswith(path + "/")]:
                del rootfs[key]
        content = layer.extractfile(m).read() if m.isreg() else None  # type: ignore[union-attr]
        rootfs[path] = record(m, content, rootfs)


# Paths the engine creates or mounts for every container (init layer); left out of the export check.
RUNTIME_PATHS = (".dockerenv", "dev", "proc", "sys", "etc/hosts", "etc/hostname", "etc/resolv.conf", "etc/mtab")


def runtime_path(path: str) -> bool:
    return path == "" or any(path == p or path.startswith(p + "/") for p in RUNTIME_PATHS)


def read_export(path: str) -> dict[str, str]:
    """Root filesystem from ``docker export`` of a created (never started) container."""
    flat: dict[str, str] = {}
    with tarfile.open(path, mode="r:*") as tar:
        for m in tar:
            name = norm(m.name)
            content = tar.extractfile(m).read() if m.isreg() else None  # type: ignore[union-attr]
            flat[name] = record(m, content, flat)
    return flat


def subtrees(rootfs: dict[str, str]) -> dict[str, list]:
    """Entry count, bytes and digest per top-level directory, plus ``opt/venv`` and ``app``."""
    groups: dict[str, list[str]] = defaultdict(list)
    for key, value in sorted(rootfs.items()):
        top = key.split("/", 1)[0] or "/"
        groups[top].append(f"{key}\t{value}")
        if key == "opt/venv" or key.startswith("opt/venv/"):
            groups["opt/venv"].append(f"{key}\t{value}")
    out = {}
    for name, lines in sorted(groups.items()):
        size = sum(int(line.split("\t")[4]) for line in lines)
        out[name] = [len(lines), size, hashlib.sha256("\n".join(lines).encode()).hexdigest()]
    return out


def flatten(data: bytes) -> dict[str, str]:
    rootfs: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as outer:
        for name in layer_names(outer):
            with tarfile.open(fileobj=outer.extractfile(name), mode="r:*") as layer:  # type: ignore[arg-type]
                apply(rootfs, layer)
    return rootfs


def main(argv: list[str]) -> int:
    args = argv[1:]
    base_path = skip = export_path = None
    known: set[str] = set()
    while "--known" in args:
        i = args.index("--known")
        known.add(args[i + 1])
        del args[i : i + 2]
    if "--export" in args:
        i = args.index("--export")
        export_path = args[i + 1]
        del args[i : i + 2]
    if "--base" in args:
        i = args.index("--base")
        base_path = args[i + 1]
        del args[i : i + 2]
    if "--skip" in args:
        i = args.index("--skip")
        skip = tuple(p for p in args[i + 1].split(",") if p)
        del args[i : i + 2]
    depth = int(args[0]) if args else 3
    data = sys.stdin.buffer.read()
    rootfs: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as outer:
        for number, name in enumerate(layer_names(outer)):
            raw = outer.extractfile(name).read()  # type: ignore[union-attr]
            entries: list[str] = []
            dirs: dict[str, list[int]] = defaultdict(lambda: [0, 0])
            total = whiteouts = 0
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as layer:
                for m in layer:
                    path = norm(m.name)
                    if path.rsplit("/", 1)[-1].startswith(".wh."):
                        whiteouts += 1
                    size = m.size if m.isreg() else 0
                    total += size
                    entries.append(f"{path}\t{kind(m)}\t{m.mode:o}\t{m.uid}:{m.gid}\t{size}\t{m.linkname}")
                    key = "/".join(path.split("/")[:depth]) if "/" in path else path
                    dirs[key][0] += size
                    dirs[key][1] += 1
            listing = hashlib.sha256("\n".join(sorted(entries)).encode()).hexdigest()
            print(
                f"layer {number} sha256:{hashlib.sha256(raw).hexdigest()} bytes={total} "
                f"entries={len(entries)} whiteouts={whiteouts} listing={listing}"
            )
            for key in sorted(dirs):
                print(f"  {number} {dirs[key][0]:>12} {dirs[key][1]:>7} {key}")
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as layer:
                apply(rootfs, layer)
    merged = "\n".join(f"{k}\t{v}" for k, v in sorted(rootfs.items()))
    files = sum(1 for v in rootfs.values() if v.startswith("f"))
    size = sum(int(v.split("\t")[3]) for v in rootfs.values())
    print(
        f"rootfs entries={len(rootfs)} files={files} bytes={size} digest={hashlib.sha256(merged.encode()).hexdigest()}"
    )
    for name, (count, size, digest) in subtrees(rootfs).items():
        print(f"subtree {name} entries={count} bytes={size} digest={digest}")
    status = 0
    if export_path:
        flat = read_export(export_path)
        mine = {k: v for k, v in rootfs.items() if not runtime_path(k)}
        theirs = {k: v for k, v in flat.items() if not runtime_path(k)}
        differ = sorted(k for k in set(mine) | set(theirs) if mine.get(k) != theirs.get(k))
        for key in differ:
            label = "export-known" if key in known else "export-mismatch"
            print(f"{label} {key}\tlayers={mine.get(key, '<absent>')}\texport={theirs.get(key, '<absent>')}")
        differ = [k for k in differ if k not in known]
        print(
            f"export-check {'MATCH' if not differ else 'MISMATCH'} compared={len(mine)} "
            f"export-entries={len(flat)} excluded={','.join(RUNTIME_PATHS)} "
            f"known={','.join(sorted(known)) or '-'} differences={len(differ)}"
        )
        status = 1 if differ else 0
    if base_path:
        with open(base_path, "rb") as fh:
            base = flatten(fh.read())
        for key in sorted(set(base) | set(rootfs)):
            if skip and key.startswith(skip):
                continue
            if key not in rootfs:
                print(f"delta - {key}")
            elif base.get(key) != rootfs[key]:
                print(f"delta {'+' if key not in base else '~'} {key}\t{rootfs[key]}")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv))
