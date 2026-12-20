#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY: synthetic fixtures for deploy/tests/layer-inventory.py.

Each case builds a small ``docker save`` style archive. It checks that:
- a layer that re-copies an unchanged file gives the same root filesystem digest as one that does
  not;
- a changed file gives a different digest;
- whiteouts and opaque directories are applied;
- names that start with a dot are kept;
- an opaque marker listed after entries of its own layer keeps those entries, and one at the
  archive root hides every inherited path (F-040);
- hard links are recorded as the file they name, whichever path the archive stores first;
- ``--export`` matches an engine-style flattened archive and fails on a difference.

Exits 1 on any failure.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "layer-inventory.py"
failures = 0


def layer(entries: list[tuple[str, bytes | str | None]]) -> bytes:
    """Archive of (name, content) entries: None is a directory, a str is a hard link to that path."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            if isinstance(data, str):
                info.type = tarfile.LNKTYPE
                info.linkname = data
                tar.addfile(info)
            elif data is None:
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


def run(layers: list[bytes], *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([sys.executable, "-I", str(TOOL), *args], input=image(layers), capture_output=True)


def rootfs(layers: list[bytes]) -> str:
    out = run(layers)
    if out.returncode != 0:
        raise SystemExit(out.stderr.decode())
    return next(line for line in out.stdout.decode().splitlines() if line.startswith("rootfs "))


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
    late = rootfs([base, layer([("d/y", b"y"), ("d/.wh..wh..opq", b"")])])
    check("late opaque marker keeps same-layer entries (F-040)", late == opaque, late)
    root = rootfs([base, layer([("n", b"n"), (".wh..wh..opq", b"")])])
    only_n = rootfs([layer([("n", b"n")])])
    check("root opaque marker hides every inherited path (F-040)", "entries=1 files=1" in root and root == only_n, root)
    file_wh = rootfs([base, layer([("etc/.wh.a", b"")])])
    without_a = rootfs([layer([("etc", None), ("etc/.hidden", b"h"), ("d", None), ("d/x", b"x")])])
    check("file whiteout removes only that file", "entries=4 files=2" in file_wh and file_wh == without_a, file_wh)
    dot_wh = rootfs([base, layer([("etc/.wh..hidden", b"")])])
    check("whiteout of a dot name removes it", "entries=4 files=2" in dot_wh and dot_wh != file_wh, dot_wh)
    readd = rootfs([base, layer([(".wh.d", b""), ("d", None), ("d/z", b"z")])])
    check("whiteout then re-created directory keeps only new children", "entries=5 files=3" in readd, readd)
    link_ab = rootfs([layer([("a", b"same"), ("b", "a")])])
    link_ba = rootfs([layer([("b", b"same"), ("a", "b")])])
    check("hard link recorded as its file, in either order", link_ab == link_ba, link_ab)
    with tempfile.TemporaryDirectory() as tmp:
        flat = Path(tmp) / "flat.tar"
        layers = [base, layer([("d/y", b"y"), ("d/.wh..wh..opq", b""), ("etc/.wh.a", b"")])]
        expect = [("etc", None), ("etc/.hidden", b"h"), ("d", None), ("d/y", b"y"), (".dockerenv", b""), ("dev", None)]
        flat.write_bytes(layer(expect))
        good = run(layers, "--export", str(flat))
        out = good.stdout.decode()
        check(
            "export check matches engine-style flat archive",
            good.returncode == 0 and "export-check MATCH" in out,
            out[-160:],
        )
        flat.write_bytes(layer([*expect, ("etc/a", b"1")]))
        known = run(layers, "--export", str(flat), "--known", "etc/a")
        out = known.stdout.decode()
        check(
            "named known path is reported but does not fail",
            known.returncode == 0 and "export-known etc/a" in out and "export-check MATCH" in out,
            out[-160:],
        )
        flat.write_bytes(layer([*expect, ("etc/a", b"1")]))
        bad = run(layers, "--export", str(flat))
        out = bad.stdout.decode()
        check(
            "export check fails on a path the layers removed",
            bad.returncode == 1 and "export-mismatch etc/a" in out and "MISMATCH" in out,
            out[-160:],
        )
        flat.write_bytes(layer([*expect, ("etc/a", b"1")]))
        known = run(layers, "--export", str(flat), "--known", "etc/a")
        out = known.stdout.decode()
        check(
            "named known path is reported but does not fail",
            known.returncode == 0 and "export-known etc/a" in out and "export-check MATCH" in out,
            out[-160:],
        )
    print(f"{'FAILED' if failures else 'OK'}: {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
