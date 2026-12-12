"""Command manager (dialog)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple

from PySide6.QtCore import QItemSelectionModel, QMimeData, QModelIndex, Qt, Signal
from PySide6.QtGui import QAction, QDropEvent, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import KEYS, Catalog, Command
from termy.core.project import ProjectError, export_commands, import_commands

ALIAS, COMMAND, SENDS = range(3)  # columns
_EXTRA = Qt.ItemDataRole.UserRole
_FILTER = "termy commands (*.json *.termy)"
_MIME = "application/x-termy-commands"


class Row(NamedTuple):
    """A command as it is being edited; it may still be invalid."""

    alias: str = ""
    command: str = ""
    sends: bool = True  # its F key
    extra: dict[str, Any] = {}  # noqa: RUF012 (never changed)


class _Table(QTableWidget):
    dropped = Signal(int)  # the selected rows, before this row

    def __init__(self) -> None:
        super().__init__(0, 3)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDragDropOverwriteMode(False)  # between the rows, not onto a cell
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)

    def dropEvent(self, event: QDropEvent) -> None:
        """Qt would move single cells. Nothing is moved here; the manager does it."""
        if event.source() is not self:
            return
        y = event.position().toPoint().y()
        index = self.indexAt(event.position().toPoint())
        row = self.rowCount()
        if index.isValid():
            row = index.row() + (y > self.visualRect(index).center().y())
        event.setDropAction(Qt.DropAction.IgnoreAction)  # otherwise Qt removes the rows
        event.accept()
        self.dropped.emit(row)


class CommandManager(QDialog):
    """Edits a copy of a catalog; `catalog` holds the result after OK.

    Every change goes from one list of rows to the next; undo goes back to an earlier list.
    """

    def __init__(self, title: str, catalog: Catalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 480)
        self.catalog = catalog
        self.search = QLineEdit(placeholderText="Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.table = _Table()
        self.table.setHorizontalHeaderLabels(["Alias", "Command", "F key sends"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        # Only the last one fills the rest: a column in the middle that does can't be resized by the user.
        header.setStretchLastSection(True)
        for column, width in enumerate((130, 420)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeaderItem(SENDS).setToolTip(  # type: ignore[union-attr]
            "On: its F key sends the command at once. Off: it puts the command into the input.\n"
            "Commands with placeholders are always put into the input."
        )
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()

        Key = QKeySequence.StandardKey  # noqa: N806
        self.undo_action = self._action("Undo", self.undo, Key.Undo)
        self.redo_action = self._action("Redo", self.redo, Key.Redo)
        self._action("", None)
        self._action("Cut", self.cut, Key.Cut)
        self._action("Copy", self.copy, Key.Copy)
        self._action("Paste", self.paste, Key.Paste)
        self._action("", None)
        duplicate = self._action("Duplicate", self.duplicate, "Ctrl+D")
        delete = self._action("Delete", self.delete, Key.Delete)
        up = self._action("Up", lambda: self.move_selected(-1), "Alt+Up")
        down = self._action("Down", lambda: self.move_selected(1), "Alt+Down")
        tools = QHBoxLayout()
        for text, slot, keys in (
            ("Add", self.add, ""),
            ("Duplicate", duplicate.trigger, "Ctrl+D"),
            ("Delete", delete.trigger, "Del"),
            ("Up", up.trigger, "Alt+Up, or drag the row with the mouse"),
            ("Down", down.trigger, "Alt+Down, or drag the row with the mouse"),
            ("Import…", self._import, ""),
            ("Export…", self._export, ""),
        ):
            button = QPushButton(text)
            button.setAutoDefault(False)  # Enter belongs to the table
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the command keeps it
            button.setToolTip(keys)
            button.clicked.connect(lambda _=False, slot=slot: slot())
            tools.addWidget(button)
        tools.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.table, 1)
        layout.addLayout(tools)
        layout.addWidget(self.error)
        layout.addWidget(buttons)

        self._states: list[list[Row]] = [[_row(c) for c in catalog]]  # for undo and redo
        self._at = 0  # the one that is shown
        self._load(self._states[0], [0])
        self.table.itemChanged.connect(lambda _: self._remember())
        self.table.dropped.connect(self.move_before)

    def _action(
        self, text: str, slot: Callable[[], None] | None, keys: QKeySequence.StandardKey | str = ""
    ) -> QAction:
        """In the context menu of the table; the keys work while no cell is being edited."""
        action = QAction(text, self.table)
        if slot is None:
            action.setSeparator(True)
        else:
            action.setShortcut(QKeySequence(keys))
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.triggered.connect(lambda: slot())
        self.table.addAction(action)
        return action

    # ------------------------------------------------------------------ rows

    @property
    def rows(self) -> list[Row]:
        return [self._read(row) for row in range(self.table.rowCount())]

    def _read(self, row: int) -> Row:
        alias, command, sends = (self._item(row, column) for column in range(3))
        return Row(
            alias.text(),
            command.text(),
            sends.checkState() == Qt.CheckState.Checked,
            command.data(_EXTRA) or {},
        )

    def _item(self, row: int, column: int) -> QTableWidgetItem:
        item = self.table.item(row, column)
        assert item is not None  # _load fills every cell
        return item

    def _load(self, rows: list[Row], select: Iterable[int]) -> None:
        """Show these rows. The table keeps the focus, with these ones selected."""
        table = self.table
        column = max(0, table.currentColumn())
        table.blockSignals(True)
        table.setRowCount(0)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            table.setItem(i, ALIAS, QTableWidgetItem(row.alias))
            command = QTableWidgetItem(row.command)
            command.setData(_EXTRA, row.extra)
            table.setItem(i, COMMAND, command)
            sends = QTableWidgetItem()
            sends.setFlags(sends.flags() & ~Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsUserCheckable)
            sends.setCheckState(Qt.CheckState.Checked if row.sends else Qt.CheckState.Unchecked)
            table.setItem(i, SENDS, sends)
            # The first ones have an F key by their position.
            number = QTableWidgetItem(f"F{i + 1}" if i < KEYS else str(i + 1))
            number.setToolTip("The first twelve commands have F1 to F12")
            table.setVerticalHeaderItem(i, number)
        table.blockSignals(False)
        self._filter(self.search.text())
        chosen = [i for i in select if 0 <= i < len(rows)]
        if chosen:
            table.setFocus()  # for the keys, also after a button
            flags = QItemSelectionModel.SelectionFlag
            selection = table.selectionModel()
            selection.setCurrentIndex(table.model().index(chosen[0], column), flags.NoUpdate)
            for i in chosen:
                selection.select(table.model().index(i, 0), flags.Select | flags.Rows)
            table.scrollTo(table.model().index(chosen[0], column))

    def _selected(self) -> list[int]:
        """Never rows that the search hides."""
        rows = {index.row() for index in self.table.selectedIndexes()}
        return sorted(r for r in rows if not self.table.isRowHidden(r))

    def _begin(self) -> tuple[list[int], list[Row]]:
        """The selected rows and all rows; a cell that is being edited is taken over first."""
        selected = self._selected()
        self.table.setCurrentIndex(QModelIndex())
        return selected, self.rows

    def _change(self, rows: list[Row], select: Iterable[int]) -> None:
        self._load(rows, select)
        self._remember()

    # ------------------------------------------------------------------ undo

    def _remember(self) -> None:
        rows = self.rows
        if rows != self._states[self._at]:
            self._states[self._at + 1 :] = [rows]
            self._at += 1

    def undo(self) -> None:
        self._go(-1)

    def redo(self) -> None:
        self._go(1)

    def _go(self, step: int) -> None:
        self._begin()
        if 0 <= self._at + step < len(self._states):
            old = self._states[self._at]
            self._at += step
            new = self._states[self._at]
            # To where the difference is.
            same = next((i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b), len(new) - 1)
            self._load(new, [max(0, same)])

    # ------------------------------------------------------------------ changes

    def add(self) -> None:
        """A new row to type into. The command alone is enough."""
        _, rows = self._begin()
        self.search.clear()
        self._change([*rows, Row()], [len(rows)])
        self.table.setCurrentCell(len(rows), COMMAND)
        self.table.editItem(self._item(len(rows), COMMAND))

    def duplicate(self) -> None:
        """Each copy below its original, which stays selected."""
        selected, rows = self._begin()
        for i in reversed(selected):
            rows.insert(i + 1, _unique(rows[i], rows))
        self._change(rows, [i + n for n, i in enumerate(selected)])

    def delete(self) -> None:
        selected, rows = self._begin()
        if selected:
            left = [row for i, row in enumerate(rows) if i not in selected]
            self._change(left, [min(selected[0], len(left) - 1)])

    def move_selected(self, step: int) -> None:
        """One row up or down."""
        selected = self._selected()
        if selected:
            self.move_before(selected[0] - 1 if step < 0 else selected[-1] + 2)

    def move_before(self, target: int) -> None:
        """The selected rows together, before the row `target`."""
        selected, rows = self._begin()
        self.search.clear()  # the order is only clear with all rows
        target = max(0, min(target, len(rows)))
        moved = [rows[i] for i in selected]
        start = target - sum(i < target for i in selected)
        left = [row for i, row in enumerate(rows) if i not in selected]
        self._change([*left[:start], *moved, *left[start:]], range(start, start + len(moved)))

    # ------------------------------------------------------------------ clipboard

    def copy(self) -> None:
        """Other programs get a line per command: alias, tab, command."""
        chosen = [self._read(i) for i in self._selected()]
        if chosen:
            data = QMimeData()
            data.setText("".join(f"{row.alias}\t{row.command}\n" for row in chosen))
            data.setData(_MIME, json.dumps(chosen).encode())
            QGuiApplication.clipboard().setMimeData(data)

    def cut(self) -> None:
        self.copy()
        self.delete()

    def paste(self) -> None:
        """Below the selected rows. Lines of a text become commands, with an alias before a tab."""
        data = QGuiApplication.clipboard().mimeData()
        if data.hasFormat(_MIME):
            new = [Row(*row) for row in json.loads(bytes(data.data(_MIME).data()))]
        else:
            new = [_from_text(line) for line in data.text().splitlines() if line.strip()]
        if not new:
            return
        selected, rows = self._begin()
        self.search.clear()
        start = selected[-1] + 1 if selected else len(rows)
        for i, row in enumerate(new, start):
            rows.insert(i, _unique(row, rows))
        self._change(rows, range(start, start + len(new)))

    # ------------------------------------------------------------------ search and files

    def _filter(self, text: str) -> None:
        text = text.lower()
        for i, row in enumerate(self.rows):
            self.table.setRowHidden(i, text not in row.alias.lower() and text not in row.command.lower())

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Commands", "", _FILTER)
        if path:
            self.import_from(Path(path))

    def import_from(self, path: Path) -> None:
        """Adds the commands that are not there yet."""
        try:
            commands, problems = import_commands(path)
        except ProjectError as e:
            self._show_error(str(e))
            return
        selected, rows = self._begin()
        present = {row.command for row in rows}
        new = [c for c in commands if c.command not in present]
        self._change([*rows, *map(_row, new)], selected)
        text = f"{len(new)} commands imported, {len(commands) - len(new)} were there already."
        self._show_error("; ".join([text, *problems])) if problems else self._show(text)

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Commands", "commands.json", _FILTER)
        if path:
            self.export_to(Path(path))

    def export_to(self, path: Path) -> None:
        catalog = self._build()
        if catalog is None:
            return
        try:
            export_commands(catalog, path)
        except ProjectError as e:
            self._show_error(str(e))
            return
        self._show(f"{len(catalog)} commands exported.")

    # ------------------------------------------------------------------ result

    def _build(self) -> Catalog | None:
        """The catalog of the table, or None after showing what is wrong. Empty rows are skipped."""
        catalog = Catalog()
        for i, row in enumerate(self.rows):
            alias, command = row.alias.strip(), row.command.strip()
            if not alias and not command:
                continue
            try:
                catalog.add(Command(command, alias, dict(row.extra), row.sends))
            except ValueError as e:
                self.search.clear()
                self.table.selectRow(i)
                self._show_error(f"Row {i + 1}: {e}")
                return None
        return catalog

    def accept(self) -> None:
        self._begin()  # the cell that is being edited belongs to the result
        catalog = self._build()
        if catalog is not None:
            self.catalog = catalog
            super().accept()

    def _show(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _show_error(self, text: str) -> None:
        self._show(f"⚠ {text}")


def _row(command: Command) -> Row:
    return Row(command.alias, command.command, command.key_sends, command.extra)


def _from_text(line: str) -> Row:
    alias, tab, command = line.partition("\t")
    return Row(alias.strip(), command.strip()) if tab else Row(command=line.strip())


def _unique(row: Row, rows: list[Row]) -> Row:
    """A command and an alias can exist only once."""
    commands = {r.command for r in rows}
    name, n = row.command, 1
    while name and name in commands:
        name = f"{row.command} (copy{f' {n}' if n > 1 else ''})"
        n += 1
    return row._replace(command=name, alias="" if row.alias in {r.alias for r in rows} else row.alias)
