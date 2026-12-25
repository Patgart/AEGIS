#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ADAPTER ONLY (COORD-20261225-PO-011 item 1): drive the approved host recovery command
(``python -m identity.recover <username>``, ADR-034 D9, increment I3a) through a terminal, the
way an operator would, inside a disposable test installation.

python3 identity-host-recovery.py <secrets.json> <username> -- <command...>

The command (for example ``docker exec -it <app> python -m identity.recover <username>``) runs
on a pseudo-terminal, because the recovery command refuses anything but a terminal so that the
password never comes from a pipe, a file, an argument or the environment. This adapter answers
its prompts: a new synthetic password (twice, echo off on the command's side), one current
code of the TOTP secret the command shows once, and Enter after the recovery codes are shown.
Nothing secret is passed as an argument or printed: the transcript on stdout has the password,
the secret, the URI, the code and the recovery codes replaced. The new credentials are written
to the client's private state (``secrets.json``, mode 0600, the suite's state directory) so
that the client can sign in with them, and are registered there as canaries for the canary scan.

Exit status: the recovery command's own (0 recovered); 90 when the adapter could not complete
the dialogue (prompt not seen within the deadline).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import pty
import re
import select
import struct
import sys
import time
from pathlib import Path

DEADLINE = 120.0
PROMPTS = (
    "New password: ",
    "Repeat the new password: ",
    "Current code from the new authenticator: ",
    "press Enter to replace the credentials: ",
)


def hotp(key: bytes, counter: int) -> str:
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


class Dialogue:
    def __init__(self, fd: int) -> None:
        self.fd = fd
        self.text = ""
        self.secrets: list[str] = []

    def read_until(self, marker: str) -> bool:
        end = time.monotonic() + DEADLINE
        while marker not in self.text:
            left = end - time.monotonic()
            if left <= 0:
                return False
            ready, _, _ = select.select([self.fd], [], [], min(left, 1.0))
            if not ready:
                continue
            try:
                chunk = os.read(self.fd, 4096)
            except OSError:
                return marker in self.text
            if not chunk:
                return marker in self.text
            self.text += chunk.decode(errors="replace").replace("\r\n", "\n")
        return True

    def send(self, value: str) -> None:
        os.write(self.fd, value.encode() + b"\r")

    def redacted(self) -> str:
        out = self.text
        for value in sorted(set(self.secrets), key=len, reverse=True):
            if value:
                out = out.replace(value, "<redacted>")
        return out


def main() -> int:
    if len(sys.argv) < 5 or sys.argv[3] != "--":
        print(__doc__, file=sys.stderr)
        return 2
    secrets_path, username, command = Path(sys.argv[1]), sys.argv[2], sys.argv[4:]
    password = "synthetic-recovered-" + base64.b32encode(os.urandom(10)).decode().lower()
    pid, fd = pty.fork()
    if pid == 0:  # the child: the command on the pseudo-terminal
        os.execvp(command[0], command)  # noqa: S606 - the suite's fixed command, no shell
    d = Dialogue(fd)
    d.secrets.append(password)
    status = 90
    secret = ""
    codes: list[str] = []
    step = 0
    try:
        if not d.read_until(f"Host recovery for account {username!r}"):
            return 90
        for prompt in PROMPTS[:2]:
            if not d.read_until(prompt):
                return 90
            d.send(password)
        if not d.read_until(PROMPTS[2]):
            return 90
        found = re.search(r"secret: ([A-Z2-7]+)", d.text)
        uri = re.search(r"uri:\s+(\S+)", d.text)
        if not found:
            return 90
        secret = found.group(1)
        d.secrets += [secret, uri.group(1) if uri else ""]
        step = int(time.time()) // 30
        code = hotp(base64.b32decode(secret + "=" * (-len(secret) % 8)), step)
        d.secrets.append(code)
        d.send(code)
        if not d.read_until(PROMPTS[3]):
            return 90
        codes = re.findall(r"^  (\S+)\s*$", d.text.split("New recovery codes", 1)[-1], re.MULTILINE)
        d.secrets += codes
        d.send("")
        d.read_until("outcome:")
        d.read_until("\x00")  # the rest of the output, up to the end of the terminal (or the deadline)
        _, raw = os.waitpid(pid, 0)
        status = os.waitstatus_to_exitcode(raw)
    finally:
        if status == 90:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
        print("host recovery transcript (secrets redacted):")
        print(d.redacted().rstrip())
        print(f"recovery command exit status: {status}; recovery codes shown: {len(codes)}")
    if status == 0 and secret:
        data = json.loads(secrets_path.read_text()) if secrets_path.exists() else {}
        admin = data.get("admin", {})
        admin.update(password=password, secret=secret, recovery_codes=codes, last_step=step)
        data["admin"] = admin
        canaries = data.setdefault("canaries", [])
        canaries += [{"value": password, "kind": "password"}, {"value": secret, "kind": "totp-secret"}]
        canaries += [{"value": c, "kind": "recovery-code"} for c in codes]
        st = secrets_path.stat() if secrets_path.exists() else None
        fd_out = os.open(secrets_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd_out, "w") as fh:
            json.dump(data, fh, sort_keys=True)
        if st is not None:
            os.chown(secrets_path, st.st_uid, st.st_gid)
        print("the new credentials are in the client's private state (not shown)")
    return status


if __name__ == "__main__":
    sys.exit(main())
