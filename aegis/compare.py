"""Two versions of a record side by side, part by part, so that a page can mark what differs."""

import re
from difflib import SequenceMatcher


def _parts(record: str) -> list[str]:
    """DMARC, DKIM and TLS-RPT separate their parts with semicolons, SPF with spaces."""
    return re.findall(r"[^;]*;\s*|[^;]+$" if ";" in record else r"\S+\s*", record)


def _plain(part: str) -> str:
    return "".join(part.split()).rstrip(";").lower()


def marked(old: str, new: str) -> tuple[list, list]:
    """Both records as lists of (text, differs)."""
    sides = _parts(old or ""), _parts(new or "")
    match = SequenceMatcher(None, *([_plain(p) for p in side] for side in sides), autojunk=False)
    found = [], []
    for kind, *spans in match.get_opcodes():
        for side, out, (start, end) in zip(sides, found, (spans[:2], spans[2:])):
            out += [(p, kind != "equal") for p in side[start:end]]
    return found
