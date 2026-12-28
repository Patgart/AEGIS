import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from aegis.store import Store  # noqa: E402


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data", tmp_path / "secrets")
