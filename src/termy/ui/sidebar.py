"""The sidebar with the commands: a dock that can also be minimized to a narrow rail."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QToolButton,
    QWidget,
)

_MAX = 16_777_215  # QWIDGETSIZE_MAX


class _Rail(QWidget):
    """What is left of a minimized sidebar: its title, written upwards. A click restores it."""

    clicked = Signal()

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self.setToolTip(f"Show the {title.lower()}")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(self.fontMetrics().height() + 10)

    def sizeHint(self) -> QSize:
        return QSize(self.width(), self.fontMetrics().horizontalAdvance(self._title) + 40)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.translate(0, self.height())
        painter.rotate(-90)  # bottom to top: x runs up, y runs right
        painter.drawText(
            8,
            0,
            self.height() - 16,
            self.width(),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{self._title}  »",
        )

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() is Qt.MouseButton.LeftButton:
            self.clicked.emit()


class Sidebar(QDockWidget):
    """Docks left or right, floats, resizes; minimize leaves a rail, close (or Ctrl+B) hides it completely."""

    minimized_changed = Signal(bool)

    def __init__(self, title: str, name: str, content: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        self.setObjectName(name)  # restoreState finds it by this name
        self.content = content
        self.minimized = False
        self.width_before = 280  # docked width to restore

        self.rail = _Rail(title)
        self.rail.clicked.connect(lambda: self.set_minimized(False))
        self.rail.hide()
        body = QWidget()
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(content)
        layout.addWidget(self.rail)
        self.setWidget(body)

        self.title_bar = QWidget()
        bar = QHBoxLayout(self.title_bar)
        bar.setContentsMargins(6, 2, 2, 2)
        bar.setSpacing(0)
        bar.addWidget(QLabel(title), 1)
        self.minimize_button = self._button(
            "–", "Minimize to a narrow strip", lambda: self.set_minimized(True)
        )
        self.float_button = self._button(
            "❐", "Detach or dock again", lambda: self.setFloating(not self.isFloating())
        )
        self.close_button = self._button("✕", "Hide (Ctrl+B shows it again)", self.close)
        for button in (self.minimize_button, self.float_button, self.close_button):
            bar.addWidget(button)
        self.setTitleBarWidget(self.title_bar)
        self.topLevelChanged.connect(lambda floating: self.minimize_button.setEnabled(not floating))

    def _button(self, text: str, tip: str, slot: object) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.setToolTip(tip)
        button.setAutoRaise(True)
        button.clicked.connect(slot)  # type: ignore[arg-type]
        return button

    def set_minimized(self, minimized: bool) -> None:
        """Only a docked sidebar is minimized; a floating one is docked first."""
        if minimized == self.minimized:
            return
        if minimized:
            if self.isFloating():
                self.setFloating(False)
            if self.isVisible():
                self.width_before = self.width()
        self.minimized = minimized
        self.content.setVisible(not minimized)
        self.rail.setVisible(minimized)
        # The rail is all that is left; the parts of the title bar would keep the dock wide.
        for part in self.title_bar.findChildren(QWidget):
            part.setVisible(not minimized)
        if minimized:
            self.title_bar.setFixedHeight(0)
        else:
            self.title_bar.setMinimumHeight(0)
            self.title_bar.setMaximumHeight(_MAX)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | (
                QDockWidget.DockWidgetFeature.NoDockWidgetFeatures
                if minimized
                else QDockWidget.DockWidgetFeature.DockWidgetMovable
                | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            )
        )
        window = self.parentWidget()
        if isinstance(window, QMainWindow):
            width = self.rail.width() if minimized else self.width_before
            window.resizeDocks([self], [width], Qt.Orientation.Horizontal)
        self.minimized_changed.emit(minimized)
