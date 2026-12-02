from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def termy_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Tests must not touch the user's settings, history and projects."""
    home = tmp_path / "home"
    monkeypatch.setenv("TERMY_HOME", str(home))
    return home
