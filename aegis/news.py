"""Tells administrators about newer versions and old images."""

import json
import os
import re
from pathlib import Path

from . import __version__
from .store import now
from .web_fetch import FetchError, fetch

SOURCE = "https://raw.githubusercontent.com/Patgart/AEGIS/main/aegis/__init__.py"
EVERY = 86400
OLD = 45 * 86400  # the image is built again every week


def _number(version):
    return tuple(int(n) for n in version.split("."))


def look(store, dns):
    """Ask GitHub once a day for the newest version number. Nothing about this installation is sent."""
    if store.setting("version_check") == "off":
        return
    known = json.loads(store.setting("version_seen", "{}"))
    if known.get("at", 0) + EVERY > now():
        return
    known["at"] = now()
    try:
        status, body = fetch(dns, SOURCE, 10_000, "text/plain")
        found = re.search(rb'^__version__ = "(\d{1,5}(?:\.\d{1,5}){1,3})"$', body, re.M)
        if status != 200 or not found:
            raise FetchError(f"HTTP {status} without a version number")
        known |= {"version": found[1].decode(), "answered": now(), "error": ""}
    except FetchError as e:
        known["error"] = str(e)
    store.set_setting("version_seen", json.dumps(known))


def newer(store) -> str:
    """The number of a newer version, or nothing."""
    if store.setting("version_check") == "off":
        return ""
    version = json.loads(store.setting("version_seen", "{}")).get("version")
    return version if version and _number(version) > _number(__version__) else ""


def built() -> int:
    """When the image was built, 0 outside a container."""
    try:
        return int(Path(os.environ.get("AEGIS_BUILT", "/app/built")).read_text())
    except (OSError, ValueError):
        return 0
