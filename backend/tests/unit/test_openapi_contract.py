from __future__ import annotations

from pathlib import Path

from app.openapi_export import render

CONTRACT = Path(__file__).resolve().parents[2] / "openapi.json"


def test_committed_openapi_matches_code() -> None:
    assert CONTRACT.read_text(encoding="utf-8") == render(), (
        "openapi.json is out of date: run `uv run python -m app.openapi_export > openapi.json`"
    )
