#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (F-036): sending half of the browser screenshot handoff.

Runs as the unprivileged browser account (never as root), so every read of the
browser-controlled run directory happens with that account's rights. It writes a framed
stream to stdout; the privileged suite only ever reads that stream (shots-receive.py) and
never opens a path inside the run directory.

Usage: python3 -I - <shots-dir> < shots-send.py      (stdin = this script)

Stream (ASCII header lines, raw file bytes after each F line):
    AEGIS-SHOTS 1
    F <name> <size>        followed by exactly <size> bytes
    X <name> <reason>      an entry the sender refused (the receiver refuses the handoff)
    END <entries>
The sender never follows links, never opens anything but regular files with one link, and
never sends more than MAX_FILE bytes of one file. The receiver re-checks everything.
"""

import os
import re
import stat
import sys

MAX_FILE = 4 * 1024 * 1024
MAX_ENTRIES = 16
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}\.png$")


def main() -> int:
    if os.geteuid() == 0 or os.getuid() == 0:
        print("shots-send: refusing to run as root", file=sys.stderr)
        return 2
    shots = sys.argv[1]
    out = sys.stdout.buffer
    out.write(b"AEGIS-SHOTS 1\n")
    dfd = os.open(shots, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    names = sorted(os.listdir(dfd))
    count = 0
    for name in names[: MAX_ENTRIES + 1]:
        count += 1
        shown = name if NAME.match(name) else "invalid-name"
        if count > MAX_ENTRIES:
            out.write(f"X {shown} too-many-entries\n".encode())
            break
        if not NAME.match(name):
            out.write(b"X invalid-name invalid-name\n")
            continue
        st = os.lstat(name, dir_fd=dfd)
        if not stat.S_ISREG(st.st_mode):
            out.write(f"X {name} not-regular\n".encode())
            continue
        if st.st_nlink != 1:
            out.write(f"X {name} multiple-links\n".encode())
            continue
        if st.st_size > MAX_FILE:
            out.write(f"X {name} too-large\n".encode())
            continue
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        except OSError:
            out.write(f"X {name} open-failed\n".encode())
            continue
        with os.fdopen(fd, "rb") as fh:
            fst = os.fstat(fh.fileno())
            if not stat.S_ISREG(fst.st_mode) or (fst.st_dev, fst.st_ino) != (st.st_dev, st.st_ino):
                out.write(f"X {name} changed\n".encode())
                continue
            data = fh.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            out.write(f"X {name} too-large\n".encode())
            continue
        out.write(f"F {name} {len(data)}\n".encode())
        out.write(data)
    os.close(dfd)
    out.write(f"END {count}\n".encode())
    out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
