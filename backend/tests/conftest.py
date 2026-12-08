from __future__ import annotations

import pytest

from app.core import config as config_module


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    # Tests build Settings explicitly; never pick up a developer's AEGIS_* environment.
    import os

    for name in list(os.environ):
        if name.startswith("AEGIS_") and not name.startswith("AEGIS_TEST_"):
            monkeypatch.delenv(name, raising=False)
    config_module.get_settings.cache_clear()
