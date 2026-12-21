# SPDX-License-Identifier: AGPL-3.0-only
"""One-shot enrolment command run in the app container (ADR-034 D1, I1).

``python -m identity.enrol issue [--ttl-hours N]`` reads the SHA-256 digest of a
host-generated token from stdin (one line, 64 lowercase hexadecimal characters) and issues
or reissues it. ``python -m identity.enrol state`` prints ``open`` or ``completed``.

The token itself never reaches this command: the host generates it and passes only the
digest on stdin, so it is not an argument, environment variable or log line. The command
prints neither the digest nor the token. Exit codes: 0 issued (or state printed), 3 refused
because enrolment is completed, 2 invalid input. ``aegisctl enrol`` (O1) wraps it with
``docker compose run --rm --no-deps -T app``; in I1 it runs with the development settings.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import timedelta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m identity.enrol")
    sub = parser.add_subparsers(dest="command", required=True)
    issue_parser = sub.add_parser("issue", help="issue or reissue the setup token by digest")
    issue_parser.add_argument("--ttl-hours", type=int, default=24)
    sub.add_parser("state", help="print the enrolment state")
    args = parser.parse_args(argv)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")
    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()
    from identity import enrolment

    if args.command == "state":
        print(enrolment.state())
        return 0
    line = sys.stdin.readline().strip()
    try:
        issued = enrolment.issue(line, timedelta(hours=args.ttl_hours))
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except enrolment.EnrolmentCompletedError:
        print("refused: enrolment is completed", file=sys.stderr)
        return 3
    print(
        json.dumps(
            {
                "outcome": "issued",
                "token_version": issued.token_version,
                "expires_at": issued.expires_at.isoformat(),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
