from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QLabel,
    QMainWindow,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from termy.core.commands import Command
from termy.core.files import home
from termy.core.history import History
from termy.core.project import Project, ProjectError, ProjectFile, load
from termy.term.screen import Screen
from termy.transport.base import State
from termy.transport.pcan import PcanChannel
from termy.transport.tcp import TcpTransport
from termy.ui.can_panel import CanPanel
from termy.ui.command_panel import CommandPanel
from termy.ui.connection_bar import CAN, TCP, ConnectionBar
from termy.ui.controller import SessionController
from termy.ui.shortcuts import INPUT_HINT, TERMINAL_HINT, show_overview
from termy.ui.terminal_widget import TerminalWidget


class MainWindow(QMainWindow):
    def __init__(self, channel: PcanChannel | None = None, project_path: Path | None = None) -> None:
        super().__init__()
        self._channel = channel or PcanChannel(parent=self)
        self.file, problem = _open_project(project_path or home() / "default.termy")
        self.setWindowTitle(f"{self.file.project.name} – termy")
        config = self.file.project.terminal
        self._screen = Screen(config.cols, config.rows, config.scrollback)
        self.controller = SessionController(self._screen, config.encoding, parent=self)
        self.terminal = TerminalWidget(self._screen)
        self.command_panel = CommandPanel()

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
        dock = self._build_can_dock()
        self._build_menus(dock)

        self.controller.screen_changed.connect(self.terminal.schedule_update)
        self.controller.state_changed.connect(self._on_state)
        self._channel.opened.connect(lambda: self._on_state(State.CONNECTED))
        self._channel.closed.connect(self._on_can_closed)
        self.controller.error.connect(self.command_panel.show_error)
        self.command_panel.submitted.connect(self._on_submitted)
        self.command_panel.input.clear_terminal.connect(self.terminal.clear_terminal)
        self.terminal.focus_input.connect(self.command_panel.input.setFocus)
        self.command_panel.add_requested.connect(self._add_to_catalog)
        self.command_panel.line_ending_changed.connect(self._on_line_ending)
        QApplication.instance().focusChanged.connect(self._update_hint)  # type: ignore[union-attr]
        self._load_session()
        self._on_state(State.DISCONNECTED)
        self.command_panel.input.setFocus()
        self._update_hint()
        if problem:
            self.command_panel.show_error(problem)
        self.resize(1150, 620)

    def _build_status_bar(self) -> None:
        self._connection_summary = QLabel()
        self.statusBar().addWidget(self._connection_summary)
        self._hint = QLabel()
        self._hint.setEnabled(False)
        self.statusBar().addWidget(self._hint, 1)
        self._can_summary = QLabel()
        self.statusBar().addPermanentWidget(self._can_summary)

    def _build_can_dock(self) -> QDockWidget:
        self.can_panel = CanPanel(self._channel)
        self.can_panel.summary_changed.connect(self._can_summary.setText)
        dock = QDockWidget("CAN bus")
        dock.setObjectName("can_bus")
        dock.setWidget(self.can_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        return dock

    def _build_menus(self, dock: QDockWidget) -> None:
        view = self.menuBar().addMenu("&View")
        focus = QAction("Go to &Input", self)
        focus.setShortcut(QKeySequence(Qt.Key.Key_F6))
        focus.triggered.connect(self.command_panel.input.setFocus)
        clear = QAction("&Clear Terminal\tCtrl+L", self)
        clear.triggered.connect(self.terminal.clear_terminal)
        view.addActions([focus, clear, dock.toggleViewAction()])
        shortcuts = QAction("&Keyboard Shortcuts", self)
        shortcuts.setShortcut(QKeySequence(Qt.Key.Key_F1))
        shortcuts.triggered.connect(lambda: show_overview(self))
        self.menuBar().addMenu("&Help").addAction(shortcuts)

    def _load_session(self) -> None:
        project, session = self.file.project, self.file.project.active_session
        self.connection.host.setText(session.tcp.host)
        self.connection.port.setValue(session.tcp.port)
        self.connection.select(session.transport)
        history = History(home() / "history" / f"{session.id}.json")
        self.command_panel.set_session(lambda: project.catalog, history, session.line_ending)

    def _save_project(self) -> bool:
        try:
            self.file.save()
        except ProjectError as e:
            self.command_panel.show_error(str(e))
            return False
        return True

    def _add_to_catalog(self, text: str) -> None:
        try:
            self.file.project.commands.add(Command(text))
        except ValueError as e:
            self.command_panel.show_error(str(e))
            return
        if self._save_project():
            self.command_panel.show_info(f"Added to the catalog: {text}")

    def _on_line_ending(self, name: str) -> None:
        self.file.project.active_session.line_ending = name
        self._save_project()

    def _update_hint(self) -> None:
        self._hint.setText(TERMINAL_HINT if self.terminal.hasFocus() else INPUT_HINT)

    def _toggle_connection(self) -> None:
        if self._state is not State.DISCONNECTED:
            self.controller.disconnect_from()
            self._channel.close()
            return
        if self.file.problems:
            self.command_panel.show_error(
                "Not connected. Correct the project file first: " + self.file.problems[0]
            )
            return
        bar, session = self.connection, self.file.project.active_session
        try:
            tcp = replace(session.tcp, host=bar.host.text().strip(), port=bar.port.value())
        except ValueError as e:
            if bar.kind == TCP:
                self.command_panel.show_error(str(e))
                return
            tcp = session.tcp
        if (tcp, bar.kind) != (session.tcp, session.transport):
            session.tcp, session.transport = tcp, bar.kind
            self._save_project()
        if bar.kind == TCP:
            self.controller.connect_to(TcpTransport(tcp))
        else:
            self._on_state(State.CONNECTING)
            self._channel.open(bar.channels.currentData(), bar.bitrates.currentData())
        self.command_panel.input.setFocus()

    def _on_state(self, state: State) -> None:
        self._state = state
        name = f"{self.connection.kind.upper()}: "
        self._connection_summary.setText(
            {
                State.DISCONNECTED: "○ Not connected",
                State.CONNECTING: f"◌ {name}connecting to {self.connection.target}",
                State.CONNECTED: f"● {name}connected to {self.connection.target}",
            }[state]
        )
        self.connection.set_state(state)

    def _on_can_closed(self, reason: str) -> None:
        self._channel.close()  # a thread that ended by itself still has to be joined
        self._on_state(State.DISCONNECTED)
        if reason:
            self.command_panel.show_error(reason)
            self.connection.refresh()

    def _on_submitted(self, command: str) -> None:
        if self._state is State.CONNECTED and self.connection.kind == CAN:
            self.command_panel.show_error("Commands can't be sent over CAN yet. Nothing was sent.")
        elif self.controller.send(command + self.command_panel.ending):
            self.command_panel.accepted(command)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.controller.disconnect_from()
        self._channel.close()
        super().closeEvent(event)


def _open_project(path: Path) -> tuple[ProjectFile, str]:
    """The project and a text about its problems. A file that can't be used is never overwritten."""
    if not path.exists():
        return ProjectFile(path, Project(path.stem)), ""
    try:
        file = load(path)
    except ProjectError as e:
        return ProjectFile(path, Project(path.stem), [str(e)], read_only=True), str(e)
    return file, f"{path.name}: {'; '.join(file.problems)}" if file.problems else ""
