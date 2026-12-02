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

    def _open(self, channel: str, bitrate: int, device_id: int | None) -> FakeDevice:
        self.opened = (channel, bitrate, device_id)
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
    assert w.opened == ("PCAN_USBBUS1", 500_000, 1)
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
    qtbot.waitUntil(lambda: w.panel.values["Received"].text() == "–")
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

    def fail(channel: str, bitrate: int, device_id: int | None) -> FakeDevice:
        raise ValueError("no such channel")

    monkeypatch.setattr(w.channel, "_open_device", fail)
    w.click(w.bar.connect_button)
    qtbot.waitUntil(lambda: "no such channel" in w.window.command_panel.feedback.text())
    assert w.bar.connect_button.text() == "Connect"


def test_commands_and_output_over_can(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.bar.tx_id.setText("18DA10F1")
    w.bar.tx_extended.setChecked(True)
    w.bar.rx_id.setText("0x7FF")
    device = w.connect()
    line = w.window.command_panel.input
    line.setText("motor start")
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert line.text() == ""
    assert [bytes(m.data) for m in device.sent] == [b"motor st", b"art\r\n"]
    assert {(m.arbitration_id, m.is_extended_id) for m in device.sent} == {(0x18DA10F1, True)}
    for part in (b"\x1b[2", b";3Hhe", b"llo"):
        device.incoming.put(frame(part, 0x7FF))
    device.incoming.put(frame(b"not ours", 0x600))
    qtbot.waitUntil(lambda: w.window._screen.text[1].strip() == "hello")


def test_bus_off_keeps_the_command(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect().code = 0x10
    qtbot.waitUntil(w.panel.banner.isVisible)
    line = w.window.command_panel.input
    line.setText("motor start")
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert line.text() == "motor start"
    assert "Nothing was sent: bus off" in w.window.command_panel.feedback.text()


@pytest.mark.parametrize(
    ("text", "extended"), [("800", False), ("xyz", False), ("", False), ("20000000", True)]
)
def test_invalid_identifiers_are_explained(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, text: str, extended: bool
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.bar.tx_id.setText(text)
    w.bar.tx_extended.setChecked(extended)
    w.click(w.bar.connect_button)
    assert "TX identifier" in w.window.command_panel.feedback.text()
    assert w.devices == []


def test_the_adapter_is_found_by_its_device_id(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    w.connect()
    w.window.close()
    swapped = [
        ChannelInfo("PCAN_USBBUS1", "PCAN-USB", 255, True),
        ChannelInfo("PCAN_USBBUS2", "PCAN-USB", 1, True),
    ]
    monkeypatch.setattr(connection_bar, "list_channels", lambda: swapped)
    again = MainWindow(PcanChannel(w._open))
    qtbot.addWidget(again)
    assert again.connection.channels.currentData() == "PCAN_USBBUS2"


def test_the_list_follows_the_adapter_after_a_connection_ended(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [USED, ADAPTER])
    w.bar.channels.setCurrentIndex(1)
    device = w.connect()
    renamed = [ChannelInfo("PCAN_USBBUS9", "PCAN-USB", 1, True)]
    monkeypatch.setattr(connection_bar, "list_channels", lambda: renamed)
    device.code = 0x1400
    qtbot.waitUntil(lambda: w.bar.channels.currentData() == "PCAN_USBBUS9")


@pytest.mark.parametrize(
    "left",
    [[USED], [ChannelInfo("PCAN_USBBUS1", "PCAN-USB", 255, True)], []],
    ids=["other channel", "same channel, other adapter", "none"],
)
def test_no_other_adapter_is_selected_when_one_is_gone(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, left: list[ChannelInfo]
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    device = w.connect()
    monkeypatch.setattr(connection_bar, "list_channels", lambda: left)
    device.code = 0x1400
    qtbot.waitUntil(lambda: w.bar.channels.currentIndex() == -1)
    assert not w.bar.connect_button.isEnabled()
    w.bar.refresh()
    assert w.bar.channels.currentIndex() == -1, "searching again does not choose another one either"
    monkeypatch.setattr(connection_bar, "list_channels", lambda: [USED, ADAPTER])
    w.bar.refresh()
    assert w.bar.channels.currentData() == "PCAN_USBBUS1"
    assert w.bar.connect_button.isEnabled()
    again = MainWindow(PcanChannel(w._open))
    qtbot.addWidget(again)
    assert again.connection.channels.currentData() == "PCAN_USBBUS1"
    again.close()


def test_with_equal_device_ids_the_channel_counts(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    same = [ChannelInfo(f"PCAN_USBBUS{i}", "PCAN-USB", 255, True) for i in (1, 2)]
    w = Window(qtbot, monkeypatch, same)
    w.bar.channels.setCurrentIndex(1)
    w.connect()
    w.window.close()
    again = MainWindow(PcanChannel(w._open))
    qtbot.addWidget(again)
    assert again.connection.channels.currentData() == "PCAN_USBBUS2"


def test_the_transport_is_remembered(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    w.window.close()
    again = MainWindow(PcanChannel(w._open))
    qtbot.addWidget(again)
    assert again.connection.kind == connection_bar.CAN
