from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QSplitter,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from termy.term.screen import Screen
from termy.transport.base import State
from termy.transport.pcan import PcanChannel
from termy.transport.tcp import TcpConfig, TcpTransport
from termy.ui.can_panel import CanPanel
from termy.ui.command_panel import CommandPanel
from termy.ui.controller import SessionController
from termy.ui.terminal_widget import TerminalWidget


class MainWindow(QMainWindow):
    def __init__(self, channel: PcanChannel | None = None) -> None:
        super().__init__()
        self.setWindowTitle("termy")
        self._channel = channel or PcanChannel(parent=self)
        self._screen = Screen()
        self.controller = SessionController(self._screen, parent=self)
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

        self._build_connection_bar()
        self._build_status_bar()
        dock = self._build_can_dock()
        self._build_menus(dock)

        self.controller.screen_changed.connect(self.terminal.schedule_update)
        self.controller.state_changed.connect(self._on_state)
        self.controller.error.connect(self.command_panel.show_error)
        self.command_panel.submitted.connect(self._on_submitted)
        self.command_panel.input.clear_terminal.connect(self.terminal.clear_terminal)
        self.terminal.focus_input.connect(self.command_panel.input.setFocus)
        self._on_state(State.DISCONNECTED)
        self.command_panel.input.setFocus()
        self.resize(1150, 620)

    def _build_connection_bar(self) -> None:
        self.host = QLineEdit("127.0.0.1")
        self.host.setMaximumWidth(220)
        self.port = QSpinBox(minimum=1, maximum=65535, value=2323)
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self._toggle_connection)
        self.host.returnPressed.connect(self._toggle_connection)
        bar = QToolBar("Connection")
        bar.setObjectName("connection")
        bar.addWidget(QLabel(" TCP "))
        for widget in (self.host, self.port, self.connect_button):
            bar.addWidget(widget)
        self.addToolBar(bar)

    def _build_status_bar(self) -> None:
        self._connection_summary = QLabel()
        self.statusBar().addWidget(self._connection_summary)
        self._can_summary = QLabel("○ PCAN: not connected")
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

    def _toggle_connection(self) -> None:
        if self.controller.state is not State.DISCONNECTED:
            self.controller.disconnect_from()
            return
        try:
            config = TcpConfig(self.host.text().strip(), self.port.value())
        except ValueError as e:
            self.command_panel.show_error(str(e))
            return
        self.controller.connect_to(TcpTransport(config))
        self.command_panel.input.setFocus()

    def _on_state(self, state: State) -> None:
        name = f"{self.host.text()}:{self.port.value()}"
        self._connection_summary.setText(
            {
                State.DISCONNECTED: "○ TCP: not connected",
                State.CONNECTING: f"◌ TCP: connecting to {name}",
                State.CONNECTED: f"● TCP: connected to {name}",
            }[state]
        )
        idle = state is State.DISCONNECTED
        self.connect_button.setText("Connect" if idle else "Disconnect")
        self.host.setEnabled(idle)
        self.port.setEnabled(idle)

    def _on_submitted(self, text: str) -> None:
        if self.controller.send(text):
            self.command_panel.accepted()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.controller.disconnect_from()
        self._channel.close()
        super().closeEvent(event)
