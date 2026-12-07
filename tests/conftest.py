import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import synthetic  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty, private data folder for this test."""
    monkeypatch.setenv("WRISTMODES_HOME", str(tmp_path))
    monkeypatch.delenv("WRISTMODES_DEVICE", raising=False)
    return tmp_path


@pytest.fixture
def watch(home):
    """A synthetic Descent Mk3i snapshot (verified model); returns its name."""
    return synthetic.make_snapshot(home)


@pytest.fixture
def unknown_watch(home):
    """A synthetic snapshot from a model with no device file."""
    return synthetic.make_snapshot(home, part="006-X0000-00", unit_id=1, desc="Mystery 9")
