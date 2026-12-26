#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ADAPTER ONLY (COORD-20261226-PO-001 item 4, DEC-082 item 3): drive the offline key ring
reset (``aegisctl identity keyring-reset``, which runs ``python -m identity.keyring_reset_cmd``)
through a terminal, the way an operator would, in a disposable test installation.

python3 identity-host-reset.py [--wrong] -- <command...>

The command runs on a pseudo-terminal, because both aegisctl and the reset command refuse
anything else. The adapter reads the installation id the command shows and types it back
(``--wrong``: types a different id, so the reset must change nothing). The reset handles no
secret, so the transcript is printed as it is. Exit status: the command's own; 90 when the
adapter could not complete the dialogue (prompt not seen within the deadline).
"""

from __future__ import annotations

import os
import pty
import re
import select
import sys
import time

DEADLINE = 300.0
PROMPT = "Type the installation id to confirm: "


def main() -> int:
    args = sys.argv[1:]
    wrong = args[:1] == ["--wrong"]
    if wrong:
        args = args[1:]
    if len(args) < 2 or args[0] != "--":
        print(__doc__, file=sys.stderr)
        return 2
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp(args[1], args[1:])  # noqa: S606 - the suite's fixed command, no shell
    text = ""
    status = 90
    answered = False

    def read_more(deadline: float) -> bool:
        nonlocal text
        ready, _, _ = select.select([fd], [], [], max(0.0, min(deadline - time.monotonic(), 1.0)))
        if not ready:
            return True
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            return False
        if not chunk:
            return False
        text += chunk.decode(errors="replace").replace("\r\n", "\n")
        return True

    try:
        end = time.monotonic() + DEADLINE
        while time.monotonic() < end:
            if not answered and PROMPT in text:
                found = re.search(r"Identity key ring reset for installation (\S+)\.", text)
                if not found:
                    break
                os.write(fd, (("not-" if wrong else "") + found.group(1)).encode() + b"\r")
                answered = True
            if not read_more(end):
                break
        _, raw = os.waitpid(pid, 0)
        status = os.waitstatus_to_exitcode(raw)
        if status < 0:  # killed by a signal (a crash test): reported like a shell does
            status = 128 - status
    finally:
        if status == 90:
            try:
                os.kill(pid, 9)
                os.waitpid(pid, 0)
            except (ProcessLookupError, ChildProcessError):
                pass
        print("key ring reset transcript:")
        print(text.rstrip())
        print(f"confirmation typed: {'wrong id' if wrong else 'installation id' if answered else 'none'}")
        print(f"command exit status: {status}")
    return status


if __name__ == "__main__":
    sys.exit(main())
