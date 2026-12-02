"""Tool bar with the connection: either TCP or CAN, one button."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QToolBar,
    QToolButton,
    QWidget,
)

from termy.core.project import CanConfig
from termy.transport.base import State
from termy.transport.pcan import BITRATES, list_channels

TCP, CAN = "tcp", "can"  # as in the project file
DEVICE_ID = Qt.ItemDataRole.UserRole + 1


class ConnectionBar(QToolBar):
    toggled = Signal()  # the user wants to connect or disconnect

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Connection", parent)
        self.setObjectName("connection")
        self._state = State.DISCONNECTED
        self._wanted: tuple[str | None, int | None] = (None, None)  # channel and device ID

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
        self.tx_id, self.tx_extended = self._identifier("TX", "of the commands")
        self.rx_id, self.rx_extended = self._identifier("RX", "of the device's output")
        self.connect_button = QPushButton("Connect")

        self.addWidget(self.transport)
        self._settings = {
            TCP: (self.host, self.port),
            CAN: (
                self.channels,
                self.refresh_button,
                self.bitrates,
                QLabel(" TX "),
                self.tx_id,
                self.tx_extended,
                QLabel(" RX "),
                self.rx_id,
                self.rx_extended,
            ),
        }
        self._actions = {
            kind: [self.addWidget(widget) for widget in widgets] for kind, widgets in self._settings.items()
        }
        self.addWidget(QLabel(" "))
        self.addWidget(self.connect_button)

        self.transport.currentIndexChanged.connect(self._on_transport)
        self.host.returnPressed.connect(self.toggled)
        self.refresh_button.clicked.connect(self.refresh)
        self.channels.currentIndexChanged.connect(self._update_button)
        self.connect_button.clicked.connect(self.toggled)
        self.refresh()
        self._on_transport()

    def _identifier(self, name: str, of: str) -> tuple[QLineEdit, QCheckBox]:
        edit = QLineEdit()
        edit.setMaximumWidth(90)
        edit.setToolTip(f"CAN identifier {of}, hexadecimal")
        edit.returnPressed.connect(self.toggled)
        extended = QCheckBox("ext")
        extended.setToolTip(f"{name} uses an extended (29-bit) identifier")
        return edit, extended

    def _select_adapter(self) -> None:
        """The wanted one, by its device ID if that is unique, otherwise by its channel; or none.

        Never another one instead: commands would reach another device.
        """
        channel, device_id = self._wanted
        if not channel:  # no choice so far
            self.channels.setCurrentIndex(0 if self.channels.count() else -1)
            return
        ids = [self.channels.itemData(i, DEVICE_ID) for i in range(self.channels.count())]
        same_id = [i for i, found in enumerate(ids) if found == device_id]
        index = same_id[0] if len(same_id) == 1 else self.channels.findData(channel)
        if index >= 0 and device_id is not None and ids[index] != device_id:
            index = -1
        self.channels.setCurrentIndex(index)

    def show_can(self, config: CanConfig) -> None:
        if config.channel:
            self._wanted = config.channel, config.device_id
        self._select_adapter()
        self.bitrates.setCurrentIndex(max(0, self.bitrates.findData(config.bitrate)))
        self.tx_id.setText(f"{config.tx_id:X}")
        self.tx_extended.setChecked(config.tx_extended)
        self.rx_id.setText(f"{config.rx_id:X}")
        self.rx_extended.setChecked(config.rx_extended)

    def can(self, old: CanConfig) -> CanConfig:
        """The settings shown. Raises ValueError if an identifier is invalid."""
        return replace(
            old,
            channel=self.channels.currentData() or old.channel,
            device_id=old.device_id
            if self.channels.currentIndex() < 0
            else self.channels.currentData(DEVICE_ID),
            bitrate=self.bitrates.currentData(),
            tx_id=_hex("TX", self.tx_id.text()),
            tx_extended=self.tx_extended.isChecked(),
            rx_id=_hex("RX", self.rx_id.text()),
            rx_extended=self.rx_extended.isChecked(),
        )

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
        if self.channels.currentIndex() >= 0:
            self._wanted = self.channels.currentData(), self.channels.currentData(DEVICE_ID)
        self.channels.clear()
        for c in list_channels():
            text = f"{c.channel} – {c.name}, ID {c.device_id}" + ("" if c.available else " (in use)")
            self.channels.addItem(text, c.channel)
            self.channels.setItemData(self.channels.count() - 1, c.device_id, DEVICE_ID)
        self.channels.setPlaceholderText("Select an adapter" if self.channels.count() else "No adapter found")
        self._select_adapter()
        self._update_button()

    def _on_transport(self) -> None:
        for kind, actions in self._actions.items():
            for action in actions:
                action.setVisible(kind == self.kind)
        self._update_button()

    def _update_button(self) -> None:
        possible = self.kind == TCP or self.channels.currentIndex() >= 0
        self.connect_button.setEnabled(self._state is not State.DISCONNECTED or possible)


def _hex(name: str, text: str) -> int:
    try:
        return int(text.strip(), 16)
    except ValueError:
        raise ValueError(f"{name} identifier {text!r} is not a hexadecimal number") from None
