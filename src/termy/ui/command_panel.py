"""Command line below the terminal: history strip, input line and suggestions."""

from __future__ import annotations

import math
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum, auto

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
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
    QTextCharFormat,
    QTextCursor,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import PLACEHOLDER, Catalog, resolve
from termy.core.completion import Suggestion, suggest
from termy.core.history import Entry, History
from termy.ui.fonts import monospaced

_NOTE = "▲ "  # ⚠ is in no fixed font: it would make the row higher, and Qt would search all fonts for it
_SCRIPT = "► "  # before the time of a command that a script sent
_NOTE_COLOR = QColor("#dc3c3d")
_POPUP_ROWS = 8
_TOGETHER_MS = 100  # commands of a script within this time are shown together
_CTRL = Qt.KeyboardModifier.ControlModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier

SEND, INSERT = "send", "insert"
CLICK_HELP = "Left click: send · Right click: put into the input"


def hover_color(palette: QPalette) -> QColor:
    """Behind a command that a click would use, on its button and in the history alike."""
    color = QColor(palette.color(QPalette.ColorRole.Highlight))
    color.setAlpha(60)
    return color


def click_kind(button: Qt.MouseButton) -> str:
    """What a click on a command does, on its button and in the history alike (ADR-021)."""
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
            detail = s.text if s.text != s.name and not s.word else ""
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
        self.more_actions: list[QAction] = []  # of the window, for the context menu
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

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.context_menu().popup(event.globalPos())

    def context_menu(self) -> QMenu:
        """Qt's own, and what the window adds."""
        menu = self.createStandardContextMenu()
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if self.more_actions:
            menu.addSeparator()
            menu.addActions(self.more_actions)
        return menu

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
    """Right of the commands, so that selecting commands does not select times."""

    def __init__(self, strip: HistoryStrip) -> None:
        super().__init__(strip)
        self._strip = strip
        self.setAutoFillBackground(True)
        self.setBackgroundRole(QPalette.ColorRole.Base)  # as the commands

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            QToolTip.showText(event.globalPos(), self._strip.mark_tip_at(event.pos()), self)
            return True
        return super().event(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        self._strip.wheelEvent(event)  # as over the commands; Qt doesn't pass it on

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        event.accept()
        self._strip.menu().popup(event.globalPos())

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        color = self.palette().color(QPalette.ColorRole.PlaceholderText)
        painter.setPen(color)
        painter.setFont(self._strip.font())
        for area, text in self._strip.time_rows():
            if area.bottom() >= 0 and area.top() <= self.height():
                painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, text)


@dataclass(frozen=True)
class _Note:
    """What went wrong, below the command that was the last one then. Not part of the history."""

    after: Entry | None  # None: there was no command yet
    text: str


@dataclass(frozen=True)
class _Line:
    """A row of the strip."""

    source: Entry | _Note
    text: str


