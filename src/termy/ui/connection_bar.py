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
    QWidget,
)

from termy.core.project import CanConfig, TcpConfig
from termy.transport.base import State
from termy.transport.pcan import BITRATES, list_channels
from termy.ui.identifier_box import IdentifierBox

TCP, CAN = "tcp", "can"  # as in the project file
DEVICE_ID = Qt.ItemDataRole.UserRole + 1


class ConnectionBar(QToolBar):
    toggled = Signal()  # the user wants to connect or disconnect
    edited = Signal()  # the user changed a setting

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Connection", parent)
        self.setObjectName("connection")
        self._state = State.DISCONNECTED
        self._wanted: tuple[str | None, int | None] = (None, None)  # channel and device ID
        self._forced: set[QCheckBox] = set()  # selected by the user, although the identifier doesn't need it

        self.transport = QComboBox()
        self.transport.addItem("CAN", CAN)
        self.transport.addItem("TCP", TCP)
        self.host = QLineEdit("127.0.0.1")
        self.host.setMaximumWidth(220)
        self.port = QSpinBox(minimum=1, maximum=65535, value=2323)
        self.channels = QComboBox()
        self.channels.setPlaceholderText("No adapter found")
        self.channels.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.refresh_button = QPushButton("⟳")
        font = self.refresh_button.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        self.refresh_button.setFont(font)
        self.refresh_button.setFixedSize(36, self.channels.sizeHint().height())
        self.refresh_button.setStyleSheet("padding: 0px 0px 3px 0px;")
        self.refresh_button.setToolTip("Search for adapters again")
        self.bitrates = QComboBox()
        for bitrate in BITRATES:
            self.bitrates.addItem(f"{bitrate / 1000:g} kbit/s", bitrate)
        self.bitrates.setCurrentIndex(self.bitrates.findData(250_000))
        self.tx_id, self.tx_extended = self._identifier("TX", "of the commands")
        self.rx_id, self.rx_extended = self._identifier("RX", "of the device's output")
        self.connect_button = QPushButton("Connect")

        # First, so that a narrow window never hides it.
        self.addWidget(self.connect_button)
        self.addWidget(self.transport)
        self._settings = {
            TCP: (self.host, self.port),
            CAN: (
                self.channels,
                self.refresh_button,
                self.bitrates,
                QLabel(" TX ID "),
                self.tx_id,
                self.tx_extended,
                QLabel(" RX ID "),
                self.rx_id,
                self.rx_extended,
            ),
        }
        self._actions = {
            kind: [self.addWidget(widget) for widget in widgets] for kind, widgets in self._settings.items()
        }

        for combo in (self.transport, self.channels, self.bitrates):
            combo.activated.connect(self.edited)
        for field in (self.host, self.port):
            field.editingFinished.connect(self.edited)
        self.transport.currentIndexChanged.connect(self._on_transport)
        self.host.returnPressed.connect(self.toggled)
        self.refresh_button.clicked.connect(self.refresh)
        self.channels.currentIndexChanged.connect(self._update_button)
        self.channels.currentIndexChanged.connect(self._show_adapter)
        self.connect_button.clicked.connect(self.toggled)
        self.refresh()
        self._on_transport()

    def _identifier(self, name: str, of: str) -> tuple[IdentifierBox, QCheckBox]:
        """An input with the identifiers used before."""
        box = IdentifierBox()
        tip = (
            f"CAN identifier {of}, hexadecimal: 600 and 0x600 are the same.\n"
            "Standard up to 0x7FF, extended up to 0x1FFFFFFF; above 0x7FF it is extended by itself.\n"
            "Up and Down: identifiers used before. Tab: those that match. Bold: as loaded with the project."
        )
        box.setToolTip(tip)
        extended = QCheckBox("ext")
        extended.setToolTip(
            f"{name} uses an extended (29-bit) identifier.\n"
            "Follows the identifier, until you select it: then it stays selected."
        )
        box.edit.textEdited.connect(lambda: self._follow_identifier(box, extended))  # before Enter connects
        box.edit.returnPressed.connect(self.toggled)
        box.edit.editingFinished.connect(lambda: self._on_identifier(box, extended))
        box.edit.textChanged.connect(lambda: self._show_stored(box, extended))
        box.chosen.connect(lambda entry: self._show_entry(box, extended, entry))
        box.left.connect(lambda: self._on_identifier(box, extended))
        extended.toggled.connect(lambda: self._show_stored(box, extended))
        extended.clicked.connect(lambda checked: self._on_extended(box, extended, checked))
        box.activated.connect(lambda index: self._on_chosen(box, extended, index))
        return box, extended

    def _on_extended(self, box: IdentifierBox, extended: QCheckBox, checked: bool) -> None:
        """Selected by the user: it stays. Deselected: it follows the identifier again."""
        self._set_forced(extended, checked)
        self._on_identifier(box, extended)

    def _set_forced(self, extended: QCheckBox, forced: bool) -> None:
        (self._forced.add if forced else self._forced.discard)(extended)

    def _follow_identifier(self, box: IdentifierBox, extended: QCheckBox) -> None:
        try:
            value = _hex("", box.currentText())
        except ValueError:
            return
        extended.setChecked(value > 0x7FF or extended in self._forced)

    def _on_identifier(self, box: IdentifierBox, extended: QCheckBox) -> None:
        """Show how the input is understood, and mark it if it is not valid."""
        edit = box.edit
        self._follow_identifier(box, extended)
        try:
            value = _hex("", edit.text())
        except ValueError:
            valid = False
        else:
            valid = 0 <= value <= (0x1FFFFFFF if extended.isChecked() else 0x7FF)
            edit.setText(f"0x{value:X}")
        edit.setStyleSheet("" if valid else "color: #dc3c3d;")
        self.edited.emit()

    def _on_chosen(self, box: IdentifierBox, extended: QCheckBox, index: int) -> None:
        self._show_entry(box, extended, box.itemText(index))
        self._on_identifier(box, extended)

    def _show_entry(self, box: IdentifierBox, extended: QCheckBox, entry: str) -> None:
        identifier, ext = _split_identifier(entry)
        self._set_forced(extended, ext and _is_standard(identifier))
        box.setEditText(identifier)
        self._follow_identifier(box, extended)

    def _show_stored(self, box: IdentifierBox, extended: QCheckBox) -> None:
        try:
            entry = _entry(_hex("", box.currentText()), extended.isChecked())
        except ValueError:
            entry = ""
        box.mark_shown(entry, extended.isChecked())

    def mark_stored(self, config: CanConfig) -> None:
        """The identifiers to show in bold: those loaded with the project."""
        self.tx_id.set_stored(_entry(config.tx_id, config.tx_extended))
        self.rx_id.set_stored(_entry(config.rx_id, config.rx_extended))
        self._show_stored(self.tx_id, self.tx_extended)
        self._show_stored(self.rx_id, self.rx_extended)

    def set_identifiers(self, tx: list[str], rx: list[str]) -> None:
        """Identifiers that were used before, e.g. "0x18DA10F1 ext"."""
        self.tx_id.set_used(tx)
        self.rx_id.set_used(rx)

    @property
    def identifiers(self) -> tuple[str, str]:
        """What is set now, as `set_identifiers` expects it."""
        tx = self.tx_id.currentText() + (" ext" if self.tx_extended.isChecked() else "")
        rx = self.rx_id.currentText() + (" ext" if self.rx_extended.isChecked() else "")
        return tx, rx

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

    def show_tcp(self, config: TcpConfig) -> None:
        self.host.setText(config.host)
        self.port.setValue(config.port)

    def tcp(self, old: TcpConfig) -> TcpConfig:
        """The settings shown. Raises ValueError without a host."""
        return replace(old, host=self.host.text().strip(), port=self.port.value())

    def show_can(self, config: CanConfig) -> None:
        if config.channel:
            self._wanted = config.channel, config.device_id
        self._select_adapter()
        self.bitrates.setCurrentIndex(max(0, self.bitrates.findData(config.bitrate)))
        self.tx_id.setEditText(f"0x{config.tx_id:X}")
        self.tx_extended.setChecked(config.tx_extended)
        self.rx_id.setEditText(f"0x{config.rx_id:X}")
        self.rx_extended.setChecked(config.rx_extended)
        for box, extended in ((self.tx_id, self.tx_extended), (self.rx_id, self.rx_extended)):
            self._set_forced(extended, extended.isChecked() and _is_standard(box.currentText()))
            box.edit.setStyleSheet("")
        self.mark_stored(config)

    def can(self, old: CanConfig) -> CanConfig:
        """The settings shown. Raises ValueError if an identifier is invalid."""
        return replace(
            old,
            channel=self.channels.currentData() or old.channel,
            device_id=old.device_id
            if self.channels.currentIndex() < 0
            else self.channels.currentData(DEVICE_ID),
            bitrate=self.bitrates.currentData(),
            tx_id=_hex("TX", self.tx_id.currentText()),
            tx_extended=self.tx_extended.isChecked(),
            rx_id=_hex("RX", self.rx_id.currentText()),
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
            self.channels.addItem(c.channel + ("" if c.available else " (in use)"), c.channel)
            row = self.channels.count() - 1
            self.channels.setItemData(row, c.device_id, DEVICE_ID)
            tip = f"{c.name}, device ID {c.device_id}"
            self.channels.setItemData(row, tip, Qt.ItemDataRole.ToolTipRole)
        self.channels.setPlaceholderText("Select an adapter" if self.channels.count() else "No adapter found")
        self._select_adapter()
        self._update_button()

    def _on_transport(self) -> None:
        for kind, actions in self._actions.items():
            for action in actions:
                action.setVisible(kind == self.kind)
        self._update_button()

    def _show_adapter(self) -> None:
        self.channels.setToolTip(self.channels.currentData(Qt.ItemDataRole.ToolTipRole) or "")

    def _update_button(self) -> None:
        possible = self.kind == TCP or self.channels.currentIndex() >= 0
        self.connect_button.setEnabled(self._state is not State.DISCONNECTED or possible)


def _hex(name: str, text: str) -> int:
    try:
        return int(text.strip(), 16)
    except ValueError:
        raise ValueError(f"{name} identifier {text!r} is not a hexadecimal number") from None


def _entry(identifier: int, extended: bool) -> str:
    return f"0x{identifier:X}" + (" ext" if extended else "")


def _is_standard(text: str) -> bool:
    try:
        return _hex("", text) <= 0x7FF
    except ValueError:
        return True


def _split_identifier(text: str) -> tuple[str, bool]:
    identifier, _, ext = text.partition(" ")
    return identifier, ext == "ext"
