from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton
from pytestqt.qtbot import QtBot

from termy.transport import pcan
from termy.transport.pcan import ChannelInfo, PcanChannel
from termy.ui import connection_bar
from termy.ui.main_window import MainWindow
from test_pcan import FakeDevice, frame


class Window:
    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, channels: list[ChannelInfo]) -> None:
        monkeypatch.setattr(pcan, "TICK", 0.03)
        monkeypatch.setattr(connection_bar, "list_channels", lambda: channels)
        self.devices: list[FakeDevice] = []
        self.channel = PcanChannel(self._open)
        self.window = MainWindow(self.channel)
        self.panel = self.window.can_panel
        self.bar = self.window.connection
        self.bar.select(connection_bar.CAN)
        self.qtbot = qtbot
        qtbot.addWidget(self.window)
        self.window.show()

    def _open(self, channel: str, bitrate: int) -> FakeDevice:
        self.opened = (channel, bitrate)
        self.devices.append(FakeDevice())
        return self.devices[-1]

    def click(self, button: QPushButton) -> None:
        self.qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

    def connect(self) -> FakeDevice:
        with self.qtbot.waitSignal(self.channel.opened):
            self.click(self.bar.connect_button)
        return self.devices[-1]


ADAPTER = ChannelInfo("PCAN_USBBUS1", "PCAN-USB", 1, True)
USED = ChannelInfo("PCAN_USBBUS2", "PCAN-USB", 255, False)


def test_without_adapter_connecting_is_disabled(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [])
    assert not w.bar.connect_button.isEnabled()


def test_channels_in_use_are_marked(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    assert w.bar.channels.itemText(1).endswith("(in use)")


def test_bus_off_is_shown_and_reset_by_the_user(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    assert not w.panel.reset_button.isEnabled()
    device = w.connect()
    assert w.opened == ("PCAN_USBBUS1", 500_000)
    device.incoming.put(frame(b"12345678"))
    qtbot.waitUntil(lambda: w.panel.values["Received"].text() == "1")
    assert not w.panel.banner.isVisible()

    device.code = 0x10
    qtbot.waitUntil(w.panel.banner.isVisible)
    assert "Bus off" in w.panel.state_label.text()
    assert len(w.devices) == 1

    with qtbot.waitSignal(w.channel.was_reset):
        w.click(w.panel.reset_button)
    qtbot.waitUntil(lambda: not w.panel.banner.isVisible())
    assert len(w.devices) == 2
    assert "OK" in w.panel.state_label.text()


def test_disconnect_and_connect_again(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    w.click(w.bar.connect_button)
    qtbot.waitUntil(lambda: w.bar.connect_button.text() == "Connect")
    assert w.devices[0].closed
    assert w.panel.values["Received"].text() == "–"
    w.connect()
    assert len(w.devices) == 2


def test_lost_adapter_is_reported(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect().code = 0x1400
    feedback = w.window.command_panel.feedback
    qtbot.waitUntil(feedback.isVisible)
    assert "adapter is gone" in feedback.text()
    assert w.bar.connect_button.text() == "Connect"


def test_closing_the_window_releases_the_channel(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    w.window.close()
    assert device.closed


# ---------------------------------------------------------------------- one connection at a time


def test_only_the_settings_of_the_chosen_transport_are_shown(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    assert (w.bar.channels.isVisible(), w.bar.host.isVisible()) == (True, False)
    w.bar.select(connection_bar.TCP)
    qtbot.waitUntil(lambda: (w.bar.channels.isVisible(), w.bar.host.isVisible()) == (False, True))
    w.bar.select("something new")
    assert w.bar.kind == connection_bar.TCP


def test_tcp_needs_no_adapter(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [])
    w.bar.select(connection_bar.TCP)
    assert w.bar.connect_button.isEnabled()


def test_the_transport_can_not_be_changed_while_connected(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    assert w.bar.connect_button.text() == "Disconnect"
    assert not w.bar.transport.isEnabled()
    assert not w.bar.channels.isEnabled()
    assert not w.bar.host.isEnabled()
    assert "CAN: connected to PCAN_USBBUS1, 500 kbit/s" in w.window._connection_summary.text()
    w.click(w.bar.connect_button)
    qtbot.waitUntil(w.bar.transport.isEnabled)
    assert "Not connected" in w.window._connection_summary.text()


def test_failure_to_open_is_explained(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])

    def fail(channel: str, bitrate: int) -> FakeDevice:
        raise ValueError("no such channel")

    monkeypatch.setattr(w.channel, "_open_device", fail)
    w.click(w.bar.connect_button)
    qtbot.waitUntil(lambda: "no such channel" in w.window.command_panel.feedback.text())
    assert w.bar.connect_button.text() == "Connect"


def test_commands_are_kept_while_connected_to_can(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    line = w.window.command_panel.input
    line.setText("motor start")
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert line.text() == "motor start"
    assert "over CAN yet" in w.window.command_panel.feedback.text()
    assert device.sent == []


def test_the_transport_is_remembered(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    w.window.close()
    again = MainWindow(PcanChannel(w._open))
    qtbot.addWidget(again)
    assert again.connection.kind == connection_bar.CAN
