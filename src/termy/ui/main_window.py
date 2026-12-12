from __future__ import annotations

import re
import shutil
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QFont, QKeySequence, QMouseEvent, QShortcut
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
    QStyle,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import PLACEHOLDER, Catalog, Command
from termy.core.files import home
from termy.core.history import History
from termy.core.project import LINE_ENDINGS, Project, ProjectError, ProjectFile, load
from termy.core.recording import RecordingError, load_recording
from termy.core.scripts import Script
from termy.core.snapshots import Snapshot, SnapshotStore
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot, load_snapshot
from termy.transport.base import State
from termy.transport.can import CanTransport
from termy.transport.pcan import PcanChannel
from termy.transport.tcp import TcpTransport
from termy.ui.can_status import CanStatus
from termy.ui.command_buttons import CommandButtons
from termy.ui.command_manager import CommandManager
from termy.ui.command_panel import CommandPanel
from termy.ui.connection_dialog import (
    CAN,
    TCP,
    ConnectionDialog,
    connected_adapter,
    identifier_entry,
    kind_of,
    target_of,
)
from termy.ui.controller import Controller
from termy.ui.dialogs import ProjectDialog, SettingsDialog, SizeDialog, TextDialog
from termy.ui.fonts import monospaced
from termy.ui.player import PlaybackBar, Player, format_time
from termy.ui.script_manager import ScriptManager
from termy.ui.script_runner import ScriptRunner
from termy.ui.settings import Appearance, Settings
from termy.ui.shortcuts import INPUT_HINT, TERMINAL_HINT, show_overview
from termy.ui.snapshot_menu import SnapshotMenu, when
from termy.ui.terminal_widget import TerminalWidget

_FILTER = "termy projects (*.termy)"
_RECORDING_FILTER = "termy recordings (*.termyrec)"
LIVE, PAUSED, SNAPSHOT = "live", "paused", "snapshot"  # what the terminal shows
_INFO_MS = 4000
_MAX = 16_777_215  # QWIDGETSIZE_MAX
_NARROWEST = 640  # pixels for the menus and the status bar above and below a narrow terminal
_PAUSED_COLOR = "#b06d00"
_WINDOW_STATE = 1  # raised when docks or tool bars are no longer the same; older states are then ignored
_SNAPSHOT_COLOR = "#1f5fa8"


