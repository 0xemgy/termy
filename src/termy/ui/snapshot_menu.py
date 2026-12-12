"""Snapshots menu: take one, look at the project's snapshots, copy, save and delete them (ADR-035)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QMimeData, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QFileDialog, QMenu, QWidget

from termy.core.snapshots import Snapshot, SnapshotStore, file_name
from termy.term.snapshot import snapshot_text

NEWEST = 15  # in the menu itself; older ones are in a submenu
_PREVIEW = 40  # characters of the first line
_FILTERS = "Text (*.txt);;HTML (*.html)"


def when(taken: datetime) -> str:
    """The time of today, otherwise date and time."""
    local = taken.astimezone()
    return f"{local:%H:%M:%S}" if local.date() == datetime.now().date() else f"{local:%Y-%m-%d %H:%M:%S}"


def header(project: str, s: Snapshot) -> str:
    size = f"{s.screen.get('cols', '?')}\N{MULTIPLICATION SIGN}{s.screen.get('rows', '?')}"
    source = f" {s.source}" if s.source else ""
    return f"{project}, {s.taken.astimezone():%Y-%m-%d %H:%M:%S}, {s.reason}{source}, {size}"


def as_text(project: str, s: Snapshot) -> str:
    return "\n".join([f"--- {header(project, s)} ---", *snapshot_text(s.screen)]) + "\n"


class SnapshotMenu(QMenu):
    """Copy, save and delete are about the snapshot that is shown in the terminal."""

    view_requested = Signal(object)  # Snapshot: show it full size in the terminal
    take_requested = Signal()
    deleted = Signal()  # the one that was shown
    info = Signal(str)
    error = Signal(str)

    def __init__(self, html_of: Callable[[dict[str, object]], str], parent: QWidget | None = None) -> None:
        """`html_of` turns the screen of a snapshot into HTML with the colours of the terminal."""
        super().__init__("S&napshots", parent)
        self._html_of = html_of
        self.store = SnapshotStore()
        self.project = ""
        self.current: Snapshot | None = None  # shown in the terminal
        self.ask: Callable[[str], bool] = lambda _: True  # the window asks before deleting

        self.take_action = self._command("&Take Snapshot", self.take_requested.emit)
        self.addSeparator()
        self.copy_action = self._command("&Copy Shown Snapshot", self.copy_shown)
        self.save_action = self._command("&Save Shown Snapshot As…", self._save)
        self.delete_action = self._command("&Delete Shown Snapshot…", self.delete_shown)
        self.delete_all_action = self._command("Delete &All Snapshots…", self.delete_all)
        self.addSeparator()
        self.listed: list[QAction] = []  # what `refresh` made
        self.older = QMenu("&Older", self)
        self.recorded = QMenu("From &Recordings", self)
        for menu in (self.older, self.recorded):
            menu.setStyleSheet("QMenu { menu-scrollable: 1; }")  # not in columns
        self.aboutToShow.connect(self.refresh)
        self.show_current(None)

    def _command(self, text: str, slot: Callable[[], object]) -> QAction:
        action = self.addAction(text)
        action.triggered.connect(lambda: slot())
        return action

    def set_store(self, store: SnapshotStore, project: str) -> None:
        self.store, self.project = store, project

    def show_current(self, snapshot: Snapshot | None) -> None:
        self.current = snapshot
        for action in (self.copy_action, self.save_action, self.delete_action):
            action.setEnabled(snapshot is not None)

    def refresh(self) -> None:
        """The snapshots, newest first; those that a recording took by itself are in a submenu."""
        for action in self.listed:
            self.removeAction(action)
            if action not in (self.older.menuAction(), self.recorded.menuAction()):
                action.deleteLater()
        self.older.clear()
        self.recorded.clear()
        manual = [s for s in self.store.snapshots if not s.automatic]
        self.listed = [self._entry(s, self) for s in manual[:NEWEST]]
        for s in manual[NEWEST:]:
            self._entry(s, self.older)
        for s in self.store.snapshots:
            if s.automatic:
                self._entry(s, self.recorded)
        for menu in (self.older, self.recorded):
            if menu.actions():
                self.addMenu(menu)
                self.listed.append(menu.menuAction())
        if not self.listed:
            none = self.addAction("No snapshots")
            none.setEnabled(False)
            self.listed.append(none)
        self.delete_all_action.setEnabled(bool(self.store.snapshots))

    def _entry(self, s: Snapshot, menu: QMenu) -> QAction:
        first = next((line.strip() for line in snapshot_text(s.screen) if line.strip()), "(empty)")
        reason = f"  {s.reason}" if s.automatic or s.source else ""
        action = menu.addAction(f"{when(s.taken)}{reason}  {first[:_PREVIEW]}".replace("&", "&&"))
        action.setCheckable(True)
        action.setChecked(s is self.current)
        action.triggered.connect(lambda: self.view_requested.emit(s))
        return action

    # ------------------------------------------------------------------ formats

    def html(self, s: Snapshot) -> str:
        return f"<html><body><p><b>{header(self.project, s)}</b></p>{self._html_of(s.screen)}</body></html>"

    def copy(self, s: Snapshot) -> None:
        """With colours; programs that know no HTML get the text."""
        data = QMimeData()
        data.setText(as_text(self.project, s))
        data.setHtml(self.html(s))
        QGuiApplication.clipboard().setMimeData(data)

    def copy_shown(self) -> None:
        if self.current:
            self.copy(self.current)
            self.info.emit("Snapshot copied to the clipboard")

    def _save(self) -> None:
        if not self.current:
            return
        name = file_name(self.project, self.current.taken, ".txt")
        path, chosen = QFileDialog.getSaveFileName(self.parentWidget(), "Save Snapshot As", name, _FILTERS)
        if path:
            suffix = ".html" if "html" in chosen.lower() else ".txt"
            self.save_to(Path(path) if Path(path).suffix else Path(path + suffix), self.current)

    def save_to(self, path: Path, s: Snapshot) -> None:
        """HTML for .html and .htm, otherwise text."""
        html = path.suffix.lower() in (".html", ".htm")
        content = self.html(s) if html else as_text(self.project, s)
        try:
            path.write_text(content, encoding="utf-8", newline="\n")
        except OSError as e:
            self.error.emit(f"The snapshot could not be saved: {e}")
            return
        self.info.emit(f"Saved {path}")

    def delete_shown(self) -> None:
        if self.current and self.ask("Delete the shown snapshot? This can't be undone."):
            self.store.delete([self.current])
            self.deleted.emit()

    def delete_all(self) -> None:
        snapshots = list(self.store.snapshots)
        if snapshots and self.ask(f"Delete all {len(snapshots)} snapshots? This can't be undone."):
            self.store.delete(snapshots)
            if self.current:
                self.deleted.emit()
