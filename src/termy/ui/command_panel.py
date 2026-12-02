"""Command line below the terminal: history strip, input line and suggestions."""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum, auto

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import PLACEHOLDER, Catalog, resolve
from termy.core.completion import Suggestion, suggest
from termy.core.history import History
from termy.core.project import LINE_ENDINGS
from termy.ui.fonts import monospaced

_FEEDBACK_MS = 6000
_POPUP_ROWS = 8
_CTRL = Qt.KeyboardModifier.ControlModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier


class SuggestionPopup(QListWidget):
    """A list above the input. It never takes the focus."""

    chosen = Signal(int)

    def __init__(self, anchor: QWidget) -> None:
        super().__init__(anchor)
        self._anchor = anchor
        self.setWindowFlags(Qt.WindowType.ToolTip)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFont(anchor.font())
        self.itemClicked.connect(lambda item: self.chosen.emit(self.row(item)))

    def show_suggestions(self, suggestions: list[Suggestion]) -> None:
        self.clear()
        width = min(30, max((len(s.name) for s in suggestions), default=0))
        for s in suggestions:
            detail = "  ".join(d for d in (s.text if s.text != s.name else "", s.description) if d)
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

    def _enter(self, verbatim: bool) -> None:
        if self._mode is _Mode.SEARCHING:  # take it over; a second Enter sends it
            self._choose(max(0, self.popup.currentRow()))
            return
        self._leave_popup()
        self.submitted.emit(self.text(), verbatim)

    def _escape(self) -> None:
        if self._mode is not _Mode.TYPING:
            before = self._before
            self._leave_popup()
            self.replace_text(before, select_placeholder=False)

    def _vertical(self, step: int) -> None:
        if self._mode is _Mode.SEARCHING:
            self._move_in_popup(step)
            return
        if self._mode is _Mode.COMPLETING:
            self._leave_popup()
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
            self.replace_text(self._suggestions[self.popup.currentRow()].text)
        elif PLACEHOLDER.search(self.text()):
            self.select_placeholder(self.cursorPosition())
        else:
            self._complete(step)

    def _complete(self, step: int) -> None:
        typed = self.text()
        found = suggest(typed, self.catalog(), reversed(self.history.entries))
        if len(found) == 1:
            self.replace_text(found[0].text)
        elif found:
            self._before, self._suggestions, self._mode = typed, found, _Mode.COMPLETING
            self.popup.show_suggestions(found)
            self.popup.setCurrentRow(0 if step > 0 else len(found) - 1)
            self.replace_text(found[self.popup.currentRow()].text)

    def _search(self) -> None:
        if self._mode is _Mode.SEARCHING:
            self._move_in_popup(1)
            return
        self._leave_popup()
        self._before, self._mode = self.text(), _Mode.SEARCHING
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
            text = self._suggestions[row].text
            self._leave_popup()
            self.replace_text(text)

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


class HistoryStrip(QListWidget):
    """The last commands, oldest first. A click loads one into the input."""

    loaded = Signal(str)
    add_requested = Signal(str)

    def __init__(self, rows: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows = rows
        self.setFont(monospaced(10))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self._row_height = self.fontMetrics().height() + 4  # the style's own rows are much taller
        self.setFixedHeight(rows * self._row_height + 2)
        self.itemClicked.connect(self._on_clicked)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

    def set_rows(self, rows: int, entries: list[str]) -> None:
        self._rows = rows
        self.setFixedHeight(rows * self._row_height + 2)
        self.show_entries(entries)

    def show_entries(self, entries: list[str]) -> None:
        self.clear()
        for entry in entries[-self._rows :]:
            item = QListWidgetItem(f"> {entry}")
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setSizeHint(QSize(0, self._row_height))
            self.addItem(item)

    def _on_clicked(self, item: QListWidgetItem) -> None:
        self.loaded.emit(item.data(Qt.ItemDataRole.UserRole))

    def menu_for(self, entry: str) -> QMenu:
        menu = QMenu(self)
        menu.addAction("Load into Input").triggered.connect(lambda: self.loaded.emit(entry))
        menu.addAction("Add to Catalog").triggered.connect(lambda: self.add_requested.emit(entry))
        return menu

    def _show_menu(self, point: QPoint) -> None:
        if item := self.itemAt(point):
            menu = self.menu_for(item.data(Qt.ItemDataRole.UserRole))
            menu.exec(self.viewport().mapToGlobal(point))
            menu.deleteLater()


class CommandPanel(QWidget):
    submitted = Signal(str)  # the command to send, without line ending
    add_requested = Signal(str)  # a command for the catalog
    line_ending_changed = Signal(str)

    def __init__(self, history_rows: int = 4, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.strip = HistoryStrip(history_rows)
        self.input = CommandInput()
        self.line_ending = QComboBox()
        self.line_ending.addItems(list(LINE_ENDINGS))
        self.line_ending.setToolTip("Line ending that is sent after each command")
        self.line_ending.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.hide()
        self._feedback_timer = QTimer(self, singleShot=True, interval=_FEEDBACK_MS)
        self._feedback_timer.timeout.connect(self.feedback.hide)

        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.line_ending)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.strip)
        layout.addWidget(self.feedback)
        layout.addLayout(row)

        self.strip.loaded.connect(self.load)
        self.strip.add_requested.connect(self.add_requested)
        self.input.submitted.connect(self._submit)
        self.input.add_to_catalog.connect(self._add_current)
        self.line_ending.currentTextChanged.connect(self.line_ending_changed)

    def set_project(self, catalog: Callable[[], Catalog], history: History, line_ending: str) -> None:
        self.input.catalog = catalog
        self.input.history = history
        self.strip.show_entries(history.entries)
        self.line_ending.blockSignals(True)
        self.line_ending.setCurrentText(line_ending)
        self.line_ending.blockSignals(False)

    @property
    def ending(self) -> str:
        return LINE_ENDINGS[self.line_ending.currentText()]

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
        self.input.history.add(command)
        self.strip.show_entries(self.input.history.entries)
        self.input.clear()
        self.feedback.hide()

    def load(self, entry: str) -> None:
        """Put a command into the input. It is not sent."""
        self.input.history.leave()
        self.input.replace_text(entry)
        self.input.setFocus()

    def _add_current(self) -> None:
        """The typed line, or the last command that was sent."""
        entries = self.input.history.entries
        command = self.input.text().strip() or (entries[-1] if entries else "")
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
