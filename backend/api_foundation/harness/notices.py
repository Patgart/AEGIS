# SPDX-License-Identifier: AGPL-3.0-only
"""Write or check THIRD-PARTY-NOTICES.txt for the runtime closure.

python -m harness.notices --write   # regenerate
python -m harness.notices --check   # fail if the committed file differs
"""

from __future__ import annotations

import sys
from pathlib import Path

from harness.closure import RUNTIME, notices

FILE = Path(__file__).resolve().parents[1] / "THIRD-PARTY-NOTICES.txt"


def main(argv: list[str]) -> int:
    text = notices(RUNTIME)
    if argv == ["--write"]:
        FILE.write_text(text, encoding="utf-8")
        return 0
    if argv == ["--check"]:
        if FILE.read_text(encoding="utf-8") != text:
            print(f"{FILE.name} differs from the installed runtime licences", file=sys.stderr)
            return 1
        print(f"{FILE.name} matches the installed runtime licences")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
