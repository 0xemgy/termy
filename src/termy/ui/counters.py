"""TX and RX in the status bar: frames for CAN, bytes for TCP (user, 2026-12-13)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget


class Counters(QWidget):
    """Both have the room of their widest text, so that a growing number moves nothing.

    After the connection has ended, the last values stay.
    """

    def __init__(self, text_of: Callable[[float], str], widest: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text_of = text_of
        self.tx, self.rx = QLabel(), QLabel()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for label, name in ((self.tx, "TX"), (self.rx, "RX")):
            label.setFixedWidth(label.fontMetrics().horizontalAdvance(f"{name} {widest}") + 2)
            layout.addWidget(label)
        self.show_counts(0, 0)

    def show_counts(self, tx: int, rx: int) -> None:
        self.tx.setText(f"TX {self._text_of(tx)}")
        self.rx.setText(f"RX {self._text_of(rx)}")


def short_count(count: float) -> str:
    """Exact as long as it is short: 99999, 123k, 1.2M."""
    if count < 100_000:
        return f"{count:.0f}"
    if count < 1_000_000:
        return f"{count // 1000:.0f}k"
    return f"{count / 1_000_000:.1f}M"


def size_text(count: float) -> str:
    """Bytes as text: 512 B, 1.5 kB, 3.2 MB."""
    if count < 1000:
        return f"{count:.0f} B"
    if count < 999_950:
        return f"{count / 1000:.1f} kB"
    return f"{count / 1_000_000:.1f} MB"
