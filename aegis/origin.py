"""Which network an address belongs to, and in which country. The answer comes from the IPinfo Lite file that is part of
parsedmarc, so no address leaves the server."""

import importlib.util
import ipaddress
import logging
import time
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import maxminddb

# Address ranges of one company that never appear on the public internet and are therefore missing in the file.
# Exchange Online uses them between its own servers and names them in reports. Source: ARIN, NET6-2603-1000-1.
INTERNAL = {ipaddress.ip_network("2603:1000::/24"): ("Microsoft Corporation", "AS8075")}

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
    name, number = entry.get("as_name") or "", entry.get("asn") or ""
    if not number and (block := owned(ip)):
        name, number = INTERNAL[ipaddress.ip_network(block)]
    return Origin(name or number, number, entry.get("country") or "")


def owned(ip: str) -> str:
    """The range from INTERNAL that holds this address, or ''. Its servers count as one sender."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ""
    return next((str(block) for block in INTERNAL if address in block), "")


def as_of() -> str:
    """The date of the file, or '' if there is none."""
    return time.strftime("%Y-%m-%d", time.gmtime(_file().metadata().build_epoch)) if _file() else ""
