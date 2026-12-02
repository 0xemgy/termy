"""Tool bar with the connection: either TCP or CAN, one button."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QToolBar,
    QToolButton,
    QWidget,
)

from termy.transport.base import State
from termy.transport.pcan import BITRATES, list_channels

TCP, CAN = "tcp", "can"  # as in the project file


class ConnectionBar(QToolBar):
    toggled = Signal()  # the user wants to connect or disconnect

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Connection", parent)
        self.setObjectName("connection")
        self._state = State.DISCONNECTED

        self.transport = QComboBox()
        self.transport.addItem("TCP", TCP)
        self.transport.addItem("CAN", CAN)
        self.host = QLineEdit("127.0.0.1")
        self.host.setMaximumWidth(220)
        self.port = QSpinBox(minimum=1, maximum=65535, value=2323)
        self.channels = QComboBox()
        self.channels.setPlaceholderText("No adapter found")
        self.channels.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.refresh_button = QToolButton()
        self.refresh_button.setText("⟳")
        self.refresh_button.setToolTip("Search for adapters again")
        self.bitrates = QComboBox()
        for bitrate in BITRATES:
            self.bitrates.addItem(f"{bitrate / 1000:g} kbit/s", bitrate)
        self.bitrates.setCurrentIndex(self.bitrates.findData(500_000))
        self.connect_button = QPushButton("Connect")

        self.addWidget(self.transport)
        self._settings = {
            TCP: (self.host, self.port),
            CAN: (self.channels, self.refresh_button, self.bitrates),
        }
        self._actions = {
            kind: [self.addWidget(widget) for widget in widgets] for kind, widgets in self._settings.items()
        }
        self.addWidget(QLabel(" "))
        self.addWidget(self.connect_button)

        self.transport.currentIndexChanged.connect(self._on_transport)
        self.host.returnPressed.connect(self.toggled)
        self.refresh_button.clicked.connect(self.refresh)
        self.connect_button.clicked.connect(self.toggled)
        self.refresh()
        self._on_transport()

    @property
    def kind(self) -> str:
        return self.transport.currentData()

    def select(self, kind: str) -> None:
        """Unknown transports leave the selection as it is."""
        index = self.transport.findData(kind)
        if index >= 0:
            self.transport.setCurrentIndex(index)

    @property
    def target(self) -> str:
        """Short name of what the bar is set to."""
        if self.kind == TCP:
            return f"{self.host.text()}:{self.port.value()}"
        return f"{self.channels.currentData()}, {self.bitrates.currentText()}"

    def set_state(self, state: State) -> None:
        """Nothing can be changed while there is a connection, so that there is only ever one."""
        self._state = state
        idle = state is State.DISCONNECTED
        self.connect_button.setText("Connect" if idle else "Disconnect")
        self.transport.setEnabled(idle)
        for widgets in self._settings.values():
            for widget in widgets:
                widget.setEnabled(idle)
        self._update_button()

    def refresh(self) -> None:
        selected = self.channels.currentData()
        self.channels.clear()
        for c in list_channels():
            text = f"{c.channel} – {c.name}, ID {c.device_id}" + ("" if c.available else " (in use)")
            self.channels.addItem(text, c.channel)
        self.channels.setCurrentIndex(max(0, self.channels.findData(selected)))
        self._update_button()

    def _on_transport(self) -> None:
        for kind, actions in self._actions.items():
            for action in actions:
                action.setVisible(kind == self.kind)
        self._update_button()

    def _update_button(self) -> None:
        possible = self.kind == TCP or self.channels.count() > 0
        self.connect_button.setEnabled(self._state is not State.DISCONNECTED or possible)
