# SPDX-License-Identifier: AGPL-3.0-only
"""Test-only WSGI entry for ``test_workers``: the gunicorn test client connects over loopback,
which is never a valid proxy peer (F-073), so this wrapper presents loopback connections as
coming from the planned Caddy address of the test edge subnet (``172.31.0.0/24`` → ``.2``),
the same stand-in the view tests use through ``REMOTE_ADDR``. Not part of any image."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from apidev.identity_wsgi import application as _application

PEER = "172.31.0.2"
EDGE_SUBNET = "172.31.0.0/24"


def application(environ: dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
    if environ.get("REMOTE_ADDR") == "127.0.0.1":
        environ["REMOTE_ADDR"] = PEER
    return _application(environ, start_response)
