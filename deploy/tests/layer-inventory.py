#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (COORD-20261220-PO-002): per-layer file inventory of a saved image.

Reads ``docker save`` output (Docker or OCI layout; plain or gzip layers) on stdin. For each layer,
in manifest order, it prints:
- the layer digest, the regular-file byte total, the entry count and whiteouts;
- the SHA-256 of a normalised listing (path, type, mode, uid:gid, size, link target; no timestamps);
- byte and entry totals per directory, at most ``depth`` levels deep (default 3).

Two builds whose contents differ only in timestamps give identical listing digests. When the digests
differ, the directory table localises the difference.

Usage: docker save IMAGE | layer-inventory.py [depth]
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


def kind(member: tarfile.TarInfo) -> str:
    return (
        "f" if member.isreg() else "d" if member.isdir() else "l" if member.issym() else "h" if member.islnk() else "o"
    )


def main(argv: list[str]) -> int:
    depth = int(argv[1]) if len(argv) > 1 else 3
    data = sys.stdin.buffer.read()
    with tarfile.open(fileobj=io.BytesIO(data)) as outer:
        for number, name in enumerate(layer_names(outer)):
            raw = outer.extractfile(name).read()  # type: ignore[union-attr]
            entries: list[str] = []
            dirs: dict[str, list[int]] = defaultdict(lambda: [0, 0])
            total = whiteouts = 0
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as layer:
                for m in layer:
                    path = m.name.lstrip("./")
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
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
