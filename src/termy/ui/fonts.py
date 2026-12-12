from __future__ import annotations

from functools import cache

from PySide6.QtGui import QFont, QFontInfo


def monospaced(point_size: int) -> QFont:
    """Qt's own choice of a fixed font on Windows is Courier New.

    One family and no style hint: with several families or a hint, Qt loads all substitute fonts as soon as
    the font is measured, which took most of the start (docs/performance.md). Characters that the font doesn't
    have still come from another one.
    """
    if family := _installed():
        return QFont(family, point_size)
    font = QFont()
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(point_size)
    return font


def with_symbols(font: QFont) -> QFont:
    """For buttons with symbols such as ▶ or ✕: Segoe UI lacks them, so Qt would load all substitute fonts."""
    font = QFont(font)
    font.setFamily("Segoe UI Symbol")
    return font


@cache
def _installed() -> str:
    """QFontInfo looks only for this font; QFontDatabase would list all of them first."""
    return next((f for f in ("Cascadia Mono", "Consolas") if QFontInfo(QFont(f)).family() == f), "")
