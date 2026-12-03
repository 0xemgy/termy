"""Input for a CAN identifier with the ones used before."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFocusEvent, QFont, QKeyEvent
from PySide6.QtWidgets import QComboBox, QLineEdit, QWidget


class IdentifierBox(QComboBox):
    """Entries look like "0x600" or "0x18DA10F1 ext", newest first.

    Up and Down go through all of them and back to what was typed, Tab through those that match it, as in the
    command line. The one loaded with the project is bold.
    """

    chosen = Signal(str)  # an entry, or what was typed before, to be shown
    left = Signal()  # the focus is elsewhere

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._used: list[str] = []
        self._stored = ""
        self._extended = False  # what is shown
        self._typed = ""  # shown before browsing, as an entry
        self._browsed: list[str] = []  # empty: not browsing
        self._index = -1  # in `_browsed`; -1: what was typed
        self._by_tab = False
        self._edited = False  # since the last entry was shown
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setCompleter(None)  # type: ignore[arg-type]
        self.setMinimumContentsLength(11)
        self.edit.textEdited.connect(self._on_edited)

    @property
    def edit(self) -> QLineEdit:
        edit = self.lineEdit()
        assert edit is not None
        return edit

    def set_used(self, entries: list[str]) -> None:
        self._used = list(entries)
        self._rebuild()

    def set_stored(self, entry: str) -> None:
        if entry != self._stored:
            self._stored = entry
            self._rebuild()

    def mark_shown(self, entry: str, extended: bool) -> None:
        """Bold if the shown entry is the one of the project. The entry is empty if the input is not valid."""
        self._extended = extended
        font = self.edit.font()
        font.setBold(bool(entry) and entry == self._stored)
        self.edit.setFont(font)

    def _rebuild(self) -> None:
        text = self.currentText()
        self.clear()
        missing = [self._stored] if self._stored and self._stored not in self._used else []
        self.addItems(missing + self._used)
        for i in range(self.count()):
            if self.itemText(i) == self._stored:
                bold = QFont(self.font())
                bold.setBold(True)
                self.setItemData(i, bold, Qt.ItemDataRole.FontRole)
                self.setItemData(i, "As loaded with the project", Qt.ItemDataRole.ToolTipRole)
        self.setCurrentIndex(-1)
        self.setEditText(text)
        self._end()

    # ------------------------------------------------------------------ keys

    def event(self, event: QEvent) -> bool:
        # Tab would otherwise always move the focus.
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            step = {Qt.Key.Key_Tab: 1, Qt.Key.Key_Backtab: -1}.get(Qt.Key(event.key()))
            if step and self._complete(step):
                return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key, plain = (
            event.key(),
            event.modifiers()
            in (
                Qt.KeyboardModifier.NoModifier,
                Qt.KeyboardModifier.KeypadModifier,
            ),
        )
        if plain and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._browse(1 if key == Qt.Key.Key_Up else -1)
        elif key == Qt.Key.Key_Escape and self._browsed:
            self._show(-1)
            self._end()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        self._end()
        super().focusOutEvent(event)
        self.left.emit()

    def _on_edited(self) -> None:
        self._end()
        self._edited = True

    def _end(self) -> None:
        self._browsed, self._index, self._by_tab, self._edited = [], -1, False, False

    def _start(self, entries: list[str], by_tab: bool) -> None:
        self._typed = self._shown
        self._browsed, self._index, self._by_tab = entries, -1, by_tab

    def _browse(self, step: int) -> None:
        """Up: older. Down: newer, at last what was typed."""
        if not self._browsed or self._by_tab:
            if step < 0:
                return
            self._start([e for e in self._entries() if e != self._shown], by_tab=False)
        if -1 <= self._index + step < len(self._browsed):
            self._show(self._index + step)

    def _complete(self, step: int) -> bool:
        """False: there is nothing to complete, and Tab moves the focus."""
        if not self._by_tab:
            query = self.currentText().strip().lower().removeprefix("0x")
            found = [e for e in self._entries() if query in e.lower().removeprefix("0x")]
            if not self._edited or not query or found == [self._shown]:
                return False
            if not found:
                return False
            self._start(found, by_tab=True)
            self._index = -1 if step > 0 else 0
        count = len(self._browsed)
        self._show((self._index + step) % count)
        if count == 1:
            self._end()
        return True

    @property
    def _shown(self) -> str:
        return self.currentText() + (" ext" if self._extended else "")

    def _entries(self) -> list[str]:
        return [self.itemText(i) for i in range(self.count())]

    def _show(self, index: int) -> None:
        self._index = index
        self.chosen.emit(self._browsed[index] if index >= 0 else self._typed)
        self.edit.selectAll()
