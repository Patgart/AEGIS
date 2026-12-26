#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ADAPTER ONLY (DEC-083): run ``aegisctl identity setup-token`` on a terminal, the way an
operator would, inside a disposable test installation, and keep the token it shows for the
browser test.

python3 identity-setup-token.py <token-file> -- <command...>

The command refuses anything but a terminal (the token is shown only there), so it runs on a
pseudo-terminal. The adapter reads the token from the terminal, writes it to <token-file> (mode
0600, created fresh; the suite's private run directory) and prints the transcript with the token
replaced, so the suite log never carries it. Exit status: the command's own (0 issued, 3 setup
already complete, 4 not issued); 90 when the command ended or stalled without the expected text.
"""

from __future__ import annotations

import os
import pty
import re
import select
import sys
import time
from pathlib import Path

DEADLINE = 180.0
TOKEN = re.compile(r"^    ([A-Za-z0-9_-]{43})\s*$", re.MULTILINE)


def main() -> int:
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        print(__doc__, file=sys.stderr)
        return 2
    token_path, command = Path(sys.argv[1]), sys.argv[3:]
    pid, fd = pty.fork()
    if pid == 0:  # the child: the command on the pseudo-terminal
        os.execvp(command[0], command)  # noqa: S606 - the suite's fixed command, no shell
    text = ""
    end = time.monotonic() + DEADLINE
    status = 90
    try:
        while time.monotonic() < end:
            ready, _, _ = select.select([fd], [], [], 1.0)
            if not ready:
                continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            text += chunk.decode(errors="replace").replace("\r\n", "\n")
        else:
            os.kill(pid, 9)
        _, raw = os.waitpid(pid, 0)
        if time.monotonic() < end:
            status = os.waitstatus_to_exitcode(raw)
    finally:
        found = TOKEN.search(text)
        shown = TOKEN.sub("    <redacted setup token>", text)
        print("setup-token transcript (token redacted):")
        print(shown.rstrip())
        print(f"setup-token exit status: {status}; token shown on the terminal: {'yes' if found else 'no'}")
    if status == 0:
        if not found:
            return 90
        if token_path.exists():
            token_path.unlink()
        out = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(out, "w") as fh:
            fh.write(found.group(1) + "\n")
        print("the token is in the client's private run directory (not shown)")
    return status


if __name__ == "__main__":
    sys.exit(main())
