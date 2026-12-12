from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QWidget

from termy.ui import connection_dialog


@pytest.fixture(autouse=True)
def termy_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Tests must not touch the user's settings, history and projects."""
    home = tmp_path / "home"
    monkeypatch.setenv("TERMY_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def no_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests of the window must not depend on what is plugged in."""
    monkeypatch.setattr(connection_dialog, "list_channels", lambda: [])
    monkeypatch.setattr(connection_dialog, "list_nets", lambda: [])


class _ToLeftScreen(QObject):
    """Opens every test window on the leftmost screen, out of the way of the editor (user, 2026-12-03)."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and watched.isWindow():
            screens = QApplication.screens()
            target = min(screens, key=lambda s: s.geometry().x())
            current = watched.screen()
            if len(screens) > 1 and current is not target:
                offset = watched.pos() - current.availableGeometry().topLeft()
                area = target.availableGeometry()
                x = min(max(offset.x(), 0), max(area.width() - watched.width(), 0))
                y = min(max(offset.y(), 0), max(area.height() - watched.height(), 0))
                watched.move(area.x() + x, area.y() + y)
        return False


@pytest.fixture(scope="session", autouse=True)
def windows_on_the_left_screen(qapp: QApplication) -> Iterator[None]:
    keeper = _ToLeftScreen()
    qapp.installEventFilter(keeper)
    yield
    qapp.removeEventFilter(keeper)
