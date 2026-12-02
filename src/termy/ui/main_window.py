from __future__ import annotations

import contextlib
import re
import shutil
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import PLACEHOLDER, Catalog, Command
from termy.core.files import home
from termy.core.history import History
from termy.core.project import LINE_ENDINGS, Project, ProjectError, ProjectFile, load
from termy.core.recording import RecordingError, load_recording
from termy.term.screen import Screen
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
from termy.ui.terminal_widget import TerminalWidget

_FILTER = "termy projects (*.termy)"
_RECORDING_FILTER = "termy recordings (*.termyrec)"
_RECENT_COMMANDS = 8
# Sent without line ending. No shortcuts: Ctrl+C has to stay "copy" (spec §5.4).
_CONTROL_CHARACTERS = [
    ("\x03", "Ctrl+C (ETX)"),
    ("\x04", "Ctrl+D (EOT)"),
    ("\x1a", "Ctrl+Z (SUB)"),
    ("\x1b", "Esc"),
    ("\x13", "Ctrl+S (XOFF)"),
    ("\x11", "Ctrl+Q (XON)"),
]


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
        self._shortcuts: list[QShortcut] = []

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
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
        browser_dock = self._dock("Commands", "commands", self.browser)
        browser_dock.hide()
        self._build_menus(browser_dock)

        self._hovered = self._last_hovered = (0, 0)
        self._appearance = self.settings.appearance
        self.terminal.hovered.connect(self._on_hovered)
        self.controller.screen_changed.connect(self.terminal.schedule_update)
        self.controller.state_changed.connect(self._on_state)
        self.controller.error.connect(self.command_panel.show_error)
        self.controller.recording_changed.connect(self._show_recording)
        self.terminal.cleared.connect(lambda: self.controller.note("clear"))
        self.terminal.resized.connect(lambda cols, rows: self.controller.note("resize", cols=cols, rows=rows))
        self.command_panel.submitted.connect(self._on_submitted)
        self.command_panel.input.clear_terminal.connect(self.terminal.clear_terminal)
        self.command_panel.add_requested.connect(self._add_to_catalog)
        self.terminal.focus_input.connect(self.command_panel.input.setFocus)
        self.browser.loaded.connect(self.command_panel.load)
        self.browser.send_requested.connect(self._send_at_once)
        QApplication.instance().focusChanged.connect(self._update_hint)  # type: ignore[union-attr]
        self._apply_appearance(self.settings.appearance)
        self._show_project()
        self._on_state(State.DISCONNECTED)
        self.command_panel.input.setFocus()
        self._update_hint()
        self._show_recording()
        if problem:
            self.command_panel.show_error(problem)
        self.resize(1150, 620)
        geometry, state = self.settings.window()
        self.restoreGeometry(geometry)
        self.restoreState(state)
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
        for widget in (
            self._connection_summary,
            self.can_status,
            self._hint,
            self._recording_label,
            self._position_label,
        ):
            widget.setContentsMargins(2, 0, 8, 0)  # room before the separator of the status bar

    def _dock(self, title: str, name: str, widget: QWidget) -> QDockWidget:
        dock = QDockWidget(title)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        return dock

    def _build_menus(self, browser_dock: QDockWidget) -> None:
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
        self._action(file, "Se&ttings…", self._edit_settings)
        file.addSeparator()
        self._action(file, "E&xit", self.close)

        commands = bar.addMenu("&Commands")
        self._action(commands, "&Manage Commands…", self._manage_commands)
        sidebar = browser_dock.toggleViewAction()
        sidebar.setText("Command &Sidebar")
        commands.addAction(sidebar)
        control = commands.addMenu("Send &Control Character")
        for code, text in _CONTROL_CHARACTERS:
            self._action(control, text, lambda code=code: self.controller.send(code, echo=False))

        recording = bar.addMenu("&Recording")
        self._start_action = self._action(recording, "&Start", self.start_recording)
        self._pause_action = self._action(recording, "&Pause", self._toggle_pause)
        self._stop_action = self._action(recording, "S&top", self.stop_recording)
        self._snapshot_action = self._action(recording, "Take S&napshot", self.controller.take_snapshot)
        recording.addSeparator()
        self._save_recording_action = self._action(recording, "Save Recording &As…", self._save_recording)
        self._action(recording, "&Open Recording…", self._open_recording)

        view = bar.addMenu("&View")
        self._action(view, "Go to &Input", self.command_panel.input.setFocus, Qt.Key.Key_F6)
        self._action(view, "&Clear Terminal\tCtrl+L", self.terminal.clear_terminal)
        view.addSeparator()
        self._cursor_action = self._action(view, "Show C&ursor", self._toggle_cursor)
        self._cursor_action.setCheckable(True)
        self._position_actions = self._shown_menu(view.addMenu("&Row and Column"), "position")
        self._time_actions = self._shown_menu(view.addMenu("Command &Times"), "times")
        view.addSeparator()
        view.addAction(sidebar)

        help_menu = bar.addMenu("&Help")
        self._action(help_menu, "&Keyboard Shortcuts", lambda: show_overview(self), Qt.Key.Key_F1)
        self._action(help_menu, "&Unsupported Sequences…", self._show_unsupported)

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
        self.connection.set_identifiers(self.settings.identifiers("tx"), self.settings.identifiers("rx"))
        self.connection.select(project.transport)
        self._show_bus()
        history = History(home() / "history" / f"{project.id}.json")
        self.command_panel.set_project(lambda: self.project.commands, history)
        self._show_commands()

    def _show_commands(self) -> None:
        """The catalog has changed."""
        self.browser.set_source(lambda: self.project.commands)
        self._show_recent_commands()
        for shortcut in self._shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._shortcuts = []
        used: set[str] = set()
        for command in self.project.commands:
            if not command.shortcut or shortcut_problem(command.shortcut, used):
                continue
            sequence = QKeySequence(command.shortcut)
            used.add(sequence.toString())
            shortcut = QShortcut(sequence, self)
            shortcut.setAutoRepeat(False)  # holding the keys must not send again and again
            shortcut.activated.connect(lambda text=command.command: self._on_shortcut(text))
            self._shortcuts.append(shortcut)

    def _show_recent_commands(self) -> None:
        self.browser.set_recent(self.command_panel.input.history.search("")[:_RECENT_COMMANDS])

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
        self._snapshot_action.setEnabled(recorder is not None and not recorder.paused)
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
        bar.mark_stored(project.can)

    def _on_state(self, state: State) -> None:
        name = f"{self.connection.kind.upper()}: "
        self._connection_summary.setText(
            {
                State.DISCONNECTED: "○ Not connected",
                State.CONNECTING: f"◌ {name}connecting to {self.connection.target}",
                State.CONNECTED: f"● {name}connected to {self.connection.target}",
            }[state]
        )
        # The bus needs the space; F1 shows the shortcuts.
        self._hint.setVisible(state is not State.CONNECTED or self.connection.kind != CAN)
        self.connection.set_state(state)
        self.controller.note("link", state=state.name.lower(), to=self.connection.target)
        if state is State.DISCONNECTED and self.connection.kind == CAN:
            self.connection.refresh()  # an adapter may be gone or have another channel name now

    def _on_submitted(self, command: str) -> None:
        if self.controller.send(command + LINE_ENDINGS[self.project.line_ending]):
            self.command_panel.accepted(command)
            self._show_recent_commands()

    def _on_shortcut(self, command: str) -> None:
        if self._appearance.shortcut_sends:
            self._send_at_once(command)
        else:
            self.command_panel.load(command)

    def _send_at_once(self, command: str) -> None:
        """What is being typed stays. A command with placeholders has to be filled in first.

        The recently used commands keep their order: they must not move under the mouse.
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
