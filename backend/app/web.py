"""Serve the built frontend (frontend/dist) from the API origin.

The UI and the API share one origin, so session cookies stay ``SameSite=Strict`` and no
CORS is needed. API and health routes are registered first and always win; unknown
``/api/`` and ``/health`` paths keep the JSON error envelope instead of falling back to
the UI. Fingerprinted files under ``assets/`` are cached for a year; everything else
(notably ``index.html``) must be revalidated so a deploy takes effect at once.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse

# Strict policy for the static UI: same-origin scripts, styles and API calls only.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
_IMMUTABLE = "public, max-age=31536000, immutable"
_REVALIDATE = "no-cache"
_RESERVED_PREFIXES = ("api/", "health/")
_RESERVED_EXACT = ("api", "health")


def _headers(cache_control: str) -> dict[str, str]:
    return {
        "Cache-Control": cache_control,
        "Content-Security-Policy": CONTENT_SECURITY_POLICY,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


def mount_frontend(app: FastAPI, dist: Path) -> None:
    """Register the UI routes. Call after all API routers."""
    root = dist.resolve(strict=True)
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"frontend build has no index.html: {root}")

    @app.get("/", include_in_schema=False)
    async def ui_index() -> FileResponse:
        return FileResponse(index, headers=_headers(_REVALIDATE))

    @app.get("/{path:path}", include_in_schema=False)
    async def ui_file(path: str) -> FileResponse:
        if path in _RESERVED_EXACT or path.startswith(_RESERVED_PREFIXES):
            raise HTTPException(status_code=404)
        candidate = (root / path).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            cache = _IMMUTABLE if candidate.is_relative_to(root / "assets") else _REVALIDATE
            return FileResponse(candidate, headers=_headers(cache))
        # Client-side routes (no file extension) get the shell; missing files stay 404.
        if "." in Path(path).name:
            raise HTTPException(status_code=404)
        return FileResponse(index, headers=_headers(_REVALIDATE))