class _Link(QLabel):
    """A field of the status bar that can be clicked."""

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() is Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class MainWindow(QMainWindow):
    def __init__(self, channel: PcanChannel | None = None, project_path: Path | None = None) -> None:
        super().__init__()
        self._channel = channel or PcanChannel(parent=self)
        self.settings = Settings()
        path = project_path or next(iter(self.settings.recent), home() / "default.termy")
        self.file, problem = _open_project(path)
        self._screen = Screen()
        self.controller = Controller(self._screen, parent=self)
        self.runner = ScriptRunner(self._send_script_line, self)
        self.terminal = TerminalWidget(self._screen)
        self.command_panel = CommandPanel()
        self.command_buttons = CommandButtons()
        self.snapshots = SnapshotMenu(self._snapshot_html, self)
        self._shortcuts: list[QShortcut] = []
        self.view = LIVE  # what the terminal shows: the live screen, a frozen copy of it, or a snapshot
        self._shown_snapshot: Snapshot | None = None

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.terminal, 1)  # takes all the room; the command line is as high as it has to be
        layout.addWidget(self.command_panel)
        layout.addWidget(self.command_buttons)
        self.setCentralWidget(central)

        self.playback_bar = PlaybackBar()
        self.playback_bar.closed.connect(self.close_playback)
        self.playback_bar.export_requested.connect(self._export_snapshots)
        self.addToolBar(self.playback_bar)
        self.player: Player | None = None
        self._played = ""  # file name of the recording
        self.last_recording: Path | None = None
        self._build_status_bar()
        self._build_menus()

        self._show_position()
        self._appearance = self.settings.appearance
        self.terminal.hovered.connect(self._on_hovered)
        self.terminal.selection_changed.connect(self._show_selection)
        self.controller.screen_changed.connect(self.terminal.schedule_update)
        self.controller.state_changed.connect(self._on_state)
        self.controller.error.connect(self._on_error)
        self.runner.changed.connect(self._show_script)
        self.runner.finished.connect(lambda name: self.show_info(f"Script {name} has finished"))
        self.controller.recording_changed.connect(self._show_recording)
        self.controller.snapshot_recorded.connect(self._on_recorded_snapshot)
        # First: clearing and resizing are meant for the live screen, also while the display is paused.
        self.terminal.cleared.connect(self.go_live)
        self.terminal.resized.connect(lambda *_: self.go_live())
        self.terminal.cleared.connect(lambda: self._note_change("clear"))
        self.terminal.resized.connect(lambda cols, rows: self._note_change("resize", cols=cols, rows=rows))
        self.command_panel.submitted.connect(self._on_submitted)
        self.command_panel.input.clear_terminal.connect(self.terminal.clear_terminal)
        self.command_panel.add_requested.connect(self._add_to_catalog)
        self.command_panel.send_requested.connect(self._send_at_once)
        self.command_panel.strip.clear_requested.connect(self.clear_history)
        self.terminal.focus_input.connect(self._on_terminal_escape)
        # Buttons and history: one way to send and one way to put into the input (ADR-021).
        self.command_buttons.loaded.connect(self.command_panel.load)
        self.command_buttons.send_requested.connect(self._send_at_once)
        self.snapshots.view_requested.connect(self.show_snapshot)
        self.snapshots.take_requested.connect(self.take_snapshot)
        self.snapshots.info.connect(self.show_info)
        self.snapshots.error.connect(self.command_panel.show_error)
        self.snapshots.deleted.connect(self.go_live)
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
        geometry, state = self.settings.window()
        self.restoreGeometry(geometry)  # only the position counts
        self.setWindowState(
            self.windowState() & ~(Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen)
        )
        self.restoreState(state, _WINDOW_STATE)
        self._set_live(True)  # no playback bar, whatever was saved
        self.command_panel.input.setFocus()
        self._fit_timer = QTimer(self, singleShot=True, interval=0)  # several changes at once count as one
        self._fit_timer.timeout.connect(self.fit)
        self.terminal.fitted.connect(self._fit_timer.start)
        self.command_panel.strip.height_changed.connect(self._fit_timer.start)
        self.command_buttons.changed.connect(self._fit_timer.start)
        self.playback_bar.visibilityChanged.connect(lambda _: self._fit_timer.start())
        self.playback_bar.topLevelChanged.connect(lambda _: self._fit_timer.start())
        self.fit()

    def fit(self) -> None:
        """The window is exactly as large as its content: the grid, the rows of the history, the buttons and
        the bars that are shown (ADR-032). If that is too large for the screen of the PC, the user sizes it.
        """
        width = max(self.terminal.minimumWidth(), _NARROWEST)
        self.command_buttons.fit(width)
        for part in (self.centralWidget(), self):
            if part and (layout := part.layout()):
                layout.activate()
        size = QSize(width, self.minimumSizeHint().height())
        available = self.screen().availableGeometry()
        frame = self.frameGeometry().size() - self.size()
        room = available.size() - frame.expandedTo(
            QSize(0, self.style().pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight))
        )
        if self.terminal.complete and size.width() <= room.width() and size.height() <= room.height():
            self.setFixedSize(size)
            self.statusBar().setSizeGripEnabled(False)
        else:
            self.statusBar().setSizeGripEnabled(True)
            self.setMinimumSize(0, 0)
            self.setMaximumSize(_MAX, _MAX)
            self.resize(size.boundedTo(room))
        # What was added must not be beyond the edge of the screen.
        frame_now = self.frameGeometry()
        x = max(available.left(), min(frame_now.left(), available.right() + 1 - frame_now.width()))
        y = max(available.top(), min(frame_now.top(), available.bottom() + 1 - frame_now.height()))
        if (x, y) != (frame_now.left(), frame_now.top()):
            self.move(x, y)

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
        # Instead of the hint: a paused display or a snapshot. Not above the terminal, which would make the
        # window higher (user, 2026-12-12).
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        self._banner_text = QLabel()
        self.banner_button = QPushButton()
        self.banner_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.banner_button.clicked.connect(self.go_live)
        banner = QHBoxLayout(self.banner)
        banner.setContentsMargins(6, 0, 0, 0)
        banner.addWidget(self._banner_text)
        banner.addWidget(self.banner_button)
        self.banner.hide()
        self.statusBar().addPermanentWidget(self.banner)
        self._script_label = QLabel()
        self.statusBar().addPermanentWidget(self._script_label)
        self.stop_script_button = QPushButton("Stop Script")
        self.stop_script_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.stop_script_button.clicked.connect(self.stop_script)
        self.statusBar().addPermanentWidget(self.stop_script_button)
        self._recording_label = QLabel()
        self.statusBar().addPermanentWidget(self._recording_label)
        self._selection_label = QLabel()
        self.statusBar().addPermanentWidget(self._selection_label)
        # Right of everything that comes and goes, and with a fixed width: they never move (user, 2026-12-12).
        self._position_label = QLabel()
        self.statusBar().addPermanentWidget(self._position_label)
        self._size_label = _Link()
        self._size_label.setToolTip("Columns and rows of the terminal. Click to change them.")
        self._size_label.clicked.connect(self._edit_size)
        self.statusBar().addPermanentWidget(self._size_label)
        for widget in (
            self._connection_summary,
            self.can_status,
            self._hint,
            self._script_label,
            self._recording_label,
            self._position_label,
            self._selection_label,
            self._size_label,
        ):
            widget.setContentsMargins(2, 0, 8, 0)  # room before the separator of the status bar

    def _build_menus(self) -> None:
        """F1 to F12 belong to the commands; termy uses two with Ctrl (ADR-024, ADR-027)."""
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

        connection = bar.addMenu("&Connection")
        self.connect_action = self._action(connection, "&Connect", self.connect_device)
        self.connect_action.setShortcut(QKeySequence("Ctrl+F3"))
        self.disconnect_action = self._action(connection, "&Disconnect", self.controller.disconnect_from)
        self.disconnect_action.setShortcut(QKeySequence("Ctrl+F4"))
        connection.addSeparator()
        self.connection_settings_action = self._action(connection, "&Settings…", self.edit_connection)

        view = bar.addMenu("&View")
        self._action(view, "Go to &Input", self.command_panel.input.setFocus)
        view.addSeparator()
        self._pause_display_action = self._action(
            view, "&Pause Display", self.toggle_pause_display, Qt.Key.Key_Pause
        )
        self._pause_display_action.setCheckable(True)
        view.addSeparator()
        self._cursor_action = self._action(view, "Show C&ursor", self._toggle_cursor)
        self._cursor_action.setCheckable(True)
        view.addSeparator()
        self._action(view, "Se&ttings…", self._edit_settings)

        self._script_menu = bar.addMenu("&Scripts")
        self._stop_script_action = self._action(self._script_menu, "S&top Script", self.stop_script)
        self._script_separator = self._script_menu.insertSeparator(self._stop_script_action)
        self.script_actions: list[QAction] = []

        bar.addMenu(self.snapshots)

        configuration = bar.addMenu("C&onfiguration")
        self._action(configuration, "&Commands…", self._manage_commands)
        self._action(configuration, "&Scripts…", self._manage_scripts)

        tools = bar.addMenu("&Tools")
        self._start_action = self._action(tools, "&Start Recording", self.start_recording)
        self._pause_action = self._action(tools, "&Pause Recording", self._toggle_pause)
        self._stop_action = self._action(tools, "S&top Recording", self.stop_recording)
        self._save_recording_action = self._action(tools, "Save Recording &As…", self._save_recording)
        self._action(tools, "&Open Recording…", self._open_recording)
        tools.addSeparator()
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
        self._show_title()
        self._screen.set_scrollback(config.scrollback)
        if (config.cols, config.rows) != (self._screen.cols, self._screen.rows):
            self.terminal.resize_screen(config.cols, config.rows)
        self.controller.configure(config.encoding, project.local_echo)
        self._show_connection()
        history = History(home() / "history" / f"{project.id}.json")
        self.command_panel.set_project(lambda: self.project.commands, history)
        # Per project, like the history; folder and file names: core/snapshots.py.
        store = SnapshotStore(home() / "snapshots" / project.id)
        self.snapshots.set_store(store, project.name)
        self._show_commands()
        self._show_scripts()

    def _show_title(self, recording: str = "") -> None:
        played = f"▶ {recording} – " if recording else ""
        self.setWindowTitle(f"{played}{self.file.path.name} – {self.file.path.parent} – termy")

    def _show_commands(self) -> None:
        """The catalog has changed. Shortcuts that can't be used are reported, not dropped silently."""
        self.command_buttons.set_commands(self.project.commands)
        for shortcut in self._shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._shortcuts = []
        for key, command in self.project.commands.keys:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setAutoRepeat(False)  # holding the key must not send again and again
            shortcut.setEnabled(self.player is None)
            use = self._send_at_once if command.key_sends else self.command_panel.load
            shortcut.activated.connect(lambda use=use, text=command.command: use(text))
            self._shortcuts.append(shortcut)

    def _save_project(self) -> bool:
        try:
            self.file.save()
        except ProjectError as e:
            self.command_panel.show_error(str(e))
            return False
        self.settings.add_recent(self.file.path)
        return True

    def save_project(self) -> None:
        if self._save_project():
            self.show_info(f"Saved {self.file.path}")

    def show_info(self, text: str) -> None:
        """For a moment in the status bar, in place of the connection; errors are in the history (ADR-031)."""
        self.statusBar().showMessage(text, _INFO_MS)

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

    def _edit_size(self) -> None:
        if self.view == SNAPSHOT or self.player is not None:
            self.show_info("This is the size of what is shown now. The live screen has its own.")
            return
        dialog = SizeDialog(self._screen.cols, self._screen.rows, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_size(dialog.cols.value(), dialog.rows.value())

    def set_size(self, cols: int, rows: int) -> None:
        self.project.terminal = replace(self.project.terminal, cols=cols, rows=rows)
        self._save_project()
        self.terminal.resize_screen(cols, rows)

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
            self.show_info(f"Added to the catalog: {text}")
        self._show_commands()

    # ------------------------------------------------------------------ recording

    def start_recording(self) -> None:
        if self.controller.recorder or self.player:
            return
        name = f"{_file_name(self.project.name)}-{datetime.now():%Y%m%d-%H%M%S-%f}.termyrec"
        path = home() / "recordings" / name
        header = {
            "project": {"id": self.project.id, "name": self.project.name},
            "transport": f"{kind_of(self.project)} {target_of(self.project)}",
            "terminal": {"cols": self._screen.cols, "rows": self._screen.rows},
        }
        if self.controller.start_recording(path, header, self.project.snapshots):
            self.last_recording = path

    def _note_change(self, kind: str, **fields: Any) -> None:
        """A change of the live screen by the user; one of a playback's screen is not recorded."""
        if self.player is None:
            self.controller.note(kind, **fields)

    def _toggle_pause(self) -> None:
        if recorder := self.controller.recorder:
            if recorder.paused:
                self.controller.resume_recording()
            else:
                self.controller.pause_recording()

    def stop_recording(self) -> None:
        if self.controller.recorder:
            self.controller.stop_recording()
            self.show_info(f"Recorded to {self.last_recording}")

    def _show_recording(self) -> None:
        recorder = self.controller.recorder
        for action in (self._pause_action, self._stop_action):
            action.setEnabled(recorder is not None)
        self.snapshots.take_action.setEnabled(self.view != SNAPSHOT)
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
        self.show_info(f"Saved as {path}")

    # ------------------------------------------------------------------ playback

    def _open_recording(self) -> None:
        folder = str(home() / "recordings")
        path, _ = QFileDialog.getOpenFileName(self, "Open Recording", folder, _RECORDING_FILTER)
        if path:
            self.open_recording(Path(path))

    def open_recording(self, path: Path) -> None:
        """The connection and a running recording go on underneath (ADR-036).

        The user can't send anything meanwhile: the screen is not that of the device.
        """
        try:
            recording = load_recording(path)
        except RecordingError as e:
            self.command_panel.show_error(str(e))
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
        self._played = path.name
        self._show_title(path.name)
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
        self._show_title()
        self.command_panel.input.setFocus()

    def _set_live(self, live: bool) -> None:
        """During a playback the user can't connect or send. A connection and a running script go on."""
        self.command_panel.setEnabled(live)
        self.command_buttons.setEnabled(live)
        for shortcut in self._shortcuts:
            shortcut.setEnabled(live)
        self._show_connection()
        self._show_script()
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
            LIVE: ("", "", "", ""),
            PAUSED: (
                _PAUSED_COLOR,
                "⏸ Paused",
                "Data keeps arriving and is recorded; it is shown after resuming.\nKey: Pause",
                "Resume",
            ),
            SNAPSHOT: (
                _SNAPSHOT_COLOR,
                "",
                "The device's output goes on underneath.\nKey: Esc",
                "Back to Live",
            ),
        }
        color, text, tip, button = looks[self.view]
        shown = self._shown_snapshot if self.view == SNAPSHOT else None
        if shown:
            text = f"📷 Snapshot {when(shown.taken)}, {shown.reason}"
        self.snapshots.show_current(shown)
        self.banner.setVisible(self.view != LIVE)
        self.banner.setStyleSheet(f"#banner {{ background: {color}; }} QLabel {{ color: white; }}")
        if shown and shown.source:
            tip = f"{shown.source}\n{tip}"
        self.banner.setToolTip(f"{text}\n{tip}" if text else "")  # a small window cuts the text off
        self._banner_text.setText(text)
        self.banner_button.setText(button)
        self._pause_display_action.setChecked(self.view == PAUSED)
        self._show_recording()

    def _on_terminal_escape(self) -> None:
        if self.view == SNAPSHOT:
            self.go_live()
        self.command_panel.input.setFocus()

    def take_snapshot(self) -> None:
        """Of the screen as it is shown, also without a recording (user, 2026-12-03). Into the menu and the
        clipboard; into the recording as well, if one is running and the live screen is shown."""
        if self.view == SNAPSHOT:
            return
        recorded, source = False, ""
        if self.player:
            source = f"{self._played} at {format_time(self.player.time, True)}"
        else:
            recorded = self.controller.recording_now and self.view == LIVE
            self.controller.take_snapshot()
        taken = datetime.now().astimezone()
        snapshot = Snapshot(taken, "manual", dump_snapshot(self.terminal.model), recorded, source=source)
        self.snapshots.store.add(snapshot)
        self.snapshots.copy(snapshot)
        self.show_info(f"Snapshot {when(taken)} taken and copied to the clipboard")

    def _on_recorded_snapshot(self, why: str, screen: dict[str, Any]) -> None:
        """Automatic snapshots of a recording."""
        if why != "manual":
            self.snapshots.store.add(Snapshot(datetime.now().astimezone(), why, screen, True))

    def _snapshot_html(self, data: dict[str, Any]) -> str:
        screen = Screen()
        try:
            load_snapshot(screen, data)
        except (LookupError, TypeError, ValueError, AttributeError):
            return "<p>(damaged)</p>"
        return self.terminal.screen_html(screen)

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
        self.terminal.set_colors(a.foreground, a.background)
        self.terminal.set_cursor_shown(bool(a.show_cursor))
        self._cursor_action.setChecked(bool(a.show_cursor))
        self.command_panel.strip.set_rows(a.history_rows, self.command_panel.input.history.entries)

    def _change_appearance(self, **changes: object) -> None:
        self.settings.appearance = replace(self.settings.appearance, **changes)  # type: ignore[arg-type]
        self._apply_appearance(self.settings.appearance)

    def _toggle_cursor(self) -> None:
        self._change_appearance(show_cursor=int(self._cursor_action.isChecked()))

    def _on_hovered(self, row: int, column: int) -> None:
        if row:  # the last ones stay when the mouse leaves the grid
            self._show_position(row, column)

    def _show_position(self, row: int = 0, column: int = 0) -> None:
        self._position_label.setText(f"Row {row or '–'}, Col {column or '–'}")

    def _show_selection(self) -> None:
        """Like an editor: how much is selected, and the size of the shown screen."""
        count = self.terminal.selected_count
        self._selection_label.setText(f"{count} selected" if count else "")
        self._selection_label.setVisible(bool(count))
        model = self.terminal.model
        self._size_label.setText(f"{model.cols} \N{MULTIPLICATION SIGN} {model.rows}")
        label = self._position_label
        widest = "Row {}, Col {}".format(*("8" * len(str(n)) for n in (model.rows, model.cols)))
        margins = label.contentsMargins()
        width = label.fontMetrics().horizontalAdvance(widest) + margins.left() + margins.right()
        label.setFixedWidth(width + 2)

    def unsupported_text(self) -> str:
        counts = self._screen.unsupported.most_common()
        if not counts:
            return "The device has sent no sequence that termy does not support."
        return "\n".join(f"{count:6} x  {sequence}" for sequence, count in counts)

    def _show_unsupported(self) -> None:
        TextDialog("Unsupported Sequences", self.unsupported_text(), self).exec()

    def _update_hint(self) -> None:
        self._hint.setText(TERMINAL_HINT if self.terminal.hasFocus() else INPUT_HINT)

    # ------------------------------------------------------------------ scripts

    def _show_scripts(self) -> None:
        """The scripts of the project have changed."""
        for action in self.script_actions:
            self._script_menu.removeAction(action)
            action.deleteLater()
        self.script_actions = []
        for script in self.project.scripts:
            action = QAction("▶ " + script.name.replace("&", "&&"), self._script_menu)
            action.triggered.connect(lambda _=False, script=script: self.run_script(script))
            self._script_menu.insertAction(self._script_separator, action)
            self.script_actions.append(action)
        self._show_script()

    def run_script(self, script: Script) -> None:
        try:
            lines = script.lines(self.project.commands)
        except ValueError as e:
            self.command_panel.show_error(f"{e}. Nothing was sent.")
            return
        self.runner.start(script, lines)

    def stop_script(self) -> None:
        if self.runner.script:
            progress = self.runner.progress
            self.runner.stop()
            self.show_info(f"Script stopped ({progress})")

    def _show_script(self) -> None:
        running = self.runner.script is not None
        possible = self.player is None and self.controller.state is State.CONNECTED and not running
        for action in self.script_actions:
            action.setEnabled(possible)
        self._stop_script_action.setEnabled(running)
        self._script_label.setText(f"▶ {self.runner.progress}" if running else "")
        for widget in (self._script_label, self.stop_script_button):
            widget.setVisible(running)

    def _manage_scripts(self) -> None:
        title = f"Scripts of {self.project.name}"
        manager = ScriptManager(title, self.project.scripts, self.project.commands, self)
        if manager.exec() == QDialog.DialogCode.Accepted:
            self.set_scripts(manager.scripts)

    def set_scripts(self, scripts: list[Script]) -> None:
        """A script that is running goes on as it was started."""
        self.project.scripts = scripts
        self._save_project()
        self._show_scripts()

    def _on_error(self, text: str) -> None:
        """What follows in a script may depend on what failed, so any error ends it."""
        if self.runner.script:
            text += f" The script was stopped ({self.runner.progress})."
            self.runner.stop()
        self.command_panel.show_error(text)

    # ------------------------------------------------------------------ connection

    def connection_dialog(self) -> ConnectionDialog:
        used = self.settings.identifiers("tx"), self.settings.identifiers("rx")
        return ConnectionDialog(self.project, self.file.loaded_can, *used, self)

    def edit_connection(self) -> None:
        dialog = self.connection_dialog()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_connection(dialog)

    def set_connection(self, dialog: ConnectionDialog) -> None:
        dialog.apply_to(self.project)
        self._save_project()
        self._show_connection()
        if dialog.connect_after:
            self.connect_device()

    def connect_device(self) -> None:
        if self.controller.state is not State.DISCONNECTED or self.player:
            return
        if self.file.problems:
            self.command_panel.show_error(
                "Not connected. Correct the project file first: " + self.file.problems[0]
            )
            return
        project = self.project
        if kind_of(project) == TCP:
            self._connect_to(TcpTransport(project.tcp))
            return
        if not project.can.net and not project.can.channel:
            self.edit_connection()  # nothing was ever chosen
            return
        if not project.can.net:
            adapter = connected_adapter(project.can)
            if adapter is None:
                self.command_panel.show_error(
                    f"Not connected: the adapter of the project ({project.can.channel}) was not found. "
                    "Plug it in, or choose another one in Connection > Settings."
                )
                return
            if (adapter.channel, adapter.device_id) != (project.can.channel, project.can.device_id):
                project.can = replace(project.can, channel=adapter.channel, device_id=adapter.device_id)
                self._save_project()
        can = project.can
        self.settings.add_identifier("tx", identifier_entry(can.tx_id, can.tx_extended))
        self.settings.add_identifier("rx", identifier_entry(can.rx_id, can.rx_extended))
        self.can_status.set_config(can)
        self._connect_to(CanTransport(can, self._channel))

    def _connect_to(self, transport: TcpTransport | CanTransport) -> None:
        self.controller.connect_to(transport)
        self.command_panel.input.setFocus()

    def connect_at_start(self) -> None:
        """One try, if that is set and the loaded project says to what. A new one doesn't."""
        if not self._appearance.connect_at_start or not self.file.path.exists():
            return
        can = self.project.can
        if kind_of(self.project) == CAN and not can.net and not can.channel:
            return
        self.connect_device()

    def _show_connection(self) -> None:
        """What the project connects to, and what can be done now."""
        self.statusBar().clearMessage()  # it hides what is shown now
        state, kind, target = self.controller.state, kind_of(self.project), target_of(self.project)
        name = f"{kind.upper()}: "
        self._connection_summary.setText(
            {
                State.DISCONNECTED: f"○ Not connected ({name}{target})",
                State.CONNECTING: f"◌ {name}connecting to {target}",
                State.CONNECTED: f"● {name}connected to {target}",
            }[state]
        )
        # The bus needs the space; Help > Keyboard Shortcuts shows them.
        self._hint.setVisible(state is not State.CONNECTED or kind != CAN)
        self.can_status.setVisible(kind == CAN)
        idle = state is State.DISCONNECTED and self.player is None
        self.connect_action.setEnabled(idle)
        # Nothing can be changed while there is a connection, so that there is only ever one.
        self.connection_settings_action.setEnabled(idle)
        self.disconnect_action.setEnabled(state is not State.DISCONNECTED)

    def _on_state(self, state: State) -> None:
        if state is State.DISCONNECTED:
            self.runner.stop()
        self._show_connection()
        self._show_script()
        self.controller.note("link", state=state.name.lower(), to=target_of(self.project))

    def _send_line(self, command: str) -> bool:
        return self.controller.send(command + LINE_ENDINGS[self.project.line_ending])

    def _send_script_line(self, command: str) -> bool:
        """Every run goes into the history (user, 2026-12-12)."""
        script = self.runner.script
        if not self._send_line(command):
            return False
        if script:
            self.command_panel.remember(command, script.name)
        return True

    def clear_history(self, scripts_only: bool = False) -> None:
        entries = self.command_panel.input.history.entries
        count = sum(1 for e in entries if e.script) if scripts_only else len(entries)
        what = "commands of scripts" if scripts_only else "commands"
        if not count or self.ask(f"Delete {count} {what} from the history? This can't be undone."):
            self.command_panel.clear_history(scripts_only)

    def _on_submitted(self, command: str) -> None:
        if self._send_line(command):
            self.command_panel.accepted(command)

    def _send_at_once(self, command: str) -> None:
        """From a button, the history or a shortcut. What is being typed stays.

        A command with placeholders has to be filled in first.
        """
        if PLACEHOLDER.search(command):
            self.command_panel.load(command)
            return
        if self._send_line(command):
            self.command_panel.remember(command)
        self.command_panel.input.setFocus()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.close_playback()
        self.stop_recording()
        self.controller.disconnect_from()
        self._channel.close()
        self.command_panel.flush()
        self.settings.save_window(self.saveGeometry(), self.saveState(_WINDOW_STATE))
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
