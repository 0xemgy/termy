from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import Catalog, Command
from termy.core.files import home
from termy.core.history import History
from termy.core.project import Project, ProjectError, ProjectFile, load
from termy.term.screen import Screen
from termy.transport.base import State
from termy.transport.can import CanTransport
from termy.transport.pcan import PcanChannel
from termy.transport.tcp import TcpTransport
from termy.ui.can_panel import CanPanel
from termy.ui.command_manager import CommandBrowser, CommandManager, shortcut_problem
from termy.ui.command_panel import CommandPanel
from termy.ui.connection_bar import CAN, TCP, ConnectionBar
from termy.ui.controller import Controller
from termy.ui.dialogs import ProjectDialog, SettingsDialog
from termy.ui.fonts import monospaced
from termy.ui.settings import Appearance, Settings
from termy.ui.shortcuts import INPUT_HINT, TERMINAL_HINT, show_overview
from termy.ui.terminal_widget import TerminalWidget

_FILTER = "termy projects (*.termy)"
_RECENT_COMMANDS = 8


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

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.terminal)
        splitter.addWidget(self.command_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)
        self.setCentralWidget(central)

        self.connection = ConnectionBar()
        self.connection.toggled.connect(self._toggle_connection)
        self.addToolBar(self.connection)
        self._build_status_bar()
        self.can_panel = CanPanel(self._channel)
        self.can_panel.summary_changed.connect(self._can_summary.setText)
        can_dock = self._dock("CAN bus", "can_bus", self.can_panel)
        browser_dock = self._dock("Commands", "commands", self.browser)
        browser_dock.hide()
        self._build_menus([can_dock, browser_dock])

        self.controller.screen_changed.connect(self.terminal.schedule_update)
        self.controller.state_changed.connect(self._on_state)
        self.controller.error.connect(self.command_panel.show_error)
        self.command_panel.submitted.connect(self._on_submitted)
        self.command_panel.input.clear_terminal.connect(self.terminal.clear_terminal)
        self.command_panel.add_requested.connect(self._add_to_catalog)
        self.command_panel.line_ending_changed.connect(self._on_line_ending)
        self.terminal.focus_input.connect(self.command_panel.input.setFocus)
        self.browser.loaded.connect(self.command_panel.load)
        QApplication.instance().focusChanged.connect(self._update_hint)  # type: ignore[union-attr]
        self._apply_appearance(self.settings.appearance)
        self._show_project()
        self._on_state(State.DISCONNECTED)
        self.command_panel.input.setFocus()
        self._update_hint()
        if problem:
            self.command_panel.show_error(problem)
        self.resize(1150, 620)
        geometry, state = self.settings.window()
        self.restoreGeometry(geometry)
        self.restoreState(state)

    # ------------------------------------------------------------------ building

    def _build_status_bar(self) -> None:
        self._connection_summary = QLabel()
        self.statusBar().addWidget(self._connection_summary)
        self._hint = QLabel()
        self._hint.setEnabled(False)
        self.statusBar().addWidget(self._hint, 1)
        self._can_summary = QLabel()
        self.statusBar().addPermanentWidget(self._can_summary)

    def _dock(self, title: str, name: str, widget: QWidget) -> QDockWidget:
        dock = QDockWidget(title)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        return dock

    def _build_menus(self, docks: list[QDockWidget]) -> None:
        bar = self.menuBar()
        file = bar.addMenu("&File")
        self._action(file, "&New Project…", self._new_project, QKeySequence.StandardKey.New)
        self._action(file, "&Open Project…", self._open_project, QKeySequence.StandardKey.Open)
        self._recent_menu = file.addMenu("&Recent Projects")
        self._recent_menu.aboutToShow.connect(self._fill_recent)
        self._action(file, "&Save Project", self._save_project, QKeySequence.StandardKey.Save)
        self._action(file, "Save Project &As…", self._save_as)
        file.addSeparator()
        self._action(file, "&Project Settings…", self._edit_project)
        self._action(file, "Se&ttings…", self._edit_settings)
        file.addSeparator()
        self._action(file, "E&xit", self.close)

        commands = bar.addMenu("&Commands")
        self._action(commands, "&Manage Commands…", self._manage_commands)

        view = bar.addMenu("&View")
        self._action(view, "Go to &Input", self.command_panel.input.setFocus, Qt.Key.Key_F6)
        self._action(view, "&Clear Terminal\tCtrl+L", self.terminal.clear_terminal)
        for dock in docks:
            view.addAction(dock.toggleViewAction())

        help_menu = bar.addMenu("&Help")
        self._action(help_menu, "&Keyboard Shortcuts", lambda: show_overview(self), Qt.Key.Key_F1)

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
        if not self.file.read_only and self.file.path.exists():
            self.settings.add_recent(self.file.path)
        project, config = self.project, self.project.terminal
        self.setWindowTitle(f"{project.name} – termy")
        self._screen.set_scrollback(config.scrollback)
        if (config.cols, config.rows) != (self._screen.cols, self._screen.rows):
            self.terminal.resize_screen(config.cols, config.rows)
        self.controller.configure(config.encoding, project.local_echo)
        self.connection.host.setText(project.tcp.host)
        self.connection.port.setValue(project.tcp.port)
        self.connection.show_can(project.can)
        self.connection.select(project.transport)
        history = History(home() / "history" / f"{project.id}.json")
        self.command_panel.set_project(lambda: self.project.commands, history, project.line_ending)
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
            shortcut.activated.connect(lambda text=command.command: self.command_panel.load(text))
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
        # A project of its own, with its own history.
        project = replace(old.project, id=str(uuid.uuid4()))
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

    # ------------------------------------------------------------------ settings

    def _edit_settings(self) -> None:
        dialog = SettingsDialog(self.settings.appearance, monospaced(11), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.settings.appearance = dialog.appearance
            self._apply_appearance(dialog.appearance)

    def _apply_appearance(self, a: Appearance) -> None:
        self.terminal.set_font(
            QFont(a.font_family, a.font_size) if a.font_family else monospaced(a.font_size)
        )
        self.terminal.set_colors(a.foreground, a.background)
        self.terminal.set_cursor_style(a.cursor)
        self.command_panel.strip.set_rows(a.history_rows, self.command_panel.input.history.entries)

    def _on_line_ending(self, name: str) -> None:
        self.project.line_ending = name
        self._save_project()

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
        bar, project = self.connection, self.project
        try:
            transport = self._transport()
        except ValueError as e:
            self.command_panel.show_error(str(e))
            return
        before = project.tcp, project.can, project.transport
        if isinstance(transport, TcpTransport):
            project.tcp = transport.config
        else:
            project.can = transport.config
        project.transport = bar.kind
        if (project.tcp, project.can, project.transport) != before:
            self._save_project()
        self.controller.connect_to(transport)
        self.command_panel.input.setFocus()

    def _transport(self) -> TcpTransport | CanTransport:
        bar, project = self.connection, self.project
        if bar.kind == TCP:
            return TcpTransport(replace(project.tcp, host=bar.host.text().strip(), port=bar.port.value()))
        return CanTransport(bar.can(project.can), self._channel)

    def _on_state(self, state: State) -> None:
        name = f"{self.connection.kind.upper()}: "
        self._connection_summary.setText(
            {
                State.DISCONNECTED: "○ Not connected",
                State.CONNECTING: f"◌ {name}connecting to {self.connection.target}",
                State.CONNECTED: f"● {name}connected to {self.connection.target}",
            }[state]
        )
        self.connection.set_state(state)
        if state is State.DISCONNECTED and self.connection.kind == CAN:
            self.connection.refresh()  # an adapter may be gone or have another channel name now

    def _on_submitted(self, command: str) -> None:
        if self.controller.send(command + self.command_panel.ending):
            self.command_panel.accepted(command)
            self._show_recent_commands()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.controller.disconnect_from()
        self._channel.close()
        self.settings.save_window(self.saveGeometry(), self.saveState())
        super().closeEvent(event)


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
