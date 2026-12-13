"""Connection settings: PCAN net, own PCAN connection or TCP (ADR-027)."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import suppress
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from termy.core.project import CanConfig, Project, TcpConfig
from termy.transport import nets
from termy.transport.nets import OPTION, NetInfo, list_nets
from termy.transport.pcan import ChannelInfo, bitrates, list_channels
from termy.ui.identifier_box import IdentifierBox

TCP, CAN = "tcp", "can"  # as in the project file
DEVICE_ID = Qt.ItemDataRole.UserRole + 1


def kind_of(project: Project) -> str:
    """Unknown transports count as CAN, the default."""
    return TCP if project.transport == TCP else CAN


def target_of(project: Project) -> str:
    """Short name of what the project connects to."""
    if kind_of(project) == TCP:
        return f"{project.tcp.host}:{project.tcp.port}"
    c = project.can
    if c.net:
        return f"net {c.net}"
    return f"{c.channel}, {_rate(c.bitrate)}" if c.channel else "nothing selected"


def connected_adapter(config: CanConfig) -> ChannelInfo | None:
    """The adapter of the settings as it is now; its channel name may have changed."""
    return find_adapter(list_channels(), config)


def find_adapter(channels: Iterable[ChannelInfo], config: CanConfig) -> ChannelInfo | None:
    """The one of the settings, by its device ID if that is unique, otherwise by its channel; or None.

    Never another one instead: commands would reach another device.
    """
    channels = list(channels)
    same_id = [c for c in channels if c.device_id == config.device_id]
    if len(same_id) == 1:
        return same_id[0]
    found = next((c for c in channels if c.channel == config.channel), None)
    if found and config.device_id is not None and found.device_id != config.device_id:
        return None
    return found


class ConnectionDialog(QDialog):
    """Edits the connection of a project; `apply_to` takes it over after `exec`."""

    def __init__(
        self,
        project: Project,
        loaded: CanConfig | None = None,
        tx_used: list[str] | None = None,
        rx_used: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connection Settings")
        self._old_tcp, self._old_can = project.tcp, project.can
        self._wanted = project.can  # the net and the adapter that are selected if they are there
        self._forced: set[QCheckBox] = set()  # selected by the user, although the identifier doesn't need it
        self.connect_after = False  # closed with Connect

        self.tabs = QTabWidget()
        self.tabs.addTab(self._can_page(), "PCAN")
        self.tabs.addTab(self._tcp_page(), "TCP/IP")
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.connect_button = buttons.addButton("Connect", QDialogButtonBox.ButtonRole.ActionRole)
        self.connect_button.setToolTip("Take the settings over and connect")
        self.connect_button.clicked.connect(self._accept_and_connect)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(self.error)
        layout.addWidget(buttons)
        for button in buttons.buttons():
            if isinstance(button, QPushButton):
                button.setAutoDefault(False)
        self.connect_button.setDefault(True)  # Enter; only works once it belongs to the dialog

        self.set_identifiers(tx_used or [], rx_used or [])
        self.show_can(project.can, loaded)
        self.host.setText(project.tcp.host)
        self.port.setValue(project.tcp.port)
        self.timeout.setValue(project.tcp.timeout_ms)
        self.auto_reconnect.setChecked(project.tcp.auto_reconnect)
        self.select(kind_of(project))

    def _can_page(self) -> QWidget:
        self.use_net = QRadioButton("PCAN net")
        self.use_net.setToolTip("A net that exists already. Other programs can use it at the same time.")
        self.nets = QComboBox()
        self.net_note = QLabel("Shared with other programs; the net brings its own bitrate.")
        self.net_note.setEnabled(False)
        self.use_own = QRadioButton("Own connection")
        self.use_own.setToolTip(
            "An adapter and a bitrate of your choice, through PCAN-Basic.\n"
            "The adapter belongs to termy while it is connected."
        )
        self.channels = QComboBox()
        self.bitrates = QComboBox()
        for bitrate in bitrates():
            self.bitrates.addItem(_rate(bitrate), bitrate)
        self.refresh_button = QPushButton("Search Again")
        self.refresh_button.setToolTip("Search for nets and adapters again")
        self.refresh_button.setAutoDefault(False)
        self.refresh_button.clicked.connect(self.refresh)
        self.use_net.toggled.connect(self._show_mode)
        self.channels.currentIndexChanged.connect(self._show_adapter)

        bus = QGroupBox("Bus")
        grid = QGridLayout(bus)
        grid.addWidget(self.use_net, 0, 0)
        grid.addWidget(self.nets, 0, 1, 1, 2)
        grid.addWidget(self.net_note, 1, 1, 1, 2)
        grid.addWidget(self.use_own, 2, 0)
        grid.addWidget(self.channels, 2, 1)
        grid.addWidget(self.bitrates, 2, 2)
        grid.addWidget(self.refresh_button, 3, 2)
        grid.setColumnStretch(1, 1)

        self.tx_id, self.tx_extended = self._identifier("TX", "of the commands")
        self.rx_id, self.rx_extended = self._identifier("RX", "of the device's output")
        identifiers = QGroupBox("CAN identifiers (hexadecimal)")
        form = QFormLayout(identifiers)
        form.addRow("Receive (RX)", _row(self.rx_id, self.rx_extended))
        form.addRow("Send (TX)", _row(self.tx_id, self.tx_extended))

        # Without the package for nets there is only the own connection, unless the project names a net.
        for widget in (self.use_net, self.nets, self.net_note, self.use_own):
            widget.setVisible(nets.enabled() or bool(self._old_can.net))

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(bus)
        layout.addWidget(identifiers)
        layout.addStretch(1)
        return page

    def _tcp_page(self) -> QWidget:
        self.host = QLineEdit()
        self.port = QSpinBox(minimum=1, maximum=65535)
        self.timeout = QSpinBox(minimum=1, maximum=600_000, suffix=" ms")
        self.auto_reconnect = QCheckBox("Connect again when the connection is lost")
        page = QWidget()
        form = QFormLayout(page)
        form.addRow("Host", self.host)
        form.addRow("Port", self.port)
        form.addRow("Timeout", self.timeout)
        form.addRow("Reconnect", self.auto_reconnect)
        return page

    # ------------------------------------------------------------------ identifiers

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
        box.edit.textEdited.connect(lambda: self._follow_identifier(box, extended))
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
            entry = identifier_entry(_hex("", box.currentText()), extended.isChecked())
        except ValueError:
            entry = ""
        box.mark_shown(entry, extended.isChecked())

    def mark_stored(self, config: CanConfig) -> None:
        """The identifiers to show in bold: those loaded with the project."""
        self.tx_id.set_stored(identifier_entry(config.tx_id, config.tx_extended))
        self.rx_id.set_stored(identifier_entry(config.rx_id, config.rx_extended))
        self._show_stored(self.tx_id, self.tx_extended)
        self._show_stored(self.rx_id, self.rx_extended)

    def set_identifiers(self, tx: list[str], rx: list[str]) -> None:
        """Identifiers that were used before, e.g. "0x18DA10F1 ext"."""
        self.tx_id.set_used(tx)
        self.rx_id.set_used(rx)

    # ------------------------------------------------------------------ nets and adapters

    def refresh(self) -> None:
        """Search again. What was selected stays so, or nothing is selected if it is gone."""
        self._keep_selection()
        self._fill_nets(list_nets())
        self.channels.clear()
        found = list_channels()
        for c in found:
            self.channels.addItem(c.channel + ("" if c.available else " (in use)"), c.channel)
            row = self.channels.count() - 1
            self.channels.setItemData(row, c.device_id, DEVICE_ID)
            tip = f"{c.name}, device ID {c.device_id}"
            self.channels.setItemData(row, tip, Qt.ItemDataRole.ToolTipRole)
        self.channels.setPlaceholderText("Select an adapter" if found else "No adapter found")
        if self._wanted.channel:
            wanted = find_adapter(found, self._wanted)
            self.channels.setCurrentIndex(found.index(wanted) if wanted else -1)
        else:
            self.channels.setCurrentIndex(0 if found else -1)
        self._show_adapter()

    def _fill_nets(self, found: list[NetInfo]) -> None:
        self.nets.clear()
        for net in found:
            kind = "internal" if net.internal else _rate(net.bitrate)
            missing = "" if net.available else ", adapter not connected"
            self.nets.addItem(f"{net.name} ({kind}{missing})", net.name)
            model = self.nets.model()
            if not net.available and isinstance(model, QStandardItemModel):
                model.item(self.nets.count() - 1).setEnabled(False)
        wanted = self._wanted.net
        names = [n.name.lower() for n in found]
        if wanted:
            self.nets.setCurrentIndex(names.index(wanted.lower()) if wanted.lower() in names else -1)
        else:
            self.nets.setCurrentIndex(next((i for i, n in enumerate(found) if n.available), -1))
        gone = f"{wanted} not found" if wanted else "Select a net"
        if wanted and not nets.enabled():
            gone = f"{wanted}: start termy with {OPTION}"
        self.nets.setPlaceholderText(gone if found or wanted else "No net found")

    def _keep_selection(self) -> None:
        if self.nets.currentIndex() >= 0:
            self._wanted = replace(self._wanted, net=self.nets.currentData())
        if self.channels.currentIndex() >= 0:
            self._wanted = replace(
                self._wanted,
                channel=self.channels.currentData(),
                device_id=self.channels.currentData(DEVICE_ID),
            )

    def _show_mode(self) -> None:
        net = self.use_net.isChecked()
        for widget in (self.nets, self.net_note):
            widget.setEnabled(net)
        for widget in (self.channels, self.bitrates):
            widget.setEnabled(not net)

    def _show_adapter(self) -> None:
        self.channels.setToolTip(self.channels.currentData(Qt.ItemDataRole.ToolTipRole) or "")

    # ------------------------------------------------------------------ settings

    def show_can(self, config: CanConfig, loaded: CanConfig | None = None) -> None:
        self._wanted = config
        self.nets.setCurrentIndex(-1)
        self.channels.setCurrentIndex(-1)
        self.refresh()
        # Without a choice so far, an existing net is the safer one: its bitrate is right.
        net = bool(config.net) or (not config.channel and self.nets.currentIndex() >= 0)
        (self.use_net if net else self.use_own).setChecked(True)
        self._show_mode()
        self.bitrates.setCurrentIndex(max(0, self.bitrates.findData(config.bitrate)))
        self.tx_id.setEditText(f"0x{config.tx_id:X}")
        self.tx_extended.setChecked(config.tx_extended)
        self.rx_id.setEditText(f"0x{config.rx_id:X}")
        self.rx_extended.setChecked(config.rx_extended)
        for box, extended in ((self.tx_id, self.tx_extended), (self.rx_id, self.rx_extended)):
            self._set_forced(extended, extended.isChecked() and _is_standard(box.currentText()))
            box.edit.setStyleSheet("")
        self.mark_stored(loaded or config)

    def can(self) -> CanConfig:
        """The settings shown. Raises ValueError if something is missing or invalid.

        A net or an adapter that is not there now stays in the settings.
        """
        old = self._old_can
        net = ""
        if self.use_net.isChecked():
            net = self.nets.currentData() or old.net
            if not net:
                raise ValueError("Select a net, or use an own connection")
        channel, device_id = old.channel, old.device_id
        if not net and self.channels.currentIndex() >= 0:
            channel, device_id = self.channels.currentData(), self.channels.currentData(DEVICE_ID)
        return replace(
            old,
            net=net,
            channel=channel,
            device_id=device_id,
            bitrate=self.bitrates.currentData(),
            tx_id=_hex("TX", self.tx_id.currentText()),
            tx_extended=self.tx_extended.isChecked(),
            rx_id=_hex("RX", self.rx_id.currentText()),
            rx_extended=self.rx_extended.isChecked(),
        )

    def tcp(self) -> TcpConfig:
        """The settings shown. Raises ValueError without a host."""
        return replace(
            self._old_tcp,
            host=self.host.text().strip(),
            port=self.port.value(),
            timeout_ms=self.timeout.value(),
            auto_reconnect=self.auto_reconnect.isChecked(),
        )

    @property
    def kind(self) -> str:
        return CAN if self.tabs.currentIndex() == 0 else TCP

    def select(self, kind: str) -> None:
        self.tabs.setCurrentIndex(1 if kind == TCP else 0)

    def apply_to(self, project: Project) -> None:
        """Raises ValueError and changes nothing if what the chosen tab shows is invalid.

        Invalid input in the other tab is ignored.
        """
        if self.kind == CAN:
            project.can = self.can()
            with suppress(ValueError):
                project.tcp = self.tcp()
        else:
            project.tcp = self.tcp()
            with suppress(ValueError):
                project.can = self.can()
        project.transport = self.kind

    def accept(self) -> None:
        try:
            self.can() if self.kind == CAN else self.tcp()
        except ValueError as e:
            self.connect_after = False
            self._show_error(str(e))
            return
        super().accept()

    def _accept_and_connect(self) -> None:
        box = self.nets if self.use_net.isChecked() else self.channels
        if self.kind == CAN and box.currentIndex() < 0:
            self._show_error(box.placeholderText())
            return
        self.connect_after = True
        self.accept()

    def _show_error(self, text: str) -> None:
        self.error.setText(f"⚠ {text}")
        self.error.show()


def _row(*widgets: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    for i, widget in enumerate(widgets):
        row.addWidget(widget, 0 if i else 1)
    return row


def _rate(bitrate: int) -> str:
    return f"{bitrate / 1000:g} kbit/s"


def _hex(name: str, text: str) -> int:
    try:
        return int(text.strip(), 16)
    except ValueError:
        raise ValueError(f"{name} identifier {text!r} is not a hexadecimal number") from None


def identifier_entry(identifier: int, extended: bool) -> str:
    return f"0x{identifier:X}" + (" ext" if extended else "")


def _is_standard(text: str) -> bool:
    try:
        return _hex("", text) <= 0x7FF
    except ValueError:
        return True


def _split_identifier(text: str) -> tuple[str, bool]:
    identifier, _, ext = text.partition(" ")
    return identifier, ext == "ext"
