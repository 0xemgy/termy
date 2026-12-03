from __future__ import annotations

import contextlib
import re
import shutil
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import PLACEHOLDER, Catalog, Command
from termy.core.files import home
from termy.core.history import History
from termy.core.project import LINE_ENDINGS, Project, ProjectError, ProjectFile, load
from termy.core.recording import RecordingError, load_recording
from termy.core.snapshots import Snapshot, SnapshotStore
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot, load_snapshot
from termy.transport.base import State
from termy.transport.can import CanTransport
from termy.transport.pcan import PcanChannel
from termy.transport.tcp import TcpTransport
from termy.ui.can_status import CanStatus
from termy.ui.command_manager import CommandBrowser, CommandManager, shortcut_problem
from termy.ui.command_panel import CommandPanel
from termy.ui.connection_bar import CAN, TCP, ConnectionBar
from termy.ui.controller import Controller
from termy.ui.dialogs import ProjectDialog, SettingsDialog, TextDialog
from termy.ui.fonts import monospaced
from termy.ui.player import PlaybackBar, Player, format_time
from termy.ui.settings import Appearance, Settings
from termy.ui.shortcuts import INPUT_HINT, TERMINAL_HINT, show_overview
from termy.ui.sidebar import Sidebar
from termy.ui.snapshot_panel import SnapshotPanel, when
from termy.ui.terminal_widget import TerminalWidget

_FILTER = "termy projects (*.termy)"
_RECORDING_FILTER = "termy recordings (*.termyrec)"
LIVE, PAUSED, SNAPSHOT = "live", "paused", "snapshot"  # what the terminal shows
_PAUSED_COLOR = "#b06d00"
_SNAPSHOT_COLOR = "#1f5fa8"


