from __future__ import annotations

from PySide6.QtGui import QFont


def monospaced(point_size: int) -> QFont:
    """Qt's own choice of a fixed font on Windows is Courier New."""
    font = QFont()
    font.setFamilies(["Cascadia Mono", "Consolas"])
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(point_size)
    return font
