"""Command line below the terminal: history strip, input line and suggestions."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime
from enum import Enum, auto

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import (
    QContextMenuEvent,
    QFocusEvent,
    QFontMetricsF,
    QHelpEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import PLACEHOLDER, Catalog, resolve
from termy.core.completion import Suggestion, suggest
from termy.core.history import Entry, History
from termy.ui.fonts import monospaced

_FEEDBACK_MS = 6000
_POPUP_ROWS = 8
_CTRL = Qt.KeyboardModifier.ControlModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier

SEND, INSERT = "send", "insert"
CLICK_HELP = "Left click: send · Right click: put into the input"


def click_kind(button: Qt.MouseButton) -> str:
    """What a click on a command does, in the sidebar and in the history alike (ADR-021)."""
    return {Qt.MouseButton.LeftButton: SEND, Qt.MouseButton.RightButton: INSERT}.get(button, "")


class SuggestionPopup(QListWidget):
    """A list above the input. It never takes the focus."""

    chosen = Signal(int)

    def __init__(self, anchor: QWidget) -> None:
        super().__init__(anchor)
        self._anchor = anchor
        # Without the second flag, a click takes the focus from the input, which closes the list too early.
        self.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFont(anchor.font())
        self.itemClicked.connect(lambda item: self.chosen.emit(self.row(item)))

    def show_suggestions(self, suggestions: list[Suggestion]) -> None:
        self.clear()
        width = min(30, max((len(s.name) for s in suggestions), default=0))
        for s in suggestions:
            command = s.text if s.text != s.name and not s.word else ""
            detail = "  ".join(d for d in (command, s.description) if d)
            self.addItem(f"{s.name:<{width}}  {detail}".rstrip())
        if not suggestions:
            self.hide()
            return
        height = self.sizeHintForRow(0) * min(len(suggestions), _POPUP_ROWS) + 2 * self.frameWidth()
        self.resize(min(700, max(260, self.sizeHintForColumn(0) + 30)), height)
        self.move(self._anchor.mapToGlobal(QPoint(0, -height)))
        self.show()


class _Mode(Enum):
    TYPING = auto()
    COMPLETING = auto()
    SEARCHING = auto()


class CommandInput(QLineEdit):
    submitted = Signal(str, bool)  # line, verbatim
    clear_terminal = Signal()
    add_to_catalog = Signal()
    help_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFont(monospaced(11))
        self.setPlaceholderText("Command")
        self.catalog: Callable[[], Catalog] = Catalog
        self.history = History()
        self.popup = SuggestionPopup(self)
        self.popup.chosen.connect(self._choose)
        self._mode = _Mode.TYPING
        self._suggestions: list[Suggestion] = []
        self._replacing = False
        self._before = ""  # text before completing or searching
        self._before_cursor = 0
        self.textEdited.connect(self._on_edited)
        # Ctrl+letter acts here only, as in a shell. Everything else is Qt's own editing.
        self._shortcuts: dict[Qt.Key, Callable[[], None]] = {
            Qt.Key.Key_E: lambda: self.end(False),
            Qt.Key.Key_U: lambda: self._delete(0, self.cursorPosition()),
            Qt.Key.Key_K: lambda: self._delete(self.cursorPosition(), len(self.text())),
            Qt.Key.Key_W: lambda: self._delete(self._word_start(), self.cursorPosition()),
            Qt.Key.Key_L: self.clear_terminal.emit,
            Qt.Key.Key_D: self.add_to_catalog.emit,
            Qt.Key.Key_R: self._search,
        }

    def replace_text(self, text: str, select_placeholder: bool = True) -> None:
        """Replace the whole line. Unlike `setText`, this can be undone."""
        self._replacing = True  # Qt reports this as an edit by the user
        self.selectAll()
        if text:
            self.insert(text)
        else:
            self.del_()
        self._replacing = False
        if select_placeholder:
            self.select_placeholder(0)

    def select_placeholder(self, start: int) -> bool:
        """Select the next placeholder from a position, or the first one."""
        found = PLACEHOLDER.search(self.text(), start) or PLACEHOLDER.search(self.text())
        if found:
            self.setSelection(found.start(), found.end() - found.start())
        return found is not None

    # ------------------------------------------------------------------ keys

    def event(self, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and event.modifiers() == _CTRL
            and event.key() in self._shortcuts
        ):
            event.accept()
            return True
        # Tab would otherwise move the focus.
        if (
            event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
        ):
            self._tab(-1 if event.key() == Qt.Key.Key_Backtab else 1)
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._enter(bool(event.modifiers() & _CTRL))
        elif key == Qt.Key.Key_Escape:
            self._escape()
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not event.modifiers() & (_CTRL | _SHIFT):
            self._vertical(-1 if key == Qt.Key.Key_Up else 1)
        elif event.modifiers() == _CTRL and key in self._shortcuts:
            self._shortcuts[Qt.Key(key)]()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        self._leave_popup()
        super().focusOutEvent(event)

    def enter(self) -> None:
        """As if Enter was pressed."""
        self._enter(verbatim=False)

    def _enter(self, verbatim: bool) -> None:
        """With suggestions open, Enter takes the selected one; a second Enter sends (ADR-022)."""
        if self._mode is _Mode.SEARCHING:
            self._choose(max(0, self.popup.currentRow()))
            return
        if self._mode is _Mode.COMPLETING:  # the input shows the selected suggestion already
            self._leave_popup()
            return
        self._leave_popup()
        self.submitted.emit(self.text(), verbatim)

    def _escape(self) -> None:
        if self._mode is not _Mode.TYPING:
            before, cursor = self._before, self._before_cursor
            self._leave_popup()
            self.replace_text(before, select_placeholder=False)
            self.setCursorPosition(cursor)

    def _vertical(self, step: int) -> None:
        if self._mode is _Mode.SEARCHING:
            self._move_in_popup(step)
            return
        if self._mode is _Mode.COMPLETING:  # as Tab
            self._tab(step)
            return
        text = self.history.previous(self.text()) if step < 0 else self.history.next()
        if text is not None:
            self.replace_text(text, select_placeholder=False)

    def _delete(self, start: int, end: int) -> None:
        if start < end:
            self.setSelection(start, end - start)
            self.del_()

    def _word_start(self) -> int:
        head = self.text()[: self.cursorPosition()].rstrip()
        return head.rfind(" ") + 1

    # ------------------------------------------------------------------ suggestions

    def _tab(self, step: int) -> None:
        if self._mode is _Mode.SEARCHING:
            self._choose(max(0, self.popup.currentRow()))
        elif self._mode is _Mode.COMPLETING:
            self._move_in_popup(step)
            self._show_suggestion(self._suggestions[self.popup.currentRow()])
        elif PLACEHOLDER.search(self.text()):
            self.select_placeholder(self.cursorPosition())
        else:
            self._complete(step)

    def _complete(self, step: int) -> None:
        typed = self.text()
        found = suggest(typed, self.catalog(), reversed(self.history.commands), self.cursorPosition())
        if len(found) == 1:
            self._show_suggestion(found[0])
        elif found:
            self._before, self._suggestions, self._mode = typed, found, _Mode.COMPLETING
            self._before_cursor = self.cursorPosition()
            self.popup.show_suggestions(found)
            self.popup.setCurrentRow(0 if step > 0 else len(found) - 1)
            self._show_suggestion(found[self.popup.currentRow()])

    def _show_suggestion(self, suggestion: Suggestion) -> None:
        """A whole command selects its first placeholder; a word puts the cursor behind it."""
        self.replace_text(suggestion.text, select_placeholder=not suggestion.word)
        if suggestion.word:
            self.setCursorPosition(suggestion.cursor)

    def _search(self) -> None:
        if self._mode is _Mode.SEARCHING:
            self._move_in_popup(1)
            return
        self._leave_popup()
        self._before, self._mode = self.text(), _Mode.SEARCHING
        self._before_cursor = self.cursorPosition()
        self.setPlaceholderText("Search the history")
        self._show_found()

    def _show_found(self) -> None:
        self._suggestions = [Suggestion(e, e) for e in self.history.search(self.text())]
        self.popup.show_suggestions(self._suggestions)
        self.popup.setCurrentRow(0)

    def _move_in_popup(self, step: int) -> None:
        if count := self.popup.count():
            self.popup.setCurrentRow((self.popup.currentRow() + step) % count)

    def _choose(self, row: int) -> None:
        """Put a suggestion into the input. It is never sent by that."""
        if 0 <= row < len(self._suggestions):
            suggestion = self._suggestions[row]
            self._leave_popup()
            self._show_suggestion(suggestion)

    def _on_edited(self) -> None:
        if self._replacing:
            return
        self.history.leave()
        if self._mode is _Mode.SEARCHING:
            self._show_found()
        elif self._mode is _Mode.COMPLETING:
            self._leave_popup()

    def _leave_popup(self) -> None:
        self._mode = _Mode.TYPING
        self._suggestions = []
        self.popup.hide()
        self.setPlaceholderText("Command")


class _Times(QWidget):
    """Left of the commands, so that selecting commands does not select times."""

    def __init__(self, strip: HistoryStrip) -> None:
        super().__init__(strip)
        self._strip = strip

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        color = self.palette().color(QPalette.ColorRole.PlaceholderText)
        painter.setPen(color)
        painter.setFont(self._strip.font())
        for area, text in self._strip.time_rows():
            if area.bottom() >= 0 and area.top() <= self.height():
                painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class HistoryStrip(QPlainTextEdit):
    """All stored commands, oldest first; `rows` of them are visible, the others are scrolled to.

    A left click sends a command, a right click puts it into the input, dragging selects text to copy.
    """

    send_requested = Signal(str)
    loaded = Signal(str)

    def __init__(self, rows: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows = rows
        self._entries: list[Entry] = []
        self._mode = "hover"
        self._times = _Times(self)
        self.setFont(monospaced(10))
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.verticalScrollBar().valueChanged.connect(self._times.update)
        self._set_height()

    def _set_height(self) -> None:
        row = math.ceil(QFontMetricsF(self.font()).lineSpacing())  # as the text layout rounds it
        margin = round(2 * self.document().documentMargin())
        self.setFixedHeight(self._rows * row + margin + 2)

    def set_rows(self, rows: int, entries: list[Entry]) -> None:
        self._rows = rows
        self._set_height()
        self.show_entries(entries)

    def set_times(self, mode: str) -> None:
        """Times are shown "off" (never), on "hover", or "always"."""
        self._mode = mode
        self._place_times()

    def show_entries(self, entries: list[Entry]) -> None:
        """Shows the newest at the bottom; scrolling up shows the older ones."""
        self._entries = list(entries)
        self.setPlainText("\n".join(e.command for e in self._entries))
        self._place_times()
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _place_times(self) -> None:
        texts = [_short_time(e) for e in self._entries] if self._mode == "always" else []
        width = max((self.fontMetrics().horizontalAdvance(t) for t in texts), default=0)
        width += self.fontMetrics().horizontalAdvance("  ") if width else 0
        self.setViewportMargins(width, 0, 0, 0)
        self._times.setGeometry(0, 0, width, self.height())
        self._times.setVisible(width > 0)
        self._times.update()

    def time_rows(self) -> list[tuple[QRect, str]]:
        rows = []
        block = self.document().firstBlock()
        for entry in self._entries:
            area = self.blockBoundingGeometry(block).translated(self.contentOffset())
            # The last block includes the margin of the document.
            height = round(self.blockBoundingRect(self.document().firstBlock()).height())
            top = round(area.top())
            rows.append((QRect(4, top, self._times.width(), height), _short_time(entry)))
            block = block.next()
        return rows

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._times.resize(self._times.width(), self.height())

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            QToolTip.showText(event.globalPos(), self.tip_at(event.pos()), self)
            return True
        return super().event(event)

    def tip_at(self, point: QPoint) -> str:
        """When the command at a point was sent; "" if that is unknown or not to be shown."""
        row = self._row_at(point)
        entry = self._entries[row] if 0 <= row < len(self._entries) else None
        if entry is None:
            return ""
        if self._mode == "off" or entry.time is None:
            return CLICK_HELP
        return f"Sent {entry.time.astimezone():%Y-%m-%d %H:%M:%S}\n{CLICK_HELP}"

    @property
    def shown(self) -> list[str]:
        text = self.toPlainText()
        return text.split("\n") if text else []

    def entry_at(self, point: QPoint) -> str:
        """The command at a point, or "" below the last one."""
        row = self._row_at(point)
        return self._entries[row].command if 0 <= row < len(self._entries) else ""

    def _row_at(self, point: QPoint) -> int:
        """The row at a point of the viewport, -1 if there is none."""
        block = self.cursorForPosition(point).block()
        area = self.blockBoundingGeometry(block).translated(self.contentOffset())
        return block.blockNumber() if area.top() <= point.y() <= area.bottom() else -1

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        kind = click_kind(event.button())
        # A drag selects text; the second click of a double-click selects a word, so it doesn't send again.
        if not kind or (kind == SEND and self.textCursor().hasSelection()):
            return
        if entry := self.entry_at(event.position().toPoint()):
            (self.send_requested if kind == SEND else self.loaded).emit(entry)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        event.accept()  # the right click puts the command into the input; there is no menu


def _short_time(entry: Entry) -> str:
    """The time of today, otherwise the date."""
    if entry.time is None:
        return ""
    time = entry.time.astimezone()
    return f"{time:%H:%M:%S}" if time.date() == datetime.now().date() else f"{time:%Y-%m-%d}"


class CommandPanel(QWidget):
    submitted = Signal(str)  # the command to send, without line ending
    send_requested = Signal(str)  # a command of the history, to be sent at once
    add_requested = Signal(str)  # a command for the catalog

    def __init__(self, history_rows: int = 4, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.strip = HistoryStrip(history_rows)
        self.input = CommandInput()
        self.send_button = QPushButton("Send")
        self.send_button.setToolTip("The same as Enter")
        self.send_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the input keeps it
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.hide()
        self._feedback_timer = QTimer(self, singleShot=True, interval=_FEEDBACK_MS)
        self._feedback_timer.timeout.connect(self.feedback.hide)

        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.send_button)
        layout = QVBoxLayout(self)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.strip)
        layout.addWidget(self.feedback)
        layout.addLayout(row)

        self.strip.loaded.connect(self.load)
        self.strip.send_requested.connect(self.send_requested)
        self.input.submitted.connect(self._submit)
        self.input.add_to_catalog.connect(self._add_current)
        self.send_button.clicked.connect(self.input.enter)

    def set_project(self, catalog: Callable[[], Catalog], history: History) -> None:
        self.input.catalog = catalog
        self.input.history = history
        self.strip.show_entries(history.entries)

    def _submit(self, line: str, verbatim: bool) -> None:
        try:
            command = line if verbatim else resolve(line, self.input.catalog())
        except ValueError as e:
            self.show_error(str(e))
            self.input.select_placeholder(0)
            return
        self.submitted.emit(command)

    def accepted(self, command: str) -> None:
        """The command was sent."""
        self.remember(command)
        self.input.clear()
        self.feedback.hide()

    def remember(self, command: str) -> None:
        self.input.history.add(command)
        self.strip.show_entries(self.input.history.entries)

    def load(self, entry: str) -> None:
        """Put a command into the input. It is not sent."""
        self.input.history.leave()
        self.input.replace_text(entry)
        self.input.setFocus()

    def _add_current(self) -> None:
        """The typed line, or the last command that was sent."""
        sent = self.input.history.commands
        command = self.input.text().strip() or (sent[-1] if sent else "")
        if command:
            self.add_requested.emit(command)

    def show_error(self, text: str) -> None:
        """The command stays in the input."""
        self._show(f"⚠ {text}")

    def show_info(self, text: str) -> None:
        self._show(text)

    def _show(self, text: str) -> None:
        self.feedback.setText(text)
        self.feedback.show()
        self._feedback_timer.start()