class HistoryStrip(QPlainTextEdit):
    """All stored commands, oldest first; `rows` of them are visible, the others are scrolled to.
    Errors are rows between them until termy is closed or another project is opened (ADR-031).

    A left click sends a command, a right click puts it into the input, dragging selects text to copy. The
    command under the mouse is highlighted. Beside the commands, a right click opens a menu.
    """

    send_requested = Signal(str)
    loaded = Signal(str)
    height_changed = Signal()
    clear_requested = Signal(bool)  # only the commands of scripts

    def __init__(self, rows: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows = rows
        self._entries: list[Entry] = []
        self._notes: list[_Note] = []
        self._lines: list[_Line] = []
        self._columns = 0  # for which the notes were wrapped
        self._mouse: QPoint | None = None  # in the viewport
        self._times = _Times(self)
        self.setFont(monospaced(10))
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.verticalScrollBar().valueChanged.connect(self._times.update)
        self.verticalScrollBar().valueChanged.connect(self._highlight)  # another command is under the mouse
        self.viewport().setMouseTracking(True)
        # Always the room of the longest one, so that nothing moves.
        self._times_width = self.fontMetrics().horizontalAdvance(f"{_SCRIPT}00-00 00:00:00")
        self.setViewportMargins(0, 0, self._times_width + 8, 0)
        self._set_height()

    def _set_height(self) -> None:
        row = math.ceil(QFontMetricsF(self.font()).lineSpacing())  # as the text layout rounds it
        margin = round(2 * self.document().documentMargin())
        self.setFixedHeight(self._rows * row + margin + 2)
        self.height_changed.emit()

    def set_rows(self, rows: int, entries: list[Entry]) -> None:
        self._rows = rows
        self._set_height()
        self.show_entries(entries)

    def show_entries(self, entries: list[Entry]) -> None:
        """Shows the newest at the bottom; scrolling up shows the older ones."""
        self._entries = list(entries)
        self._fill()
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    @property
    def notes(self) -> list[str]:
        """The errors shown, oldest first."""
        return [n.text for n in self._notes]

    def add_note(self, text: str) -> None:
        """An error below the newest command, once if it is repeated at once."""
        note = _Note(self._entries[-1] if self._entries else None, text)
        if not self._notes or self._notes[-1] != note:
            self._notes.append(note)
        self._refill()

    def clear_notes(self) -> None:
        self._notes = []

    def _fill(self) -> None:
        """The commands, each followed by its notes."""
        known = {id(e) for e in self._entries}  # the oldest commands are dropped at some time
        self._notes = [n for n in self._notes if n.after is None or id(n.after) in known]
        below: dict[int, list[_Note]] = {}
        for note in self._notes:
            below.setdefault(id(note.after), []).append(note)
        self._lines = [line for note in below.get(id(None), []) for line in self._wrapped(note)]
        for entry in self._entries:
            self._lines.append(_Line(entry, entry.command))
            for note in below.get(id(entry), []):
                self._lines += self._wrapped(note)
        self.setPlainText("\n".join(line.text for line in self._lines))
        red = QTextCharFormat()
        red.setForeground(_NOTE_COLOR)
        for row, line in enumerate(self._lines):
            if isinstance(line.source, _Note):
                cursor = QTextCursor(self.document().findBlockByNumber(row))
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                cursor.setCharFormat(red)
        self._times.update()
        self._highlight()

    def _wrapped(self, note: _Note) -> list[_Line]:
        self._columns = self._fitting_columns()
        rows = textwrap.wrap(note.text, self._columns, initial_indent=_NOTE, subsequent_indent="  ")
        return [_Line(note, row) for row in rows]

    def _fitting_columns(self) -> int:
        """Characters in a row, beside the times."""
        room = self.width() - self.viewportMargins().right() - 2 * self.document().documentMargin()
        room -= self.verticalScrollBar().sizeHint().width()
        return max(20, int(room / QFontMetricsF(self.font()).horizontalAdvance("M")))

    def _refill(self) -> None:
        """Who reads older commands is not interrupted."""
        bar = self.verticalScrollBar()
        position, newest = bar.value(), bar.value() == bar.maximum()
        self._fill()
        bar.setValue(bar.maximum() if newest else position)

    def time_rows(self) -> list[tuple[QRect, str]]:
        """Area and text of the time of every row; a command of a script is marked."""
        rows = []
        today = date.today()
        block = self.document().firstBlock()
        # The last block includes the margin of the document.
        height = round(self.blockBoundingRect(block).height())
        for line in self._lines:
            top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
            text = ""
            if isinstance(line.source, Entry):
                text = (_SCRIPT if line.source.script else "") + _short_time(line.source.time, today)
            rows.append((QRect(4, top, self._times_width, height), text))
            block = block.next()
        return rows

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        # Between the commands and the scroll bar.
        self._times.setGeometry(
            self.viewport().geometry().right() + 1, 0, self._times_width + 8, self.height()
        )
        if self._notes and self._columns != self._fitting_columns():
            self._refill()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            QToolTip.showText(event.globalPos(), self.tip_at(event.pos()), self)
            return True
        return super().event(event)

    def tip_at(self, point: QPoint) -> str:
        """What a click on the command at a point does, and when it was sent; "" beside the commands."""
        entry = self._command_at(point)
        if entry is None:
            return ""
        sent = f"Sent {entry.time.astimezone():%Y-%m-%d %H:%M:%S}" if entry.time else ""
        if entry.script:
            sent += f" by the script {entry.script}"
        return f"{sent}\n{CLICK_HELP}".lstrip()

    def mark_tip_at(self, point: QPoint) -> str:
        """What the mark before a time means; for a point in the column of the times."""
        for line, (area, _) in zip(self._lines, self.time_rows(), strict=True):
            if area.top() <= point.y() <= area.bottom():
                script = line.source.script if isinstance(line.source, Entry) else ""
                return f"{_SCRIPT}Sent by the script {script}" if script else ""
        return ""

    @property
    def shown(self) -> list[str]:
        text = self.toPlainText()
        return text.split("\n") if text else []

    def entry_at(self, point: QPoint) -> str:
        """The command at a point, or "" beside the commands."""
        entry = self._command_at(point)
        return entry.command if entry else ""

    def _command_at(self, point: QPoint) -> Entry | None:
        """Only on its text: what is highlighted is what a click uses."""
        row = self._row_at(point)
        source = self._lines[row].source if 0 <= row < len(self._lines) else None
        if not isinstance(source, Entry):
            return None
        end = self.document().documentMargin() + self.fontMetrics().horizontalAdvance(source.command + " ")
        return source if point.x() <= end else None

    def _highlight(self) -> None:
        """The command that a click would send now."""
        marks: list[QTextEdit.ExtraSelection] = []
        entry = self._command_at(self._mouse) if self._mouse is not None else None
        if entry is not None and self._mouse is not None:
            mark = QTextEdit.ExtraSelection()
            cursor = QTextCursor(self.document().findBlockByNumber(self._row_at(self._mouse)))
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            mark.cursor = cursor  # type: ignore[attr-defined]
            mark.format.setBackground(hover_color(self.palette()))  # type: ignore[attr-defined]
            marks.append(mark)
        self.setExtraSelections(marks)
        shape = Qt.CursorShape.PointingHandCursor if marks else Qt.CursorShape.ArrowCursor
        self.viewport().setCursor(shape)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        self._mouse = event.position().toPoint()
        self._highlight()

    def leaveEvent(self, event: QEvent) -> None:
        super().leaveEvent(event)
        self._mouse = None
        self._highlight()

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
        """On a command, the right click puts it into the input. Beside the commands there is a menu."""
        event.accept()
        if not self.entry_at(event.pos()):
            self.menu().popup(event.globalPos())

    def menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        clear = menu.addAction("Clear Command &History…")
        clear.setEnabled(bool(self._lines))
        clear.triggered.connect(lambda: self.clear_requested.emit(False))
        scripts = menu.addAction("Clear &Script Commands Only…")
        scripts.setEnabled(any(e.script for e in self._entries))
        scripts.triggered.connect(lambda: self.clear_requested.emit(True))
        return menu


def _short_time(at: datetime | None, today: date) -> str:
    """The time; with month and day if it was not today; only the date if it was in another year (D39).

    The tooltip always has all of it.
    """
    if at is None:
        return ""
    time = at.astimezone()
    if time.year != today.year:
        return f"{time:%Y-%m-%d}"  # not wider than month, day and time
    return f"{time:%H:%M:%S}" if time.date() == today else f"{time:%m-%d %H:%M:%S}"


class CommandPanel(QWidget):
    submitted = Signal(str)  # the command to send, without line ending
    send_requested = Signal(str)  # a command of the history, to be sent at once
    add_requested = Signal(str)  # a command for the catalog

    def __init__(self, history_rows: int = 4, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.strip = HistoryStrip(history_rows)
        self._later = QTimer(self, singleShot=True, interval=_TOGETHER_MS)
        self._later.timeout.connect(self._show_later)
        self.input = CommandInput()
        self.send_button = QPushButton("Send")
        self.send_button.setToolTip("The same as Enter")
        self.send_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the input keeps it

        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.send_button)
        layout = QVBoxLayout(self)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.strip)
        layout.addLayout(row)

        self.strip.loaded.connect(self.load)
        self.strip.send_requested.connect(self.send_requested)
        self.input.submitted.connect(self._submit)
        self.input.add_to_catalog.connect(self._add_current)
        self.send_button.clicked.connect(self.input.enter)

    def set_project(self, catalog: Callable[[], Catalog], history: History) -> None:
        self.flush()
        self.input.catalog = catalog
        self.input.history = history
        self.strip.clear_notes()  # they are about another project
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

    def remember(self, command: str, script: str = "") -> None:
        """A script can send many commands in a short time: they are shown and stored together."""
        self.input.history.add(command, script, save=not script)
        if not script:
            self._later.stop()
            self.strip.show_entries(self.input.history.entries)
        elif not self._later.isActive():
            self._later.start()

    def flush(self) -> None:
        """Show and store what a script has sent so far."""
        if self._later.isActive():
            self._later.stop()
            self._show_later()

    def _show_later(self) -> None:
        self.input.history.save()
        self.strip.show_entries(self.input.history.entries)

    def clear_history(self, scripts_only: bool = False) -> None:
        self._later.stop()
        self.input.history.clear(scripts_only)
        if not scripts_only:
            self.strip.clear_notes()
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
        """Below the last command. What was typed stays in the input."""
        self.flush()  # it belongs below the command that was sent last
        self.strip.add_note(text)
