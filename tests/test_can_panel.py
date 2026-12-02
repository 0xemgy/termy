from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from termy.transport import pcan
from termy.transport.pcan import ChannelInfo, PcanChannel
from termy.ui import can_panel
from termy.ui.main_window import MainWindow
from test_pcan import FakeDevice, frame


class Window:
    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, channels: list[ChannelInfo]) -> None:
        monkeypatch.setattr(pcan, "TICK", 0.03)
        monkeypatch.setattr(can_panel, "list_channels", lambda: channels)
        self.devices: list[FakeDevice] = []
        self.channel = PcanChannel(self._open)
        self.window = MainWindow(self.channel)
        self.panel = self.window.can_panel
        self.qtbot = qtbot
        qtbot.addWidget(self.window)
        self.window.show()

    def _open(self, channel: str, bitrate: int) -> FakeDevice:
        self.opened = (channel, bitrate)
        self.devices.append(FakeDevice())
        return self.devices[-1]

    def click(self, button: can_panel.QPushButton) -> None:
        self.qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

    def connect(self) -> FakeDevice:
        with self.qtbot.waitSignal(self.channel.opened):
            self.click(self.panel.connect_button)
        return self.devices[-1]


ADAPTER = ChannelInfo("PCAN_USBBUS1", "PCAN-USB", 1, True)
USED = ChannelInfo("PCAN_USBBUS2", "PCAN-USB", 255, False)


def test_without_adapter_connecting_is_disabled(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [])
    assert not w.panel.connect_button.isEnabled()


def test_channels_in_use_are_marked(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    assert w.panel.channels.itemText(1).endswith("(in use)")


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
    w.click(w.panel.connect_button)
    qtbot.waitUntil(lambda: w.panel.connect_button.text() == "Connect")
    assert w.devices[0].closed
    assert w.panel.values["Received"].text() == "–"
    w.connect()
    assert len(w.devices) == 2


def test_lost_adapter_is_reported(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect().code = 0x1400
    qtbot.waitUntil(w.panel.error_label.isVisible)
    assert "adapter is gone" in w.panel.error_label.text()
    assert w.panel.connect_button.text() == "Connect"


def test_closing_the_window_releases_the_channel(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    w.window.close()
    assert device.closed
