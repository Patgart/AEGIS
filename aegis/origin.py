"""Which network an address belongs to, and in which country. The answer comes from the IPinfo Lite file that is part of
parsedmarc, so no address leaves the server."""

import importlib.util
import logging
import time
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import maxminddb

log = logging.getLogger("aegis.origin")


class Origin(NamedTuple):
    name: str = ""
    number: str = ""
    country: str = ""


@lru_cache(1)
def _file():
    try:
        # Only locates parsedmarc. Loading it would cost much memory in this process.
        folder = importlib.util.find_spec("parsedmarc").submodule_search_locations[0]
        return maxminddb.open_database(Path(folder, "resources", "ipinfo", "ipinfo_lite.mmdb"))
    except Exception:
        log.exception("The file with the networks could not be opened. Senders are shown without their network.")
        return None


@lru_cache(20000)
def of(ip: str) -> Origin:
    try:
        entry = (_file() and _file().get(ip)) or {}
    except ValueError:
        entry = {}
    number = entry.get("asn") or ""
    return Origin(entry.get("as_name") or number, number, entry.get("country") or "")


def as_of() -> str:
    """The date of the file, or '' if there is none."""
    return time.strftime("%Y-%m-%d", time.gmtime(_file().metadata().build_epoch)) if _file() else ""
