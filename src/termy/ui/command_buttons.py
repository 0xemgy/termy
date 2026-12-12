"""The commands of the project as buttons at the bottom of the window (ADR-029)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent, QResizeEvent
from PySide6.QtWidgets import QLayout, QLayoutItem, QPushButton, QWidget

from termy.core.commands import Catalog, Command
from termy.ui.command_panel import CLICK_HELP, SEND, click_kind, hover_color

_LONGEST = 30  # characters of a name on a button


class _Flow(QLayout):
    """From left to right, as many rows as it takes."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(4, 0, 4, 4)
        self.setSpacing(2)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # type: ignore[override]
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # type: ignore[override]
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def height_for(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size.grownBy(self.contentsMargins())

    def _arrange(self, rect: QRect, move: bool) -> int:
        """Returns the height that is needed."""
        area = rect.marginsRemoved(self.contentsMargins())
        x, y, row_height = area.x(), area.y(), 0
        for item in self._items:
            size = item.sizeHint()
            if x > area.x() and x + size.width() > area.x() + area.width():
                x, y, row_height = area.x(), y + row_height + self.spacing(), 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), size.boundedTo(QSize(area.width(), size.height()))))
            x += size.width() + self.spacing()
            row_height = max(row_height, size.height())
        return y + row_height - rect.y() + self.contentsMargins().bottom()


class CommandButton(QPushButton):
    """Reports clicks with their button. The second click of a double-click doesn't count."""

    used = Signal(str)  # SEND or INSERT

    def __init__(self, command: Command, key: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        name = command.name if len(command.name) <= _LONGEST else command.name[: _LONGEST - 1] + "…"
        self.setText((f"{name} ({key})" if key else name).replace("&", "&&"))
        self.setToolTip(f"{command.command}\n{CLICK_HELP}")
        self.setStyleSheet("padding: 2px 6px; min-width: 0px;")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the input keeps it

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.isEnabled() and self.underMouse():  # the style hardly shows it
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(hover_color(self.palette()))
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 4, 4)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setDown(bool(click_kind(event.button())))

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        pressed = self.isDown()
        self.setDown(False)
        kind = click_kind(event.button())
        if pressed and kind and self.rect().contains(event.position().toPoint()):
            self.used.emit(kind)


class CommandButtons(QWidget):
    """In the order of the catalog. Without commands it takes no room."""

    loaded = Signal(str)
    send_requested = Signal(str)
    changed = Signal()  # other buttons, so perhaps another height

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.buttons: list[CommandButton] = []
        self._flow = _Flow(self)
        self.hide()

    def set_commands(self, commands: Catalog) -> None:
        for button in self.buttons:
            self._flow.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.buttons = []
        keys = {c.command: key for key, c in commands.keys}
        for command in commands:
            button = CommandButton(command, keys.get(command.command, ""))
            button.used.connect(lambda kind, text=command.command: self._on_used(kind, text))
            self._flow.addWidget(button)
            self.buttons.append(button)
        self.setVisible(bool(self.buttons))
        self.fit(self.width())
        self.changed.emit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.fit(event.size().width())

    def fit(self, width: int) -> None:
        """Not by Qt's height for width: that makes the window high enough for the narrowest width."""
        self.setFixedHeight(self._flow.height_for(width))

    def _on_used(self, kind: str, command: str) -> None:
        (self.send_requested if kind == SEND else self.loaded).emit(command)
