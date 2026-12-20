#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY: synthetic fixtures for deploy/tests/layer-inventory.py.

Each case builds a small ``docker save`` style archive. It checks that:
- a layer that re-copies an unchanged file gives the same root filesystem digest as one that does
  not;
- a changed file gives a different digest;
- whiteouts and opaque directories are applied;
- names that start with a dot are kept.

Exits 1 on any failure.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "layer-inventory.py"
failures = 0


def layer(entries: list[tuple[str, bytes | None]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def image(layers: list[bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        names = []
        for number, data in enumerate(layers):
            info = tarfile.TarInfo(f"layer{number}.tar")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
            names.append(info.name)
        manifest = json.dumps([{"Layers": names}]).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(manifest)
        tar.addfile(info, io.BytesIO(manifest))
    return buf.getvalue()


def rootfs(layers: list[bytes]) -> str:
    out = subprocess.run(
        [sys.executable, "-I", str(TOOL)], input=image(layers), capture_output=True, check=True
    ).stdout.decode()
    return next(line for line in out.splitlines() if line.startswith("rootfs "))


def check(label: str, ok: bool, detail: str) -> None:
    global failures
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'} {label}: {detail}")


def main() -> int:
    base = layer([("etc", None), ("etc/a", b"1"), ("etc/.hidden", b"h"), ("d", None), ("d/x", b"x")])
    plain = rootfs([base, layer([(".wh.d", b"")])])
    recopied = rootfs([base, layer([("etc/a", b"1"), (".wh.d", b"")])])
    changed = rootfs([base, layer([("etc/a", b"2"), (".wh.d", b"")])])
    opaque = rootfs([base, layer([("d/.wh..wh..opq", b""), ("d/y", b"y")])])
    check("re-copied unchanged file: same rootfs digest", plain == recopied, recopied)
    check("changed file content: different rootfs digest", plain != changed, changed)
    check("top-level whiteout removes the directory and its files", "entries=3 files=2" in plain, plain)
    check("opaque directory replaces its children", "entries=5 files=3" in opaque and opaque != rootfs([base]), opaque)
    print(f"{'FAILED' if failures else 'OK'}: {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
