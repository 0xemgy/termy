"""Input line below the terminal."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from termy.ui.fonts import monospaced

LINE_ENDINGS = {"None": "", "CR": "\r", "LF": "\n", "CRLF": "\r\n"}
_FEEDBACK_MS = 6000


class CommandInput(QLineEdit):
    clear_terminal = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_L and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.clear_terminal.emit()
        else:
            super().keyPressEvent(event)


class CommandPanel(QWidget):
    submitted = Signal(str)  # the command with its line ending

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.input = CommandInput()
        self.input.setFont(monospaced(11))
        self.input.setPlaceholderText("Command")
        self.input.returnPressed.connect(self._submit)
        self.line_ending = QComboBox()
        self.line_ending.addItems(list(LINE_ENDINGS))
        self.line_ending.setCurrentText("CRLF")
        self.line_ending.setToolTip("Line ending that is sent after each command")
        self.line_ending.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.feedback = QLabel()
        self.feedback.hide()
        self._feedback_timer = QTimer(self, singleShot=True, interval=_FEEDBACK_MS)
        self._feedback_timer.timeout.connect(self.feedback.hide)

        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.line_ending)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.feedback)
        layout.addLayout(row)

    def _submit(self) -> None:
        self.submitted.emit(self.input.text() + LINE_ENDINGS[self.line_ending.currentText()])

    def accepted(self) -> None:
        """The command was sent."""
        self.input.clear()
        self.feedback.hide()

    def show_error(self, text: str) -> None:
        """The command stays in the input."""
        self.feedback.setText(f"⚠ {text}")
        self.feedback.show()
        self._feedback_timer.start()
