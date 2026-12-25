#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (F-036): receiving half of the browser screenshot handoff.

Runs in the privileged suite. It reads ONLY its standard input (the stream written by
shots-send.py under the unprivileged browser account) and never opens any path that the
browser account controls. The stream is untrusted. It is admitted only if:

  - it is well formed, within MAX_TOTAL bytes, with header lines of at most MAX_LINE bytes;
  - it carries exactly the expected names, each once, and no refused (X) entry;
  - every file is at most MAX_FILE bytes and is a PNG (signature, IHDR first, bounded size).

Nothing is written unless the whole stream is admitted. Files are then created in a new
destination directory (which must not exist) with O_CREAT|O_EXCL|O_NOFOLLOW, mode 0644.

Usage: shots-receive.py <new-dest-dir> <expected-name>...   (stream on stdin)
Exit 0 admitted; 3 refused (one line "REFUSED <code>" on stdout); 2 usage.
"""

import hashlib
import os
import re
import struct
import sys

MAX_FILE = 4 * 1024 * 1024
MAX_TOTAL = 16 * 1024 * 1024
MAX_LINE = 256
MAX_DIM = 8192
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}\.png$")
PNG_SIG = b"\x89PNG\r\n\x1a\n"


class Refused(Exception):
    pass


def read_stream() -> bytes:
    data = sys.stdin.buffer.read(MAX_TOTAL + 1)
    if len(data) > MAX_TOTAL:
        raise Refused("stream-too-large")
    return data


def check_png(blob: bytes) -> tuple[int, int]:
    if len(blob) < 33 or not blob.startswith(PNG_SIG):
        raise Refused("not-png")
    length, ctype = struct.unpack(">I4s", blob[8:16])
    if ctype != b"IHDR" or length != 13:
        raise Refused("not-png")
    width, height = struct.unpack(">II", blob[16:24])
    if not (0 < width <= MAX_DIM and 0 < height <= MAX_DIM):
        raise Refused("png-dimensions")
    return width, height


def parse(data: bytes, expected: list[str]) -> dict[str, bytes]:
    pos = 0

    def line() -> str:
        nonlocal pos
        end = data.find(b"\n", pos, pos + MAX_LINE + 1)
        if end < 0:
            raise Refused("malformed-header")
        raw = data[pos:end]
        pos = end + 1
        try:
            text = raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise Refused("malformed-header") from exc
        if not text.isprintable():
            raise Refused("malformed-header")
        return text

    if line() != "AEGIS-SHOTS 1":
        raise Refused("bad-magic")
    files: dict[str, bytes] = {}
    entries = 0
    while True:
        parts = line().split(" ")
        if parts[0] == "END":
            if len(parts) != 2 or parts[1] != str(entries):
                raise Refused("bad-trailer")
            break
        entries += 1
        if entries > len(expected):
            raise Refused("unexpected-entry")
        if parts[0] == "X" and len(parts) == 3:
            raise Refused(f"sender-refused-{parts[2]}" if re.fullmatch(r"[a-z-]{1,40}", parts[2]) else "sender-refused")
        if parts[0] != "F" or len(parts) != 3 or not re.fullmatch(r"[0-9]{1,8}", parts[2]):
            raise Refused("malformed-header")
        name, size = parts[1], int(parts[2])
        if not NAME.match(name):
            raise Refused("invalid-name")
        if name not in expected:
            raise Refused("unexpected-entry")
        if name in files:
            raise Refused("duplicate-entry")
        if size > MAX_FILE:
            raise Refused("file-too-large")
        if pos + size > len(data):
            raise Refused("truncated")
        files[name] = data[pos : pos + size]
        pos += size
    if pos != len(data):
        raise Refused("trailing-data")
    missing = [n for n in expected if n not in files]
    if missing:
        raise Refused("missing-entry")
    for blob in files.values():
        check_png(blob)
    return files


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: shots-receive.py <new-dest-dir> <expected-name>...", file=sys.stderr)
        return 2
    dest, expected = sys.argv[1], sys.argv[2:]
    if len(set(expected)) != len(expected) or not all(NAME.match(n) for n in expected):
        print("usage: expected names must be distinct *.png names", file=sys.stderr)
        return 2
    if os.path.lexists(dest):
        print("REFUSED dest-exists")
        return 3
    try:
        files = parse(read_stream(), expected)
    except Refused as exc:
        print(f"REFUSED {exc}")
        return 3
    os.mkdir(dest, 0o755)
    dfd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in expected:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dfd)
            with os.fdopen(fd, "wb") as fh:
                fh.write(files[name])
            w, h = check_png(files[name])
            print(f"admitted {name} {len(files[name])} bytes {w}x{h} sha256 {hashlib.sha256(files[name]).hexdigest()}")
    finally:
        os.close(dfd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
