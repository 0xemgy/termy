"""What made the start slow must not come back (docs/performance.md)."""

from __future__ import annotations

import subprocess
import sys

from PySide6.QtGui import QFont
from pytestqt.qtbot import QtBot

from termy.ui.fonts import monospaced


def test_python_can_is_not_imported_for_the_window() -> None:
    code = "import sys, termy.__main__; sys.exit('can' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0


def test_the_font_has_no_substitutes_to_load(qtbot: QtBot) -> None:
    font = monospaced(11)
    assert len(font.families()) == 1
    assert font.styleHint() is QFont.StyleHint.AnyStyle
    assert font.pointSize() == 11
