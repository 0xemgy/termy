"""Script manager: the scripts of a project, their steps and waits."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtWidgets import (
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import Catalog
from termy.core.scripts import MAX_REPEAT, Script, Step

_EXTRA = Qt.ItemDataRole.UserRole
DEFAULT_WAIT = "500"


@dataclass
class _Row:
    command: str = ""
    wait: str = DEFAULT_WAIT  # as typed
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Draft:
    """A script as it is typed; it may be incomplete."""

    name: str
    repeat: int = 1
    rows: list[_Row] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def of(cls, script: Script) -> _Draft:
        rows = [_Row(s.command, str(s.wait_ms), dict(s.extra)) for s in script.steps]
        return cls(script.name, script.repeat, rows, dict(script.extra))

    def build(self) -> Script:
        """Raises ValueError. Rows without a command and a wait of their own are skipped."""
        steps = []
        for number, row in enumerate(self.rows, 1):
            if not row.command.strip() and row.wait.strip() in ("", DEFAULT_WAIT):
                continue
            try:
                wait = int(row.wait.strip() or "0")
            except ValueError:
                raise ValueError(f"step {number}: {row.wait!r} is not a number of milliseconds") from None
            try:
                steps.append(Step(row.command.strip(), wait, row.extra))
            except ValueError as e:
                raise ValueError(f"step {number}: {e}") from None
        return Script(self.name.strip(), tuple(steps), self.repeat, self.extra)


class _CommandDelegate(QStyledItemDelegate):
    """Suggests the commands of the catalog while typing."""

    def __init__(self, commands: list[str], parent: QWidget) -> None:
        super().__init__(parent)
        self._commands = commands

    def createEditor(
        self, parent: QWidget, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QWidget:
        edit = QLineEdit(parent)
        completer = QCompleter(self._commands, edit)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        edit.setCompleter(completer)
        return edit


class ScriptManager(QDialog):
    """Edits a copy; `scripts` holds the result after OK."""

    def __init__(self, title: str, scripts: list[Script], catalog: Catalog, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 460)
        self.scripts = list(scripts)
        self._drafts = [_Draft.of(s) for s in scripts]
        self._shown = -1

        self.list = QListWidget()
        self.list.setMaximumWidth(220)
        self.name = QLineEdit()
        self.repeat = QSpinBox(minimum=0, maximum=MAX_REPEAT)
        self.repeat.setSpecialValueText("until stopped")
        self.repeat.setToolTip("How often the script runs. 0: until you stop it.")
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Command", "Wait after (ms)"])
        self.table.horizontalHeader().setStretchLastSection(True)  # both columns can be resized
        self.table.setColumnWidth(0, 380)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setItemDelegateForColumn(
            0, _CommandDelegate([c.command for c in catalog.enabled], self.table)
        )
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setAutoDefault(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        left = QVBoxLayout()
        left.addWidget(QLabel("Scripts"))
        left.addWidget(self.list, 1)
        left.addLayout(_buttons(("New", self.add), ("Duplicate", self.duplicate), ("Delete", self.delete)))
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Repeat", self.repeat)
        self._editor = QWidget()
        right = QVBoxLayout(self._editor)
        right.setContentsMargins(0, 0, 0, 0)
        right.addLayout(form)
        right.addWidget(self.table, 1)
        right.addLayout(
            _buttons(
                ("Add Step", self.add_step),
                ("Duplicate Step", self.duplicate_step),
                ("Delete Step", self.delete_step),
                ("↑", lambda: self.move_step(-1)),
                ("↓", lambda: self.move_step(1)),
            )
        )
        columns = QHBoxLayout()
        columns.addLayout(left)
        columns.addWidget(self._editor, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(columns, 1)
        layout.addWidget(self.error)
        layout.addWidget(buttons)

        self.name.textEdited.connect(self._on_name)
        self.list.currentRowChanged.connect(self._show)
        for draft in self._drafts:
            self.list.addItem(draft.name)
        self.list.setCurrentRow(0 if self._drafts else -1)
        self._show(self.list.currentRow())

    # ------------------------------------------------------------------ scripts

    def add(self) -> None:
        self._insert(_Draft(self._free_name("Script"), rows=[_Row()]))
        self.name.setFocus()
        self.name.selectAll()

    def duplicate(self) -> None:
        self._keep()
        if self._shown >= 0:
            old = self._drafts[self._shown]
            rows = [_Row(r.command, r.wait, dict(r.extra)) for r in old.rows]
            self._insert(_Draft(self._free_name(old.name), old.repeat, rows, dict(old.extra)))

    def delete(self) -> None:
        row = self._shown
        if row < 0:
            return
        self._shown = -1  # what the editor shows is gone
        del self._drafts[row]
        self.list.blockSignals(True)
        self.list.takeItem(row)
        self.list.blockSignals(False)
        self._show(self.list.currentRow())

    def _insert(self, draft: _Draft) -> None:
        self._drafts.append(draft)
        self.list.addItem(draft.name)
        self.list.setCurrentRow(len(self._drafts) - 1)

    def _free_name(self, name: str) -> str:
        self._keep()
        used = {d.name for d in self._drafts}
        number = 1
        while f"{name} {number}" in used:
            number += 1
        return f"{name} {number}"

    def _on_name(self, text: str) -> None:
        if item := self.list.item(self._shown):
            item.setText(text)

    def _show(self, index: int) -> None:
        self._keep()
        self._shown = index
        self._editor.setEnabled(index >= 0)
        draft = self._drafts[index] if index >= 0 else _Draft("")
        self.name.setText(draft.name)
        self.repeat.setValue(draft.repeat)
        self._show_rows(draft.rows)

    def _keep(self) -> None:
        """What the editor shows goes into its draft."""
        self._end_editing()
        if self._shown >= 0:
            draft = self._drafts[self._shown]
            draft.name, draft.repeat, draft.rows = self.name.text(), self.repeat.value(), self._rows()

    # ------------------------------------------------------------------ steps

    def _end_editing(self) -> None:
        """The cell that is being edited belongs to the result."""
        row = self.table.currentRow()
        self.table.setCurrentCell(-1, -1)
        if row >= 0:
            self.table.selectRow(row)

    def _rows(self) -> list[_Row]:
        rows = []
        for row in range(self.table.rowCount()):
            command, wait = self.table.item(row, 0), self.table.item(row, 1)
            assert command is not None and wait is not None  # _show_rows fills every cell
            rows.append(_Row(command.text(), wait.text(), command.data(_EXTRA) or {}))
        return rows

    def _show_rows(self, rows: list[_Row], selected: int = -1) -> None:
        self.table.setRowCount(0)
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            command, wait = QTableWidgetItem(row.command), QTableWidgetItem(row.wait)
            command.setData(_EXTRA, row.extra)
            wait.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(i, 0, command)
            self.table.setItem(i, 1, wait)
        if selected >= 0:
            self.table.selectRow(selected)

    def _selected(self) -> int:
        return self.table.currentRow()

    def add_step(self) -> None:
        """Below the selected one, ready to type."""
        self._end_editing()
        rows, at = self._rows(), self._selected()
        at = at + 1 if at >= 0 else len(rows)
        rows.insert(at, _Row())
        self._show_rows(rows, at)
        self.table.setCurrentCell(at, 0)
        self.table.edit(self.table.model().index(at, 0))

    def duplicate_step(self) -> None:
        self._end_editing()
        rows, at = self._rows(), self._selected()
        if at >= 0:
            rows.insert(at + 1, _Row(rows[at].command, rows[at].wait, dict(rows[at].extra)))
            self._show_rows(rows, at + 1)

    def delete_step(self) -> None:
        self._end_editing()
        rows = self._rows()
        selected = {index.row() for index in self.table.selectedIndexes()}
        if selected:
            left = [r for i, r in enumerate(rows) if i not in selected]
            self._show_rows(left, min(min(selected), len(left) - 1))

    def move_step(self, by: int) -> None:
        self._end_editing()
        rows, at = self._rows(), self._selected()
        if at >= 0 and 0 <= at + by < len(rows):
            rows[at], rows[at + by] = rows[at + by], rows[at]
            self._show_rows(rows, at + by)

    # ------------------------------------------------------------------ result

    def accept(self) -> None:
        self._keep()
        scripts: list[Script] = []
        for i, draft in enumerate(self._drafts):
            try:
                script = draft.build()
                if any(s.name == script.name for s in scripts):
                    raise ValueError("the name exists twice")
            except ValueError as e:
                self.list.setCurrentRow(i)
                self.error.setText(f"⚠ {draft.name or 'Script'}: {e}")
                self.error.show()
                return
            scripts.append(script)
        self.scripts = scripts
        super().accept()


def _buttons(*entries: tuple[str, Any]) -> QHBoxLayout:
    row = QHBoxLayout()
    for text, slot in entries:
        button = QPushButton(text)
        button.setAutoDefault(False)  # Enter belongs to the table
        button.clicked.connect(lambda _=False, slot=slot: slot())
        row.addWidget(button)
    row.addStretch(1)
    return row
