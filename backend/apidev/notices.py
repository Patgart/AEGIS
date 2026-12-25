# SPDX-License-Identifier: AGPL-3.0-only
"""Write or check THIRD-PARTY-NOTICES.txt for the runtime closure.

python -m apidev.notices --write   # regenerate
python -m apidev.notices --check   # fail if the committed file differs

AEGIS_NOTICES_FILE names another file to check, e.g. /app/THIRD-PARTY-NOTICES.txt inside the
built app image (F-031), so the shipped copy is checked without mounting the checkout's file.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from apidev.closure import RUNTIME, notices

FILE = Path(
    os.environ.get("AEGIS_NOTICES_FILE")
    or Path(__file__).resolve().parents[1] / "THIRD-PARTY-NOTICES.txt"
)


def main(argv: list[str]) -> int:
    text = notices(RUNTIME)
    if argv == ["--write"]:
        FILE.write_text(text, encoding="utf-8")
        return 0
    if argv == ["--check"]:
        digest = hashlib.sha256(FILE.read_bytes()).hexdigest()
        if FILE.read_text(encoding="utf-8") != text:
            print(f"{FILE} differs from the installed runtime licences", file=sys.stderr)
            return 1
        print(f"{FILE} (sha256 {digest}) matches the installed runtime licences")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
