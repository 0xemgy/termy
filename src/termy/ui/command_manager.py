"""Command manager (dialog) and command browser (dock)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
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
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import Catalog, Command
from termy.core.project import ProjectError, export_commands, import_commands

COLUMNS = ("command", "alias", "description", "category", "shortcut")
_EXTRA = Qt.ItemDataRole.UserRole
_FILTER = "termy commands (*.json *.termy)"
# Keys that termy uses itself
RESERVED = {"F1", "F6", "Tab", "Esc", "Return", "Enter", "Up", "Down", "Ctrl+S", "Ctrl+N", "Ctrl+O"} | {
    f"Ctrl+{key}" for key in "ACDEKLRUVWXYZ"
}


def shortcut_problem(text: str, used: set[str]) -> str:
    """What is wrong with a shortcut, or "". `used` are those of the commands before."""
    sequence = QKeySequence(text).toString()
    if not sequence or "\x00" in sequence:
        return f"{text!r} is not a shortcut"
    if sequence in RESERVED:
        return f"{sequence} is used by termy"
    if "+" not in sequence and not sequence.startswith("F"):
        return f"{sequence} is needed for typing"
    if sequence in used:
        return f"{sequence} is used twice"
    return ""


class CommandManager(QDialog):
    """Edits a copy of a catalog; `catalog` holds the result after OK."""

    def __init__(self, title: str, catalog: Catalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 480)
        self.catalog = catalog
        self.search = QLineEdit(placeholderText="Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([c.capitalize() for c in COLUMNS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setColumnWidth(0, 260)
        self.table.setColumnWidth(2, 220)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()

        tools = QHBoxLayout()
        for text, slot in (
            ("Add", self.add),
            ("Duplicate", self.duplicate),
            ("Delete", self.delete),
            ("Import…", self._import),
            ("Export…", self._export),
        ):
            button = QPushButton(text)
            button.setAutoDefault(False)  # Enter belongs to the table
            button.clicked.connect(slot)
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
        for command in catalog:
            self._insert(self.table.rowCount(), command)

    # ------------------------------------------------------------------ rows

    def _insert(self, row: int, command: Command | None) -> None:
        self.table.insertRow(row)
        for column, name in enumerate(COLUMNS):
            self.table.setItem(row, column, QTableWidgetItem(getattr(command, name) if command else ""))
        self._item(row, 0).setData(_EXTRA, command.extra if command else {})

    def _rows(self) -> list[int]:
        return sorted({index.row() for index in self.table.selectedIndexes()})

    def _item(self, row: int, column: int) -> QTableWidgetItem:
        item = self.table.item(row, column)
        assert item is not None  # _insert fills every cell
        return item

    def _text(self, row: int, column: int) -> str:
        return self._item(row, column).text()

    def add(self) -> None:
        """A new row to type into. The command alone is enough."""
        self.search.clear()
        row = self.table.rowCount()
        self._insert(row, None)
        self.table.setCurrentCell(row, 0)
        self.table.editItem(self._item(row, 0))

    def duplicate(self) -> None:
        for row in reversed(self._rows()):
            # An alias or shortcut can exist only once.
            copied = Command(
                self._text(row, 0) + " (copy)",
                "",
                self._text(row, 2),
                self._text(row, 3),
                "",
                dict(self._item(row, 0).data(_EXTRA) or {}),
            )
            self._insert(row + 1, copied)

    def delete(self) -> None:
        for row in reversed(self._rows()):
            self.table.removeRow(row)

    def _filter(self, text: str) -> None:
        text = text.lower()
        for row in range(self.table.rowCount()):
            found = any(text in self._text(row, c).lower() for c in range(len(COLUMNS)))
            self.table.setRowHidden(row, not found)

    # ------------------------------------------------------------------ files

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
        present = {self._text(row, 0) for row in range(self.table.rowCount())}
        new = [c for c in commands if c.command not in present]
        for command in new:
            self._insert(self.table.rowCount(), command)
        self._filter(self.search.text())
        skipped = len(commands) - len(new)
        text = f"{len(new)} commands imported, {skipped} were there already."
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
        used: set[str] = set()
        for row in range(self.table.rowCount()):
            values = [self._text(row, c).strip() for c in range(len(COLUMNS))]
            if not any(values):
                continue
            problem = shortcut_problem(values[4], used) if values[4] else ""
            if values[4]:
                used.add(QKeySequence(values[4]).toString())
            if not problem:
                problem = _add(catalog, values, self._item(row, 0).data(_EXTRA) or {})
            if problem:
                self.search.clear()
                self.table.selectRow(row)
                self._show_error(f"Row {row + 1}: {problem}")
                return None
        return catalog

    def accept(self) -> None:
        # The cell that is being edited belongs to the result.
        self.table.setCurrentCell(-1, -1)
        catalog = self._build()
        if catalog is not None:
            self.catalog = catalog
            super().accept()

    def _show(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _show_error(self, text: str) -> None:
        self._show(f"⚠ {text}")


def _add(catalog: Catalog, values: list[str], extra: dict[str, object]) -> str:
    try:
        catalog.add(Command(*values, extra=dict(extra)))
    except ValueError as e:
        return str(e)
    return ""


_SEND = 1  # column


class CommandBrowser(QWidget):
    """The catalog by category and the recently used commands.

    A double click loads one into the input, a click on Send sends it.
    """

    loaded = Signal(str)
    send_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._catalog: Callable[[], Catalog] = Catalog
        self._recent: list[str] = []
        self.search = QLineEdit(placeholderText="Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Command", "", "Shortcut", "Description"])
        self.tree.setIndentation(12)
        self.setMinimumWidth(240)  # room for the Send column
        for column in (0, _SEND, 2):
            self.tree.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemActivated.connect(self._on_activated)
        self.tree.itemClicked.connect(self._on_clicked)
        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.tree)

    def set_source(self, catalog: Callable[[], Catalog]) -> None:
        self._catalog = catalog

    def set_recent(self, commands: list[str]) -> None:
        self._recent = commands
        self.refresh()

    def refresh(self) -> None:
        query = self.search.text().lower()
        self.tree.clear()
        groups: dict[str, list[tuple[str, str, str, str]]] = {
            "Recently used": [(c, c, "", "") for c in self._recent]
        }
        for c in self._catalog():
            groups.setdefault(c.category or "Other", []).append(
                (c.name, c.command, c.shortcut, c.description)
            )
        for title, rows in groups.items():
            found = [r for r in rows if query in " ".join(r).lower()]
            if not found:
                continue
            group = QTreeWidgetItem(self.tree, [title])
            group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for name, command, shortcut, description in found:
                item = QTreeWidgetItem(group, [name, "▶ Send", shortcut, description])
                item.setToolTip(0, command)
                item.setToolTip(_SEND, f"Send: {command}")
                item.setData(0, Qt.ItemDataRole.UserRole, command)
            group.setExpanded(True)

    def _on_activated(self, item: QTreeWidgetItem, column: int) -> None:
        command = item.data(0, Qt.ItemDataRole.UserRole)
        if command and column != _SEND:
            self.loaded.emit(command)

    def _on_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        command = item.data(0, Qt.ItemDataRole.UserRole)
        if command and column == _SEND:
            self.send_requested.emit(command)
