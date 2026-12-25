#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (F-036): synthetic fixtures for the screenshot handoff.

Usage:
  shots-handoff-test.py                      run the sender as the current (non-root) user
  shots-handoff-test.py --as-user <account>  as root: run the sender as <account> through
                                             setpriv (no groups, no capabilities, no new
                                             privileges), exactly as section 38 does

All inputs are generated here: tiny synthetic PNGs, a synthetic "secret" file in a root-only
directory (when run as root), links, a FIFO, a directory, oversize and non-PNG files, and
crafted streams fed straight to the receiver. Prints PASS/FAIL per case; exit 1 on any FAIL.
"""

import itertools
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SEND = os.path.join(HERE, "shots-send.py")
RECV = os.path.join(HERE, "shots-receive.py")
EXPECTED = ["preview-a.png", "preview-b.png", "preview-c.png"]
SECRET = b"SYNTHETIC-ROOT-ONLY-MARKER-7d1f"
failures = 0


def png(width: int = 4, height: int = 3, pad: int = 0) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\x00" + b"\x7f" * (width * 3) for _ in range(height))
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    if pad:
        out += chunk(b"tEXt", b"pad\x00" + b"x" * pad)
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def report(name: str, ok: bool, detail: str) -> None:
    global failures
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    failures += 0 if ok else 1


def main() -> int:
    user = None
    if len(sys.argv) == 3 and sys.argv[1] == "--as-user":
        user = sys.argv[2]
    elif len(sys.argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    if user is None and os.geteuid() == 0:
        print("as root, pass --as-user <unprivileged account>", file=sys.stderr)
        return 2
    if user is not None and os.geteuid() != 0:
        print("--as-user needs root", file=sys.stderr)
        return 2

    base = tempfile.mkdtemp(prefix="aegis-shots-test.")
    os.chmod(base, 0o755)  # noqa: S103 - the sender account must traverse to its own fixture directories
    private = os.path.join(base, "private")
    os.mkdir(private, 0o700)
    secret = os.path.join(private, "secret.png")
    with open(secret, "wb") as fh:
        fh.write(png() + SECRET)
    uid = gid = None
    if user is not None:
        import pwd

        pw = pwd.getpwnam(user)
        uid, gid = pw.pw_uid, pw.pw_gid
        if uid == 0:
            print("refusing root as the sender account", file=sys.stderr)
            return 2
    sender = [sys.executable, "-I", "-"]
    if user is not None:
        sender = [
            "setpriv",
            f"--reuid={uid}",
            f"--regid={gid}",
            "--clear-groups",
            "--inh-caps=-all",
            "--bounding-set=-all",
            "--no-new-privs",
            "--reset-env",
            *sender,
        ]
    with open(SEND, "rb") as fh:
        send_code = fh.read()
    counter = 0
    dests = itertools.count(1)

    def shots_dir(files: dict) -> str:
        nonlocal counter
        counter += 1
        d = os.path.join(base, f"run{counter}")
        os.mkdir(d, 0o700)
        for name, content in files.items():
            p = os.path.join(d, name)
            if isinstance(content, bytes):
                with open(p, "wb") as fh:
                    fh.write(content)
            elif content == "fifo":
                os.mkfifo(p)
            elif content == "dir":
                os.mkdir(p)
            elif content.startswith("symlink:"):
                os.symlink(content[8:], p)
            elif content.startswith("hardlink:"):
                os.link(os.path.join(d, content[9:]), p)
        if uid is not None:
            for root, dirs, names in os.walk(d):
                for n in dirs + names:
                    os.lchown(os.path.join(root, n), uid, gid)
            os.lchown(d, uid, gid)
        return d

    def send(d: str) -> bytes:
        r = subprocess.run([*sender, d], input=send_code, capture_output=True, timeout=30, check=False)
        return r.stdout

    def receive(stream: bytes, expected=EXPECTED) -> tuple[int, str, str]:
        dest = os.path.join(base, f"dest{next(dests)}")
        r = subprocess.run(
            [sys.executable, "-I", RECV, dest, *expected], input=stream, capture_output=True, timeout=30, check=False
        )
        return r.returncode, r.stdout.decode().strip(), dest

    def refused(name: str, d_or_stream, code: str) -> None:
        stream = send(d_or_stream) if isinstance(d_or_stream, str) else d_or_stream
        rc, out, dest = receive(stream)
        ok = rc == 3 and out == f"REFUSED {code}" and not os.path.lexists(dest) and SECRET not in stream
        report(name, ok, f"exit={rc} {out!r} dest_created={os.path.lexists(dest)} secret_in_stream={SECRET in stream}")

    good = {n: png(4 + i, 3) for i, n in enumerate(EXPECTED)}

    # Routine handoff
    d = shots_dir(good)
    rc, _out, dest = receive(send(d))

    def content(n: str) -> bytes:
        with open(os.path.join(dest, n), "rb") as fh:
            return fh.read()

    same = rc == 0 and all(content(n) == good[n] for n in EXPECTED)
    modes = rc == 0 and all(os.stat(os.path.join(dest, n)).st_mode & 0o777 == 0o644 for n in EXPECTED)
    report(
        "routine screenshots admitted byte-identical",
        same and modes and sorted(os.listdir(dest)) == EXPECTED,
        f"exit={rc} files={sorted(os.listdir(dest)) if rc == 0 else None}",
    )

    # Browser-controlled references and invalid outputs (sender as the unprivileged account)
    refused(
        "symlink to a root-only file",
        shots_dir({**good, EXPECTED[0]: f"symlink:{secret}"}),
        "sender-refused-not-regular",
    )
    refused(
        "symlink to a directory", shots_dir({**good, EXPECTED[1]: f"symlink:{private}"}), "sender-refused-not-regular"
    )
    refused(
        "dangling symlink", shots_dir({**good, EXPECTED[1]: "symlink:/nonexistent/x.png"}), "sender-refused-not-regular"
    )
    refused(
        "hard link (second name)",
        shots_dir({**good, "preview-z.png": f"hardlink:{EXPECTED[0]}"}),
        "sender-refused-multiple-links",
    )
    refused("FIFO named like a screenshot", shots_dir({**good, EXPECTED[2]: "fifo"}), "sender-refused-not-regular")
    refused("directory named like a screenshot", shots_dir({**good, EXPECTED[2]: "dir"}), "sender-refused-not-regular")
    refused("oversize file", shots_dir({**good, EXPECTED[0]: png(pad=4 * 1024 * 1024)}), "sender-refused-too-large")
    refused("non-PNG content", shots_dir({**good, EXPECTED[0]: b"#!/bin/sh\necho synthetic\n"}), "not-png")
    refused("PNG with oversized dimensions", shots_dir({**good, EXPECTED[0]: png(9000, 1)}), "png-dimensions")
    refused("extra unexpected file", shots_dir({**good, "preview-extra.png": png()}), "unexpected-entry")
    refused("missing screenshot", shots_dir({n: good[n] for n in EXPECTED[:2]}), "missing-entry")
    refused("invalid file name", shots_dir({**good, "Preview A.PNG": png()}), "sender-refused-invalid-name")
    refused(
        "too many entries",
        shots_dir({**good, **{f"preview-{i:02d}.png": png() for i in range(20)}}),
        "unexpected-entry",
    )
    link_dir = os.path.join(base, "shots-link")
    os.symlink(private, link_dir)
    refused("run directory replaced by a symlink", link_dir, "malformed-header")

    # Crafted streams straight into the receiver
    def frame(entries: list[tuple[str, bytes]], end: int | None = None) -> bytes:
        body = b"AEGIS-SHOTS 1\n"
        for n, blob in entries:
            body += f"F {n} {len(blob)}\n".encode() + blob
        return body + f"END {len(entries) if end is None else end}\n".encode()

    ok_entries = [(n, good[n]) for n in EXPECTED]
    refused("stream: path traversal name", frame([("../escape.png", png()), *ok_entries[1:]]), "invalid-name")
    refused("stream: absolute name", frame([("/etc/x.png", png()), *ok_entries[1:]]), "invalid-name")
    refused("stream: duplicate entry", frame([ok_entries[0], ok_entries[0], ok_entries[1]]), "duplicate-entry")
    refused("stream: truncated body", frame(ok_entries)[:-40], "truncated")
    refused("stream: trailing data", frame(ok_entries) + b"x", "trailing-data")
    refused("stream: wrong entry count", frame(ok_entries, end=7), "bad-trailer")
    refused("stream: bad magic", b"TAR" + frame(ok_entries)[3:], "bad-magic")
    refused("stream: declared size over limit", b"AEGIS-SHOTS 1\nF preview-a.png 99999999\n", "file-too-large")
    refused("stream: over total limit", b"AEGIS-SHOTS 1\n" + b"\n" * (16 * 1024 * 1024 + 1), "stream-too-large")
    refused("stream: non-ASCII header", b"AEGIS-SHOTS 1\nF preview-\xc3\xa4.png 1\n", "malformed-header")
    refused("stream: overlong header line", b"AEGIS-SHOTS 1\nF " + b"a" * 400 + b"\n", "malformed-header")
    refused("stream: empty", b"", "malformed-header")

    # Existing destination is never reused
    d = shots_dir(good)
    stream = send(d)
    taken = os.path.join(base, "taken")
    os.symlink(private, taken)
    r = subprocess.run(
        [sys.executable, "-I", RECV, taken, *EXPECTED], input=stream, capture_output=True, timeout=30, check=False
    )
    report(
        "existing destination refused",
        r.returncode == 3
        and r.stdout.decode().strip() == "REFUSED dest-exists"
        and os.listdir(private) == ["secret.png"],
        f"exit={r.returncode} {r.stdout.decode().strip()!r}",
    )

    # Sender refuses to run as root
    if os.geteuid() == 0:
        r = subprocess.run(
            [sys.executable, "-I", "-", d], input=send_code, capture_output=True, timeout=30, check=False
        )
        report("sender refuses root", r.returncode == 2 and r.stdout == b"", f"exit={r.returncode}")

    shutil.rmtree(base)
    print(f"{'OK' if failures == 0 else 'FAILED'}: {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