class MainWindow(QMainWindow):
    def __init__(self, channel: PcanChannel | None = None, project_path: Path | None = None) -> None:
        super().__init__()
        self._channel = channel or PcanChannel(parent=self)
        self.settings = Settings()
        path = project_path or next(iter(self.settings.recent), home() / "default.termy")
        self.file, problem = _open_project(path)
        self._screen = Screen()
        self.controller = Controller(self._screen, parent=self)
        self.terminal = TerminalWidget(self._screen)
        self.command_panel = CommandPanel()
        self.browser = CommandBrowser()
        self.snapshots = SnapshotPanel(self._snapshot_html)
        self._shortcuts: list[QShortcut] = []
        self.view = LIVE  # what the terminal shows: the live screen, a frozen copy of it, or a snapshot
        self._shown_snapshot: Snapshot | None = None

        self.banner = QFrame()
        self.banner.setObjectName("banner")
        self._banner_text = QLabel()
        self._banner_text.setWordWrap(True)
        self.banner_button = QPushButton()
        self.banner_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.banner_button.clicked.connect(self.go_live)
        banner = QHBoxLayout(self.banner)
        banner.setContentsMargins(8, 3, 4, 3)
        banner.addWidget(self._banner_text, 1)
        banner.addWidget(self.banner_button)
        self.banner.hide()

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.banner)
        layout.addWidget(self.terminal, 1)  # takes all the room; the command line is as high as it has to be
        layout.addWidget(self.command_panel)
        self.setCentralWidget(central)

        self.connection = ConnectionBar()
        self.connection.toggled.connect(self._toggle_connection)
        self.connection.edited.connect(self._store_connection)
        self.connection.transport.currentIndexChanged.connect(self._show_bus)
        self.addToolBar(self.connection)
        self.playback_bar = PlaybackBar()
        self.playback_bar.closed.connect(self.close_playback)
        self.playback_bar.export_requested.connect(self._export_snapshots)
        self.addToolBar(self.playback_bar)
        self.player: Player | None = None
        self.last_recording: Path | None = None
        self._build_status_bar()
        self.sidebar = Sidebar("Commands", "commands", self.browser)
        self.snapshot_sidebar = Sidebar("Snapshots", "snapshots", self.snapshots)
        self.sidebars = (self.sidebar, self.snapshot_sidebar)
        for sidebar in self.sidebars:
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, sidebar)
        # Tabs on the outer edge, written upwards: a minimized group stays narrow (a tab bar below would not).
        self.setTabPosition(Qt.DockWidgetArea.RightDockWidgetArea, QTabWidget.TabPosition.East)
        self.setTabPosition(Qt.DockWidgetArea.LeftDockWidgetArea, QTabWidget.TabPosition.West)
        self.tabifyDockWidget(self.sidebar, self.snapshot_sidebar)
        self.tabifiedDockWidgetActivated.connect(
            lambda dock: dock.set_minimized(False) if isinstance(dock, Sidebar) else None
        )
        self.sidebar.raise_()
        self._build_menus()

        self._hovered = self._last_hovered = (0, 0)
        self._appearance = self.settings.appearance
        self.terminal.hovered.connect(self._on_hovered)
        self.terminal.selection_changed.connect(self._show_selection)
        self.controller.screen_changed.connect(self.terminal.schedule_update)
        self.controller.state_changed.connect(self._on_state)
        self.controller.error.connect(self.command_panel.show_error)
        self.controller.recording_changed.connect(self._show_recording)
        self.controller.snapshot_recorded.connect(self._on_recorded_snapshot)
        # First: clearing and resizing are meant for the live screen, also while the display is paused.
        self.terminal.cleared.connect(self.go_live)
        self.terminal.resized.connect(lambda *_: self.go_live())
        self.terminal.cleared.connect(lambda: self.controller.note("clear"))
        self.terminal.resized.connect(lambda cols, rows: self.controller.note("resize", cols=cols, rows=rows))
        self.command_panel.submitted.connect(self._on_submitted)
        self.command_panel.input.clear_terminal.connect(self.terminal.clear_terminal)
        self.command_panel.add_requested.connect(self._add_to_catalog)
        self.command_panel.send_requested.connect(self._send_at_once)
        self.terminal.focus_input.connect(self._on_terminal_escape)
        # Sidebar and history: one way to send and one way to put into the input (ADR-021).
        self.browser.loaded.connect(self.command_panel.load)
        self.browser.send_requested.connect(self._send_at_once)
        self.browser.manage_requested.connect(self._manage_commands)
        self.snapshots.view_requested.connect(self.show_snapshot)
        self.snapshots.take_requested.connect(self.take_snapshot)
        self.snapshots.info.connect(self.command_panel.show_info)
        self.snapshots.error.connect(self.command_panel.show_error)
        self.snapshots.ask = lambda text: self.ask(text)
        QApplication.instance().focusChanged.connect(self._update_hint)  # type: ignore[union-attr]
        self._apply_appearance(self.settings.appearance)
        self._show_project()
        self._on_state(State.DISCONNECTED)
        self.command_panel.input.setFocus()
        self._update_hint()
        self._show_recording()
        self._show_selection()
        if problem:
            self.command_panel.show_error(problem)
        self.resize(1150, 620)
        geometry, state = self.settings.window()
        self.restoreGeometry(geometry)
        self.restoreState(state)
        for sidebar in self.sidebars:
            minimized, sidebar.width_before = self.settings.sidebar(sidebar.objectName())
            sidebar.set_minimized(minimized)
        self._set_live(True)  # only one of the tool bars, whatever was saved
        self.command_panel.input.setFocus()

    # ------------------------------------------------------------------ building

    def _build_status_bar(self) -> None:
        self._connection_summary = QLabel()
        self.statusBar().addWidget(self._connection_summary)
        self.can_status = CanStatus(self._channel)
        self.can_status.bus_off.connect(self.command_panel.show_error)
        self.statusBar().addWidget(self.can_status)
        self._hint = QLabel()
        self._hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # gives way first
        self._hint.setEnabled(False)
        self.statusBar().addWidget(self._hint, 1)
        self._recording_label = QLabel()
        self.statusBar().addPermanentWidget(self._recording_label)
        self._position_label = QLabel()
        self.statusBar().addPermanentWidget(self._position_label)
        self._selection_label = QLabel()
        self.statusBar().addPermanentWidget(self._selection_label)
        self._size_label = QLabel()
        self._size_label.setToolTip("Columns and rows of the terminal")
        self.statusBar().addPermanentWidget(self._size_label)
        for widget in (
            self._connection_summary,
            self.can_status,
            self._hint,
            self._recording_label,
            self._position_label,
            self._selection_label,
            self._size_label,
        ):
            widget.setContentsMargins(2, 0, 8, 0)  # room before the separator of the status bar

    def _build_menus(self) -> None:
        """termy uses no function key: F1 to F12 belong to the commands (ADR-024)."""
        bar = self.menuBar()
        file = bar.addMenu("&File")
        self._action(file, "&New Project…", self._new_project, QKeySequence.StandardKey.New)
        self._action(file, "&Open Project…", self._open_project, QKeySequence.StandardKey.Open)
        self._recent_menu = file.addMenu("&Recent Projects")
        self._recent_menu.aboutToShow.connect(self._fill_recent)
        self._action(file, "&Save Project", self.save_project, QKeySequence.StandardKey.Save)
        self._action(file, "Save Project &As…", self._save_as)
        file.addSeparator()
        self._action(file, "&Project Settings…", self._edit_project)
        file.addSeparator()
        self._action(file, "E&xit", self.close)

        # The terminal handles its keys itself; the menu only shows them.
        edit = bar.addMenu("&Edit")
        self._action(edit, "&Copy\tCtrl+C", self.terminal.copy)
        self._action(edit, "Copy as &HTML", self.terminal.copy_html)
        self._action(edit, "Select &All\tCtrl+A", self.terminal.select_all)
        self._action(edit, "Clear &Selection", self.terminal.clear_selection)
        edit.addSeparator()
        self._action(edit, "C&lear Terminal\tCtrl+L", self.terminal.clear_terminal)

        view = bar.addMenu("&View")
        sidebar = self.sidebar.toggleViewAction()
        sidebar.setText("Command &Sidebar")
        sidebar.setShortcut(QKeySequence("Ctrl+B"))
        view.addAction(sidebar)
        snapshots = self.snapshot_sidebar.toggleViewAction()
        snapshots.setText("S&napshot Sidebar")
        view.addAction(snapshots)
        self._minimize_action = self._action(view, "&Minimize Sidebars", self._minimize_sidebars)
        self._minimize_action.setCheckable(True)
        for each in self.sidebars:
            each.minimized_changed.connect(lambda minimized, each=each: self._on_minimized(each, minimized))
        self._action(view, "Go to &Input", self.command_panel.input.setFocus)
        view.addSeparator()
        self._pause_display_action = self._action(
            view, "&Pause Display", self.toggle_pause_display, Qt.Key.Key_Pause
        )
        self._pause_display_action.setCheckable(True)
        view.addSeparator()
        self._cursor_action = self._action(view, "Show C&ursor", self._toggle_cursor)
        self._cursor_action.setCheckable(True)
        self._position_actions = self._shown_menu(view.addMenu("&Row and Column"), "position")
        self._time_actions = self._shown_menu(view.addMenu("Command &Times"), "times")
        view.addSeparator()
        self._action(view, "Se&ttings…", self._edit_settings)

        tools = bar.addMenu("&Tools")
        self._start_action = self._action(tools, "&Start Recording", self.start_recording)
        self._pause_action = self._action(tools, "&Pause Recording", self._toggle_pause)
        self._stop_action = self._action(tools, "S&top Recording", self.stop_recording)
        self._save_recording_action = self._action(tools, "Save Recording &As…", self._save_recording)
        self._action(tools, "&Open Recording…", self._open_recording)
        tools.addSeparator()
        self._snapshot_action = self._action(tools, "Take S&napshot", self.take_snapshot)
        tools.addSeparator()
        self._action(tools, "&Manage Commands…", self._manage_commands)
        self._action(tools, "&Unsupported Sequences…", self._show_unsupported)

        help_menu = bar.addMenu("&Help")
        self._action(help_menu, "&Keyboard Shortcuts", lambda: show_overview(self, self.project.commands))

    def _action(
        self,
        menu: QMenu,
        text: str,
        slot: Callable[[], object],
        shortcut: QKeySequence.StandardKey | Qt.Key | None = None,
    ) -> QAction:
        action = QAction(text, menu)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda: slot())
        menu.addAction(action)
        return action

    # ------------------------------------------------------------------ project

    @property
    def project(self) -> Project:
        return self.file.project

    def _show_project(self) -> None:
        self.close_playback()  # what follows is about the live screen
        self.go_live()
        if not self.file.read_only and self.file.path.exists():
            self.settings.add_recent(self.file.path)
        project, config = self.project, self.project.terminal
        self.setWindowTitle(f"{self.file.path.name} – {self.file.path.parent} – termy")
        self._screen.set_scrollback(config.scrollback)
        if (config.cols, config.rows) != (self._screen.cols, self._screen.rows):
            self.terminal.resize_screen(config.cols, config.rows)
        self.controller.configure(config.encoding, project.local_echo)
        self.controller.set_ignore_origin(not config.origin_mode)
        self.connection.show_tcp(project.tcp)
        self.connection.show_can(project.can)
        self._mark_loaded()
        self.connection.set_identifiers(self.settings.identifiers("tx"), self.settings.identifiers("rx"))
        self.connection.select(project.transport)
        self._show_bus()
        history = History(home() / "history" / f"{project.id}.json")
        self.command_panel.set_project(lambda: self.project.commands, history)
        # Per project, like the history; folder and file names: core/snapshots.py.
        store = SnapshotStore(home() / "snapshots" / project.id)
        self.snapshots.set_store(store, project.name, project.snapshots.in_sidebar)
        self._show_commands()

    def _show_commands(self) -> None:
        """The catalog has changed. Shortcuts that can't be used are reported, not dropped silently."""
        self.browser.set_source(lambda: self.project.commands)
        for shortcut in self._shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._shortcuts = []
        used: set[str] = set()
        problems: list[str] = []
        for command in self.project.commands.enabled:
            if not command.shortcut:
                continue
            if problem := shortcut_problem(command.shortcut, used):
                problems.append(f"{command.name}: {problem}")
                continue
            sequence = QKeySequence(command.shortcut)
            used.add(sequence.toString())
            shortcut = QShortcut(sequence, self)
            shortcut.setAutoRepeat(False)  # holding the keys must not send again and again
            shortcut.activated.connect(lambda command=command: self._on_shortcut(command))
            self._shortcuts.append(shortcut)
        if problems:
            self.command_panel.show_error("Shortcuts not used: " + "; ".join(problems))

    def _save_project(self) -> bool:
        try:
            self.file.save()
        except ProjectError as e:
            self.command_panel.show_error(str(e))
            return False
        self.settings.add_recent(self.file.path)
        return True

    def save_project(self) -> None:
        self._store_connection()
        if self._save_project():
            self.command_panel.show_info(f"Saved {self.file.path}")

    def ask(self, text: str) -> bool:
        return QMessageBox.question(self, "termy", text) is QMessageBox.StandardButton.Yes

    def _leave_connection(self) -> bool:
        """Disconnect after asking. False: the user wants to keep the connection."""
        if self.controller.state is State.DISCONNECTED:
            return True
        if not self.ask("This ends the current connection. Continue?"):
            return False
        self.controller.disconnect_from()
        return True

    def _switch(self, file: ProjectFile) -> None:
        self.close_playback()
        self.stop_recording()
        self._store_connection()
        self.file = file
        self.terminal.clear_terminal()  # the screen belongs to another device
        self._show_project()
        if problem := _problem_text(file):
            self.command_panel.show_error(problem)

    def _new_project(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "New Project", "project.termy", _FILTER)
        if path:
            self.new_project(Path(path))

    def new_project(self, path: Path) -> None:
        if not self._leave_connection():
            return
        file = ProjectFile(path, Project(path.stem))
        try:
            file.save()
        except ProjectError as e:
            self.command_panel.show_error(str(e))
            return
        self._switch(file)

    def _open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Project", str(self.file.path.parent), _FILTER)
        if path:
            self.open_project(Path(path))

    def open_project(self, path: Path) -> None:
        """A file that can't be used leaves everything as it is."""
        try:
            file = load(path)
        except ProjectError as e:
            self.command_panel.show_error(str(e))
            return
        if self._leave_connection():
            self._switch(file)

    def _save_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Project As", str(self.file.path), _FILTER)
        if path:
            self.save_as(Path(path))

    def save_as(self, path: Path) -> None:
        old = self.file
        self._store_connection()
        # A project of its own, with its own name and history.
        project = replace(old.project, id=str(uuid.uuid4()), name=path.stem)
        self.file = replace(old, path=path, project=project, keep_backup=False)
        if self._save_project():
            self._show_project()
        else:
            self.file = old

    def _fill_recent(self) -> None:
        self._recent_menu.clear()
        for path in self.settings.recent:
            self._action(self._recent_menu, str(path), lambda path=path: self.open_project(path))

    def _edit_project(self) -> None:
        dialog = ProjectDialog(self.project, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            dialog.apply_to(self.project)
            self._save_project()
            self._show_project()

    # ------------------------------------------------------------------ commands

    def _manage_commands(self) -> None:
        manager = CommandManager(f"Commands of {self.project.name}", self.project.commands, self)
        if manager.exec() == QDialog.DialogCode.Accepted:
            self.set_commands(manager.catalog)

    def set_commands(self, catalog: Catalog) -> None:
        self.project.commands = catalog
        self._save_project()
        self._show_commands()

    def _add_to_catalog(self, text: str) -> None:
        try:
            self.project.commands.add(Command(text))
        except ValueError as e:
            self.command_panel.show_error(str(e))
            return
        if self._save_project():
            self.command_panel.show_info(f"Added to the catalog: {text}")
        self._show_commands()

    # ------------------------------------------------------------------ recording

    def start_recording(self) -> None:
        if self.controller.recorder or self.player:
            return
        name = f"{_file_name(self.project.name)}-{datetime.now():%Y%m%d-%H%M%S-%f}.termyrec"
        path = home() / "recordings" / name
        header = {
            "project": {"id": self.project.id, "name": self.project.name},
            "transport": f"{self.connection.kind} {self.connection.target}",
            "terminal": {"cols": self._screen.cols, "rows": self._screen.rows},
        }
        if self.controller.start_recording(path, header, self.project.snapshots):
            self.last_recording = path

    def _toggle_pause(self) -> None:
        if recorder := self.controller.recorder:
            if recorder.paused:
                self.controller.resume_recording()
            else:
                self.controller.pause_recording()

    def stop_recording(self) -> None:
        if self.controller.recorder:
            self.controller.stop_recording()
            self.command_panel.show_info(f"Recorded to {self.last_recording}")

    def _show_recording(self) -> None:
        recorder = self.controller.recorder
        for action in (self._pause_action, self._stop_action):
            action.setEnabled(recorder is not None)
        can_take = self.player is None and self.view != SNAPSHOT
        self._snapshot_action.setEnabled(can_take)
        self.snapshots.take_button.setEnabled(can_take)
        self._start_action.setEnabled(recorder is None and self.player is None)
        self._save_recording_action.setEnabled(self.last_recording is not None)
        self._pause_action.setText("&Resume" if recorder and recorder.paused else "&Pause")
        if recorder is None:
            self._recording_label.clear()
        else:
            mark = "❚❚" if recorder.paused else '<span style="color:#dc3c3d">●</span>'
            self._recording_label.setText(f"{mark} REC {format_time(recorder.duration)}")

    def _save_recording(self) -> None:
        if self.last_recording:
            path, _ = QFileDialog.getSaveFileName(
                self, "Save Recording As", self.last_recording.name, _RECORDING_FILTER
            )
            if path:
                self.save_recording(Path(path))

    def save_recording(self, path: Path) -> None:
        """Copy the last recording, also while it is still running."""
        if self.last_recording is None:
            return
        try:
            if self.controller.recorder:
                self.controller.recorder.flush()
            shutil.copy2(self.last_recording, path)
        except OSError as e:
            self.command_panel.show_error(f"The recording could not be saved: {e}")
            return
        self.command_panel.show_info(f"Saved as {path}")

    # ------------------------------------------------------------------ playback

    def _open_recording(self) -> None:
        folder = str(home() / "recordings")
        path, _ = QFileDialog.getOpenFileName(self, "Open Recording", folder, _RECORDING_FILTER)
        if path:
            self.open_recording(Path(path))

    def open_recording(self, path: Path) -> None:
        """Nothing can be sent during a playback: the screen is not that of the device."""
        if self.controller.recorder:
            self.command_panel.show_error("Stop the recording before you open another one.")
            return
        try:
            recording = load_recording(path)
        except RecordingError as e:
            self.command_panel.show_error(str(e))
            return
        if not self._leave_connection():
            return
        self.close_playback()
        self.go_live()
        self.player = Player(recording, self)
        self.player.screen_changed.connect(self.terminal.schedule_update)
        self.player.failed.connect(self.command_panel.show_error)
        self.terminal.set_model(self.player.screen)
        self.playback_bar.set_player(self.player)
        self._set_live(False)
        self.player.seek(1)  # the state at the start
        self._connection_summary.setText(f"▶ {path.name}")
        if recording.skipped:
            self.command_panel.show_error(f"{recording.skipped} lines of {path.name} could not be read.")

    def close_playback(self) -> None:
        if self.player is None:
            return
        self.player.pause()
        self.player.deleteLater()
        self.player = None
        self.playback_bar.set_player(None)
        self.terminal.set_model(self._screen)
        self._set_live(True)
        self._on_state(self.controller.state)
        self.command_panel.input.setFocus()

    def _set_live(self, live: bool) -> None:
        """The playback takes the place of the connection."""
        for widget in (self.connection, self.command_panel):
            widget.setEnabled(live)
        self.connection.setVisible(live)
        self.playback_bar.setVisible(not live)
        self._show_recording()

    def _export_snapshots(self) -> None:
        if self.player:
            started = f"-{self.player.started:%Y%m%d-%H%M%S}" if self.player.started else ""
            name = f"{_file_name(self.player.project)}{started}-snapshots.txt"
            path, _ = QFileDialog.getSaveFileName(self, "Export Snapshots", name, "Text (*.txt)")
            if path:
                self.export_snapshots(Path(path))

    def export_snapshots(self, path: Path) -> None:
        if self.player is None:
            return
        try:
            path.write_text(self.player.text(), encoding="utf-8", newline="\n")
        except (OSError, LookupError, TypeError, AttributeError) as e:
            self.command_panel.show_error(f"The snapshots could not be exported: {e}")

    # ------------------------------------------------------------------ display pause and snapshots

    def toggle_pause_display(self) -> None:
        """Pause shows a frozen copy; data keeps arriving, is recorded and goes into the live screen.

        See ADR-023.
        """
        if self.view == LIVE:
            if self.player is None:
                self._show(PAUSED, self._screen.copy())
        else:
            self.go_live()

    def show_snapshot(self, snapshot: Snapshot) -> None:
        """Full size in the terminal; the live screen goes on underneath."""
        if self.player is not None:
            self.command_panel.show_error("Close the playback to look at a snapshot.")
            return
        screen = Screen()
        try:
            load_snapshot(screen, snapshot.screen)
        except (LookupError, TypeError, ValueError, AttributeError) as e:
            self.command_panel.show_error(f"The snapshot is damaged: {e}")
            return
        self._shown_snapshot = snapshot
        self._show(SNAPSHOT, screen)

    def go_live(self) -> None:
        if self.view != LIVE:
            self._show(LIVE, self._screen)

    def _show(self, view: str, screen: Screen) -> None:
        self.view = view
        self.terminal.set_model(screen)
        self._show_view()

    def _show_view(self) -> None:
        looks = {
            LIVE: (self._appearance.margin, "", ""),
            PAUSED: (
                _PAUSED_COLOR,
                "⏸ Display paused. Data keeps arriving and is recorded; it is shown after resuming.",
                "Resume (Pause)",
            ),
            SNAPSHOT: (_SNAPSHOT_COLOR, "", "Back to Live (Esc)"),
        }
        margin, text, button = looks[self.view]
        if self.view == SNAPSHOT and (s := self._shown_snapshot):
            text = f"📷 Snapshot {when(s.taken)}, {s.reason}. The device's output goes on underneath."
        self.terminal.set_colors(self._appearance.foreground, self._appearance.background, margin)
        self.banner.setVisible(self.view != LIVE)
        self.banner.setStyleSheet(f"#banner {{ background: {margin}; }} QLabel {{ color: white; }}")
        self._banner_text.setText(text)
        self.banner_button.setText(button)
        self._pause_display_action.setChecked(self.view == PAUSED)
        self._show_recording()

    def _on_terminal_escape(self) -> None:
        if self.view == SNAPSHOT:
            self.go_live()
        self.command_panel.input.setFocus()

    def take_snapshot(self) -> None:
        """Of the screen as it is shown, also without a recording (user, 2026-12-03). Into the sidebar and the
        clipboard; into the recording as well, if one is running."""
        if self.player is not None or self.view == SNAPSHOT:
            return
        recorded = self.controller.recording_now and self.view == LIVE
        self.controller.take_snapshot()
        taken = datetime.now().astimezone()
        snapshot = Snapshot(taken, "manual", dump_snapshot(self.terminal.model), recorded)
        self.snapshots.add(snapshot)
        self.snapshots.copy([snapshot], html=True)
        self.command_panel.show_info(f"Snapshot {when(taken)} taken and copied to the clipboard")

    def _on_recorded_snapshot(self, why: str, screen: dict[str, Any]) -> None:
        """Automatic snapshots of a recording, unless the project keeps them out of the sidebar."""
        if why != "manual" and self.project.snapshots.in_sidebar:
            self.snapshots.add(Snapshot(datetime.now().astimezone(), why, screen, True), select=False)

    def _snapshot_html(self, data: dict[str, Any]) -> str:
        screen = Screen()
        try:
            load_snapshot(screen, data)
        except (LookupError, TypeError, ValueError, AttributeError):
            return "<p>(damaged)</p>"
        return self.terminal.screen_html(screen)

    def _minimize_sidebars(self) -> None:
        minimized = self._minimize_action.isChecked()
        for sidebar in self.sidebars:
            sidebar.set_minimized(minimized)

    def _on_minimized(self, sidebar: Sidebar, minimized: bool) -> None:
        """Tabbed sidebars share one column, so they are minimized and restored together."""
        for other in self.tabifiedDockWidgets(sidebar):
            if isinstance(other, Sidebar):
                other.set_minimized(minimized)
        self._minimize_action.setChecked(all(s.minimized for s in self.sidebars))

    # ------------------------------------------------------------------ settings

    def _edit_settings(self) -> None:
        dialog = SettingsDialog(self.settings.appearance, monospaced(11), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.settings.appearance = dialog.appearance
            self._apply_appearance(dialog.appearance)

    def _apply_appearance(self, a: Appearance) -> None:
        self._appearance = a
        self.terminal.set_font(
            QFont(a.font_family, a.font_size) if a.font_family else monospaced(a.font_size)
        )
        self.terminal.set_colors(a.foreground, a.background, a.margin)
        self.terminal.set_cursor_style(a.cursor)
        self.terminal.set_cursor_shown(bool(a.show_cursor))
        self._cursor_action.setChecked(bool(a.show_cursor))
        self._position_actions[a.position].setChecked(True)
        self._show_position()
        self.command_panel.strip.set_rows(a.history_rows, self.command_panel.input.history.entries)
        self._time_actions[a.times].setChecked(True)
        self.command_panel.strip.set_times(a.times)
        self._show_view()  # the margin tells a paused display or a snapshot

    def _change_appearance(self, **changes: object) -> None:
        self.settings.appearance = replace(self.settings.appearance, **changes)  # type: ignore[arg-type]
        self._apply_appearance(self.settings.appearance)

    def _toggle_cursor(self) -> None:
        self._change_appearance(show_cursor=int(self._cursor_action.isChecked()))

    def _shown_menu(self, menu: QMenu, setting: str) -> dict[str, QAction]:
        group = QActionGroup(menu)
        actions: dict[str, QAction] = {}
        for name, text in (("off", "&Off"), ("hover", "Under the &Mouse"), ("always", "&Always")):
            action = self._action(menu, text, lambda name=name: self._change_appearance(**{setting: name}))
            action.setCheckable(True)
            group.addAction(action)
            actions[name] = action
        return actions

    def _on_hovered(self, row: int, column: int) -> None:
        self._hovered = (row, column)
        if row:
            self._last_hovered = (row, column)
        self._show_position()

    def _show_position(self) -> None:
        """Row and column under the mouse; "always" keeps the last ones when the mouse leaves the grid."""
        mode = self._appearance.position
        row, column = self._last_hovered if mode == "always" else self._hovered
        text = (
            f"Row {row or '–'}, Col {column or '–'}" if mode == "always" or (mode == "hover" and row) else ""
        )
        self._position_label.setText(text)

    def _show_selection(self) -> None:
        """Like an editor: how much is selected, and the size of the shown screen."""
        count = self.terminal.selected_count
        self._selection_label.setText(f"{count} selected" if count else "")
        self._selection_label.setVisible(bool(count))
        model = self.terminal.model
        self._size_label.setText(f"{model.cols} \N{MULTIPLICATION SIGN} {model.rows}")

    def unsupported_text(self) -> str:
        counts = self._screen.unsupported.most_common()
        if not counts:
            return "The device has sent no sequence that termy does not support."
        return "\n".join(f"{count:6} x  {sequence}" for sequence, count in counts)

    def _show_unsupported(self) -> None:
        TextDialog("Unsupported Sequences", self.unsupported_text(), self).exec()

    def _update_hint(self) -> None:
        self._hint.setText(TERMINAL_HINT if self.terminal.hasFocus() else INPUT_HINT)

    # ------------------------------------------------------------------ connection

    def _toggle_connection(self) -> None:
        if self.controller.state is not State.DISCONNECTED:
            self.controller.disconnect_from()
            return
        if self.file.problems:
            self.command_panel.show_error(
                "Not connected. Correct the project file first: " + self.file.problems[0]
            )
            return
        try:
            transport = self._transport()
        except ValueError as e:
            self.command_panel.show_error(str(e))
            return
        self._store_connection()
        if isinstance(transport, CanTransport):
            for name, text in zip(("tx", "rx"), self.connection.identifiers, strict=True):
                self.settings.add_identifier(name, text)
            self.connection.set_identifiers(self.settings.identifiers("tx"), self.settings.identifiers("rx"))
        self.controller.connect_to(transport)
        self.command_panel.input.setFocus()

    def connect_at_start(self) -> None:
        """One try, if that is set and a project was loaded."""
        if not self._appearance.connect_at_start or not self.file.path.exists():
            return
        if self.connection.connect_button.isEnabled():
            self._toggle_connection()
        else:
            self.command_panel.show_error("Not connected at start: the adapter of the project was not found.")

    def _transport(self) -> TcpTransport | CanTransport:
        bar, project = self.connection, self.project
        if bar.kind == TCP:
            return TcpTransport(bar.tcp(project.tcp))
        config = bar.can(project.can)
        self.can_status.set_config(config)
        return CanTransport(config, self._channel)

    def _show_bus(self) -> None:
        self.can_status.setVisible(self.connection.kind == CAN)

    def _store_connection(self) -> None:
        """What the connection bar shows belongs to the project, also without connecting."""
        bar, project = self.connection, self.project
        before = project.transport, project.tcp, project.can
        project.transport = bar.kind
        with contextlib.suppress(ValueError):  # invalid input is not stored
            project.tcp = bar.tcp(project.tcp)
        with contextlib.suppress(ValueError):
            project.can = bar.can(project.can)
        if (project.transport, project.tcp, project.can) != before:
            self._save_project()
        self._mark_loaded()

    def _mark_loaded(self) -> None:
        """Bold are the identifiers as the project was loaded, not as it was saved since."""
        self.connection.mark_stored(self.file.loaded_can or self.project.can)

    def _on_state(self, state: State) -> None:
        name = f"{self.connection.kind.upper()}: "
        self._connection_summary.setText(
            {
                State.DISCONNECTED: "○ Not connected",
                State.CONNECTING: f"◌ {name}connecting to {self.connection.target}",
                State.CONNECTED: f"● {name}connected to {self.connection.target}",
            }[state]
        )
        # The bus needs the space; Help > Keyboard Shortcuts shows them.
        self._hint.setVisible(state is not State.CONNECTED or self.connection.kind != CAN)
        self.connection.set_state(state)
        self.controller.note("link", state=state.name.lower(), to=self.connection.target)
        if state is State.DISCONNECTED and self.connection.kind == CAN:
            self.connection.refresh()  # an adapter may be gone or have another channel name now

    def _on_submitted(self, command: str) -> None:
        if self.controller.send(command + LINE_ENDINGS[self.project.line_ending]):
            self.command_panel.accepted(command)

    def _on_shortcut(self, command: Command) -> None:
        sends = command.shortcut_sends
        if sends if sends is not None else self._appearance.shortcut_sends:
            self._send_at_once(command.command)
        else:
            self.command_panel.load(command.command)

    def _send_at_once(self, command: str) -> None:
        """From the sidebar, the history or a shortcut. What is being typed stays.

        A command with placeholders has to be filled in first.
        """
        if PLACEHOLDER.search(command):
            self.command_panel.load(command)
            return
        if self.controller.send(command + LINE_ENDINGS[self.project.line_ending]):
            self.command_panel.remember(command)
        self.command_panel.input.setFocus()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.close_playback()
        self.stop_recording()
        self._store_connection()
        self.controller.disconnect_from()
        self._channel.close()
        self.settings.save_window(self.saveGeometry(), self.saveState())
        for sidebar in self.sidebars:
            docked = sidebar.isVisible() and not sidebar.minimized and not sidebar.isFloating()
            width = sidebar.width() if docked else sidebar.width_before
            self.settings.save_sidebar(sidebar.objectName(), sidebar.minimized, width)
        super().closeEvent(event)


def _file_name(project: str) -> str:
    """The name of a project as part of a file name."""
    return re.sub(r"[^\w-]+", "_", project) or "recording"


def _problem_text(file: ProjectFile) -> str:
    return f"{file.path.name}: {'; '.join(file.problems)}" if file.problems else ""


def _open_project(path: Path) -> tuple[ProjectFile, str]:
    """The project and a text about its problems. A file that can't be used is never overwritten."""
    if not path.exists():
        return ProjectFile(path, Project(path.stem)), ""
    try:
        file = load(path)
    except ProjectError as e:
        return ProjectFile(path, Project(path.stem), [str(e)], read_only=True), str(e)
    return file, _problem_text(file)
