# SPDX-License-Identifier: AGPL-3.0-only
"""Serves the built frontend shell from the application's own origin (ADR-004, ADR-014).

Registered by ``aegis.urls`` when ``AEGIS_FRONTEND_DIR`` is set; the default app image sets
it to ``/app/frontend`` (branch-local development candidate, COORD-20261219-PO-002). Without
it (tests, ``apidev``) the shell routes are absent.

The bundle is the static output of ``vite build`` (``frontend/dist``), copied read-only into
the image. There is no Node.js at runtime. At start-up every file is read into memory and
checked; the request path never reaches the filesystem.

Routing:
- Each bundle file is served at its own path (``/assets/<hashed name>``, ``/appearance-init.js``,
  the notices and the inventory), GET and HEAD only.
- Navigation paths (letters, digits, ``-`` and ``_`` segments, no dot) answer with
  ``index.html``; the shell router shows its own not-found page for unknown sections.
- The fallback never applies to ``/api`` and below, ``/assets`` and below, ``/livez``,
  ``/readyz``, paths whose first segment starts with ``__`` (test fixtures), or any path with
  a dot in it. Those reach the application's normal 404 handling: an unknown API path or an
  unregistered protected endpoint stays a ``not-found`` problem, and a missing asset is a 404,
  never the HTML page.

Every shell response carries a strict Content Security Policy. The HTML page is revalidated
on each load (``no-cache``); hashed assets are immutable.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed
from django.urls import URLPattern, path, re_path
from django.views.decorators.csrf import csrf_exempt

FRONTEND_DIR_SETTING = "AEGIS_FRONTEND_DIR"

# ADR-004 target policy plus the denials that make it strict. connect-src 'self' lets the
# shell call the same-origin API; nothing may be loaded from or sent to another origin.
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"

# First path segments that never receive the HTML fallback.
RESERVED_SEGMENTS = ("api", "assets", "livez", "readyz")
_SEGMENT = r"[A-Za-z0-9_-]+"
NAVIGATION_PATTERN = (
    r"^(?!(?:" + "|".join(RESERVED_SEGMENTS) + r")(?:/|$))(?!__)"
    r"(?:" + _SEGMENT + r"(?:/" + _SEGMENT + r")*/?)?$"
)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass(frozen=True)
class ShellFile:
    body: bytes
    content_type: str
    cache_control: str
    etag: str


@dataclass(frozen=True)
class ShellBundle:
    index: ShellFile
    files: dict[str, ShellFile]  # URL path without the leading slash -> file


def _shell_file(data: bytes, suffix: str, cache_control: str) -> ShellFile:
    digest = hashlib.sha256(data).hexdigest()[:32]
    return ShellFile(data, CONTENT_TYPES[suffix], cache_control, f'"{digest}"')


def load_bundle(root: Path) -> ShellBundle:
    """Reads and checks the whole bundle; any unexpected entry refuses start-up."""
    if not root.is_dir():
        raise ImproperlyConfigured(f"{FRONTEND_DIR_SETTING} is not a directory")
    files: dict[str, ShellFile] = {}
    index: ShellFile | None = None
    for entry in sorted(root.rglob("*")):
        rel = PurePosixPath(entry.relative_to(root).as_posix())
        if entry.is_symlink():
            raise ImproperlyConfigured(f"frontend bundle contains a link: {rel}")
        if entry.is_dir():
            if not _SAFE_NAME.match(entry.name):
                raise ImproperlyConfigured(f"frontend bundle has an unexpected directory: {rel}")
            continue
        if not entry.is_file() or not all(_SAFE_NAME.match(part) for part in rel.parts):
            raise ImproperlyConfigured(f"frontend bundle has an unexpected entry: {rel}")
        suffix = entry.suffix.lower()
        if suffix not in CONTENT_TYPES or suffix == ".map":
            raise ImproperlyConfigured(f"frontend bundle has an unexpected file type: {rel}")
        data = entry.read_bytes()
        if str(rel) == "index.html":
            index = _shell_file(data, suffix, REVALIDATE)
            continue
        hashed = rel.parts[0] == "assets"
        files[str(rel)] = _shell_file(data, suffix, IMMUTABLE if hashed else REVALIDATE)
    if index is None:
        raise ImproperlyConfigured("frontend bundle has no index.html")
    return ShellBundle(index, files)


def _respond(request: HttpRequest, item: ShellFile) -> HttpResponse:
    if request.method not in ("GET", "HEAD"):
        return HttpResponseNotAllowed(["GET", "HEAD"])
    headers = {
        "Content-Security-Policy": CONTENT_SECURITY_POLICY,
        "Cache-Control": item.cache_control,
        "ETag": item.etag,
        "Cross-Origin-Resource-Policy": "same-origin",
    }
    if request.headers.get("If-None-Match") == item.etag:
        return HttpResponse(status=304, headers=headers)
    body = b"" if request.method == "HEAD" else item.body
    response = HttpResponse(body, content_type=item.content_type, headers=headers)
    response["Content-Length"] = str(len(item.body))
    return response


def _view(item: ShellFile) -> Callable[..., HttpResponse]:
    @csrf_exempt  # GET and HEAD only; every other method is 405 before anything happens
    def serve(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        return _respond(request, item)

    return serve


def shell_urlpatterns(bundle: ShellBundle | None = None) -> list[URLPattern]:
    """Routes for the bundle files and the navigation fallback. Put them last."""
    if bundle is None:
        configured = getattr(settings, FRONTEND_DIR_SETTING, None)
        if not configured:
            raise ImproperlyConfigured(f"{FRONTEND_DIR_SETTING} is not set")
        bundle = load_bundle(Path(configured))
    patterns = [path(name, _view(item)) for name, item in sorted(bundle.files.items())]
    patterns.append(re_path(NAVIGATION_PATTERN, _view(bundle.index), name="shell"))
    return patterns
