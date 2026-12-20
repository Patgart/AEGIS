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

Usage: docker save IMAGE | layer-inventory.py [depth] [--base BASE.tar] [--skip PREFIX,...]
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
    """Archive member name without a leading ``./`` or ``/`` and without a trailing ``/``."""
    while name.startswith(("./", "/")):
        name = name[1:] if name.startswith("/") else name[2:]
    return name.rstrip("/")


def kind(member: tarfile.TarInfo) -> str:
    return (
        "f" if member.isreg() else "d" if member.isdir() else "l" if member.issym() else "h" if member.islnk() else "o"
    )


def apply(rootfs: dict[str, str], layer: tarfile.TarFile) -> None:
    """Apply one layer to ``rootfs`` (path -> normalised entry) per the OCI whiteout rules."""
    for m in layer:
        path = norm(m.name)
        head, _, base = path.rpartition("/")
        if base == ".wh..wh..opq":
            prefix = head + "/"
            for key in [k for k in rootfs if k.startswith(prefix)]:
                del rootfs[key]
            continue
        if base.startswith(".wh."):
            gone = (head + "/" if head else "") + base[4:]
            for key in [k for k in rootfs if k == gone or k.startswith(gone + "/")]:
                del rootfs[key]
            continue
        if not m.isdir():
            for key in [k for k in rootfs if k.startswith(path + "/")]:
                del rootfs[key]
        digest = ""
        if m.isreg():
            digest = hashlib.sha256(layer.extractfile(m).read()).hexdigest()  # type: ignore[union-attr]
        rootfs[path] = f"{kind(m)}\t{m.mode:o}\t{m.uid}:{m.gid}\t{m.size if m.isreg() else 0}\t{digest}\t{m.linkname}"


def flatten(data: bytes) -> dict[str, str]:
    rootfs: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as outer:
        for name in layer_names(outer):
            with tarfile.open(fileobj=outer.extractfile(name), mode="r:*") as layer:  # type: ignore[arg-type]
                apply(rootfs, layer)
    return rootfs


def main(argv: list[str]) -> int:
    args = argv[1:]
    base_path = skip = None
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
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
