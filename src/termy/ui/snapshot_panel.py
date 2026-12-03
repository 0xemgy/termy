"""Snapshot sidebar: the project's snapshots, newest first, to view, copy as text or HTML, save and delete."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from termy.core.snapshots import Snapshot, SnapshotStore, file_name
from termy.term.snapshot import snapshot_text

_SNAPSHOT = Qt.ItemDataRole.UserRole
_PREVIEW_LINES = 12
_FILTERS = "Text (*.txt);;HTML (*.html)"


def when(taken: datetime) -> str:
    """The time of today, otherwise date and time."""
    local = taken.astimezone()
    return f"{local:%H:%M:%S}" if local.date() == datetime.now().date() else f"{local:%Y-%m-%d %H:%M:%S}"


def size(s: Snapshot) -> str:
    return f"{s.screen.get('cols', '?')}\N{MULTIPLICATION SIGN}{s.screen.get('rows', '?')}"


def header(project: str, s: Snapshot) -> str:
    return f"{project}, {s.taken.astimezone():%Y-%m-%d %H:%M:%S}, {s.reason}, {size(s)}"


def as_text(project: str, snapshots: list[Snapshot]) -> str:
    """Oldest first, each with a header line."""
    parts = []
    for s in sorted(snapshots, key=lambda s: s.taken):
        parts += [f"--- {header(project, s)} ---", *snapshot_text(s.screen)]
    return "\n".join(parts) + "\n" if parts else ""


class _List(QListWidget):
    """Ctrl+C copies the selected snapshots as text, Delete deletes them."""

    copy_requested = Signal()
    delete_requested = Signal()

    def event(self, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and (event.matches(QKeySequence.StandardKey.Copy) or event.key() == Qt.Key.Key_Delete)
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_requested.emit()
        elif event.key() == Qt.Key.Key_Delete:
            self.delete_requested.emit()
        else:
            super().keyPressEvent(event)


class SnapshotPanel(QWidget):
    view_requested = Signal(object)  # Snapshot: show it full size in the terminal
    take_requested = Signal()
    info = Signal(str)
    error = Signal(str)

    def __init__(self, html_of: Callable[[dict[str, object]], str], parent: QWidget | None = None) -> None:
        """`html_of` turns the screen of a snapshot into HTML with the colours of the terminal."""
        super().__init__(parent)
        self._html_of = html_of
        self.store = SnapshotStore()
        self.project = ""
        self._automatic_allowed = True
        self.ask: Callable[[str], bool] = lambda _: True  # the window asks before deleting

        self.search = QLineEdit(placeholderText="Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        self.take_button = QPushButton("Take")
        self.take_button.setToolTip("Take a snapshot of the screen as it is shown")
        self.take_button.clicked.connect(self.take_requested)
        self.automatic = QCheckBox("Automatic")
        self.automatic.setChecked(True)
        self.automatic.setToolTip("Also list the snapshots a recording took by itself")
        self.automatic.toggled.connect(self.refresh)
        self.list = _List()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setWordWrap(False)
        self.list.itemClicked.connect(self._on_clicked)
        self.list.copy_requested.connect(self.copy_text)
        self.list.delete_requested.connect(self.delete_selected)
        self.list.itemSelectionChanged.connect(self._update_buttons)

        self.copy_button = QToolButton()
        self.copy_button.setText("Copy")
        self.copy_button.setToolTip("Copy the selected snapshots as text; the arrow offers HTML")
        self.copy_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        formats = QMenu(self.copy_button)
        formats.addAction("As Text").triggered.connect(self.copy_text)
        formats.addAction("As HTML (with colours)").triggered.connect(self.copy_html)
        self.copy_button.setMenu(formats)
        self.copy_button.clicked.connect(self.copy_text)
        self.save_button = QPushButton("Save As…")
        self.save_button.clicked.connect(self._save)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self.delete_selected)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.take_button)
        bottom = QHBoxLayout()
        for widget in (self.copy_button, self.save_button, self.delete_button):
            bottom.addWidget(widget)
        bottom.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(top)
        layout.addWidget(self.automatic)
        layout.addWidget(self.list, 1)
        layout.addLayout(bottom)
        self.setMinimumWidth(200)
        self._update_buttons()

    def set_store(self, store: SnapshotStore, project: str, automatic: bool) -> None:
        """`automatic` False: the project doesn't list automatic snapshots at all."""
        self.store, self.project = store, project
        self._automatic_allowed = automatic
        self.automatic.setVisible(automatic)
        self.refresh()

    def add(self, snapshot: Snapshot, select: bool = True) -> None:
        """`select` False, e.g. for automatic ones: the selection of the user stays."""
        stored = self.store.add(snapshot)
        self.refresh()
        if select and self.list.count() and self.list.item(0).data(_SNAPSHOT) is stored:
            self.list.setCurrentRow(0)

    # ------------------------------------------------------------------ list

    def refresh(self) -> None:
        chosen = {id(s) for s in self.selected}
        query = self.search.text().lower()
        self.list.clear()
        for s in self.store.snapshots:
            if s.automatic and not (self._automatic_allowed and self.automatic.isChecked()):
                continue
            lines = [line for line in snapshot_text(s.screen) if line.strip()]
            if query and query not in "\n".join([s.reason, *lines]).lower():
                continue
            first = lines[0].strip()[:60] if lines else "(empty)"
            item = QListWidgetItem(f"{when(s.taken)}  {s.reason}  {size(s)}\n    {first}")
            item.setData(_SNAPSHOT, s)
            item.setToolTip("\n".join(lines[:_PREVIEW_LINES]) or "(empty)")
            self.list.addItem(item)
            item.setSelected(id(s) in chosen)
        self._update_buttons()

    @property
    def shown(self) -> list[Snapshot]:
        return [self.list.item(i).data(_SNAPSHOT) for i in range(self.list.count())]

    @property
    def selected(self) -> list[Snapshot]:
        return [item.data(_SNAPSHOT) for item in self.list.selectedItems()]

    def _on_clicked(self, item: QListWidgetItem) -> None:
        self.view_requested.emit(item.data(_SNAPSHOT))

    def _update_buttons(self) -> None:
        any_selected = bool(self.list.selectedItems())
        for widget in (self.copy_button, self.save_button, self.delete_button):
            widget.setEnabled(any_selected)

    # ------------------------------------------------------------------ formats

    def html(self, snapshots: list[Snapshot]) -> str:
        parts = [
            f"<p><b>{header(self.project, s)}</b></p>{self._html_of(s.screen)}"
            for s in sorted(snapshots, key=lambda s: s.taken)
        ]
        return "<html><body>" + "".join(parts) + "</body></html>"

    def copy(self, snapshots: list[Snapshot], html: bool) -> None:
        """With HTML, programs that know no HTML get the text."""
        data = QMimeData()
        data.setText(as_text(self.project, snapshots))
        if html:
            data.setHtml(self.html(snapshots))
        QGuiApplication.clipboard().setMimeData(data)

    def copy_text(self) -> None:
        if snapshots := self.selected:
            self.copy(snapshots, html=False)
            self.info.emit(f"{len(snapshots)} snapshot(s) copied as text")

    def copy_html(self) -> None:
        if snapshots := self.selected:
            self.copy(snapshots, html=True)
            self.info.emit(f"{len(snapshots)} snapshot(s) copied as HTML")

    def _save(self) -> None:
        snapshots = self.selected
        if not snapshots:
            return
        name = file_name(self.project, max(s.taken for s in snapshots), ".txt")
        path, chosen = QFileDialog.getSaveFileName(self, "Save Snapshots As", name, _FILTERS)
        if path:
            suffix = ".html" if "html" in chosen.lower() else ".txt"
            self.save_to(Path(path) if Path(path).suffix else Path(path + suffix), snapshots)

    def save_to(self, path: Path, snapshots: list[Snapshot]) -> None:
        """HTML for .html and .htm, otherwise text. Several snapshots go into one file."""
        html = path.suffix.lower() in (".html", ".htm")
        content = self.html(snapshots) if html else as_text(self.project, snapshots)
        try:
            path.write_text(content, encoding="utf-8", newline="\n")
        except OSError as e:
            self.error.emit(f"The snapshots could not be saved: {e}")
            return
        self.info.emit(f"Saved {path}")

    def delete_selected(self) -> None:
        snapshots = self.selected
        if snapshots and self.ask(f"Delete {len(snapshots)} snapshot(s)? This can't be undone."):
            self.store.delete(snapshots)
            self.refresh()
