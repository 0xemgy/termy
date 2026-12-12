"""Command manager (dialog)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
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

from termy.core.commands import Catalog, Command
from termy.core.project import ProjectError, export_commands, import_commands

COLUMNS = ("command", "alias", "description", "category", "shortcut")  # columns with text
ON_SHORTCUT, ENABLED = len(COLUMNS), len(COLUMNS) + 1
# What the shortcut of a command does; None: as in the settings.
SHORTCUT_CHOICES: list[tuple[str, bool | None]] = [
    ("As in Settings", None),
    ("Send", True),
    ("Insert", False),
]
_EXTRA = Qt.ItemDataRole.UserRole
_FILTER = "termy commands (*.json *.termy)"
# Command shortcuts are function keys only, as in the tool termy replaces; termy uses none of them
# (user, 2026-12-03).
FUNCTION_KEYS = [f"F{n}" for n in range(1, 13)]


def shortcut_problem(text: str, used: set[str]) -> str:
    """What is wrong with a shortcut, or "". `used` are those of the commands before."""
    sequence = QKeySequence(text).toString()
    if not sequence or "\x00" in sequence:
        return f"{text!r} is not a shortcut"
    if sequence not in FUNCTION_KEYS:
        return f"{sequence} can't be used: only F1 to F12"
    if sequence in used:
        return f"{sequence} is used twice"
    return ""


class CommandManager(QDialog):
    """Edits a copy of a catalog; `catalog` holds the result after OK."""

    def __init__(self, title: str, catalog: Catalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(960, 480)
        self.catalog = catalog
        self.search = QLineEdit(placeholderText="Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.table = QTableWidget(0, len(COLUMNS) + 2)
        self.table.setHorizontalHeaderLabels([*(c.capitalize() for c in COLUMNS), "On shortcut", "On"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        # Only the last one fills the rest: a column in the middle that does can't be resized by the user.
        header.setStretchLastSection(True)
        header.moveSection(ENABLED, 0)  # first on the screen, last in the code
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        for column, width in enumerate((240, 90, 250, 100, 80)):
            self.table.setColumnWidth(column, width)
        self.table.setColumnWidth(ENABLED, 36)
        self.table.horizontalHeaderItem(ENABLED).setToolTip(  # type: ignore[union-attr]
            "Enabled. A disabled command is not sent by its button or its shortcut, and not suggested."
        )
        self.table.horizontalHeaderItem(4).setToolTip("F1 to F12")  # type: ignore[union-attr]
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
        choice = QComboBox()
        for text, value in SHORTCUT_CHOICES:
            choice.addItem(text, value)
        choice.setCurrentIndex(
            [v for _, v in SHORTCUT_CHOICES].index(command.shortcut_sends if command else None)
        )
        self.table.setCellWidget(row, ON_SHORTCUT, choice)
        enabled = QTableWidgetItem()
        enabled.setFlags(
            Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable
        )
        enabled.setCheckState(
            Qt.CheckState.Checked if not command or command.enabled else Qt.CheckState.Unchecked
        )
        self.table.setItem(row, ENABLED, enabled)

    def _rows(self) -> list[int]:
        return sorted({index.row() for index in self.table.selectedIndexes()})

    def _item(self, row: int, column: int) -> QTableWidgetItem:
        item = self.table.item(row, column)
        assert item is not None  # _insert fills every cell
        return item

    def _text(self, row: int, column: int) -> str:
        return self._item(row, column).text()

    def choice(self, row: int) -> QComboBox:
        widget = self.table.cellWidget(row, ON_SHORTCUT)
        assert isinstance(widget, QComboBox)
        return widget

    def is_enabled(self, row: int) -> bool:
        return self._item(row, ENABLED).checkState() == Qt.CheckState.Checked

    def set_enabled(self, row: int, enabled: bool) -> None:
        self._item(row, ENABLED).setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)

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
                enabled=self.is_enabled(row),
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
                extra = self._item(row, 0).data(_EXTRA) or {}
                problem = _add(catalog, values, extra, self.is_enabled(row), self.choice(row).currentData())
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


def _add(
    catalog: Catalog, values: list[str], extra: dict[str, object], enabled: bool, sends: bool | None
) -> str:
    try:
        catalog.add(Command(*values, extra=dict(extra), enabled=enabled, shortcut_sends=sends))
    except ValueError as e:
        return str(e)
    return ""
