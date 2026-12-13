from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import QApplication, QDialog, QPushButton
from pytestqt.qtbot import QtBot

from termy.core.project import CanConfig, load
from termy.core.scripts import Script, Step
from termy.transport import nets, pcan
from termy.transport.nets import NetInfo
from termy.transport.pcan import BusState, BusStats, ChannelInfo, PcanChannel
from termy.ui import can_status, connection_dialog
from termy.ui.connection_dialog import ConnectionDialog
from termy.ui.main_window import MainWindow
from test_pcan import FakeDevice, frame


class Window:
    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, channels: list[ChannelInfo]) -> None:
        monkeypatch.setattr(pcan, "TICK", 0.03)
        monkeypatch.setattr(connection_dialog, "list_channels", lambda: channels)
        self.devices: list[FakeDevice] = []
        self.nets: list[str] = []
        self.channel = PcanChannel(self._open, open_net=self._open_net)
        self.window = MainWindow(self.channel)
        if channels and not self.window.project.can.channel:
            can = CanConfig(channel=channels[0].channel, device_id=channels[0].device_id)
            self.window.project.can = can
        self.panel = self.window.can_status
        self.qtbot = qtbot
        qtbot.addWidget(self.window)
        self.window.show()

    def _open(self, channel: str, bitrate: int, device_id: int | None) -> FakeDevice:
        self.opened = (channel, bitrate, device_id)
        self.devices.append(FakeDevice())
        return self.devices[-1]

    def _open_net(self, name: str) -> FakeDevice:
        self.nets.append(name)
        self.devices.append(FakeDevice())
        return self.devices[-1]

    def dialog(self) -> ConnectionDialog:
        dialog = self.window.connection_dialog()
        self.qtbot.addWidget(dialog)
        dialog.show()
        return dialog

    def apply(self, dialog: ConnectionDialog) -> None:
        dialog.ok_button.click()
        assert dialog.result() == QDialog.DialogCode.Accepted
        self.window.set_connection(dialog)

    def click(self, button: QPushButton) -> None:
        self.qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

    def hover(self) -> None:
        """Move the mouse over the bus in the status bar."""
        self.panel.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
        self.qtbot.waitUntil(self.panel.details.isVisible)

    def connect(self) -> FakeDevice:
        with self.qtbot.waitSignal(self.channel.opened):
            self.window.connect_action.trigger()
        return self.devices[-1]


def value(w: Window, name: str) -> str:
    """A value in the popup."""
    details = w.panel.details
    return details.values[[label.text() for label in details.names].index(name)].text()


def counters(w: Window) -> list[str]:
    return [value(w, name) for name in ("TX 0x600", "RX 0x601", "RX all")]


ADAPTER = ChannelInfo("PCAN_USBBUS1", "PCAN-USB", 1, True)
USED = ChannelInfo("PCAN_USBBUS2", "PCAN-USB", 255, False)


def test_without_the_adapter_nothing_is_opened(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [])
    w.window.project.can = CanConfig(channel="PCAN_USBBUS1", device_id=1)
    w.window.connect_action.trigger()
    assert "was not found" in "\n".join(w.window.command_panel.strip.notes)
    assert w.devices == []


def test_connecting_without_any_choice_asks_for_it(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [])
    asked: list[bool] = []
    monkeypatch.setattr(w.window, "edit_connection", lambda: asked.append(True))
    w.window.connect_action.trigger()
    assert asked == [True]


def test_channels_in_use_are_marked(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    d = Window(qtbot, monkeypatch, [ADAPTER, USED]).dialog()
    assert d.channels.itemText(1).endswith("(in use)")
    assert d.channels.itemText(0) == "PCAN_USBBUS1"
    assert "device ID 1" in d.channels.toolTip()


NETS = [
    NetInfo("Bench", 250_000, False, True),
    NetInfo("Virtual", 500_000, True, True),
    NetInfo("Away", 125_000, False, False),
]


def with_nets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nets, "_implementation", object())
    monkeypatch.setattr(connection_dialog, "list_nets", lambda: NETS)


def test_without_the_package_there_is_only_the_own_connection(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    d = w.dialog()
    assert not d.use_net.isVisible() and not d.nets.isVisible()
    assert d.use_own.isChecked() and d.channels.isEnabled()


def test_a_project_with_a_net_explains_the_missing_package(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.window.project.can = CanConfig(net="Bench")
    d = w.dialog()
    assert d.use_net.isVisible() and "--pcan-nets" in d.nets.placeholderText()
    w.apply(d)
    assert w.window.project.can.net == "Bench", "kept"
    monkeypatch.setattr(w.channel, "_open_net", nets.open_net)
    w.window.connect_action.trigger()
    qtbot.waitUntil(lambda: "--pcan-nets" in "\n".join(w.window.command_panel.strip.notes))


def test_a_wrong_folder_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nets, "_implementation", None)
    assert "there is no termy_nets.py" in nets.enable(tmp_path)
    (tmp_path / "termy_nets.py").write_text("import not_there")
    assert "could not be loaded" in nets.enable(tmp_path)
    assert str(tmp_path) not in sys.path
    assert not nets.enabled()
    assert nets.list_nets() == []


def test_the_file_of_the_folder_is_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nets, "_implementation", None)
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setitem(sys.modules, nets.MODULE, None)
    (tmp_path / "helper.py").write_text("NAMES = ['Bench']")
    (tmp_path / "termy_nets.py").write_text(
        "from helper import NAMES\nlist_nets = lambda: NAMES\nNetDevice = lambda name: 'opened ' + name\n"
    )
    assert nets.enable(tmp_path) == ""
    assert nets.list_nets() == ["Bench"]
    assert nets.open_net("Bench") == "opened Bench"


def test_nets_are_listed_and_used(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    with_nets(monkeypatch)
    w = Window(qtbot, monkeypatch, [ADAPTER])
    d = w.dialog()
    assert [d.nets.itemText(i) for i in range(3)] == [
        "Bench (250 kbit/s)",
        "Virtual (internal)",
        "Away (125 kbit/s, adapter not connected)",
    ]
    assert d.use_own.isChecked(), "as in the project"
    assert (d.nets.isEnabled(), d.channels.isEnabled(), d.bitrates.isEnabled()) == (False, True, True)
    d.use_net.click()
    assert (d.nets.isEnabled(), d.channels.isEnabled(), d.bitrates.isEnabled()) == (True, False, False)
    d.nets.setCurrentIndex(1)
    w.apply(d)
    w.connect()
    assert w.nets == ["Virtual"]
    assert "Connected to" in (tip := w.window.connection_status.details()) and "net Virtual" in tip
    assert load(w.window.file.path).project.can.net == "Virtual"
    w.window.disconnect_action.trigger()

    d = w.dialog()
    assert (d.use_net.isChecked(), d.nets.currentData()) == (True, "Virtual")
    d.use_own.click()
    w.apply(d)
    w.connect()
    assert w.opened == ("PCAN_USBBUS1", 250_000, 1)
    assert w.nets == ["Virtual"]


def test_an_existing_net_is_suggested_first(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    with_nets(monkeypatch)
    d = Window(qtbot, monkeypatch, []).dialog()
    assert (d.use_net.isChecked(), d.nets.currentData()) == (True, "Bench")


def test_a_missing_net_is_not_replaced_by_another(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    with_nets(monkeypatch)
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.window.project.can = CanConfig(net="Gone")
    d = w.dialog()
    assert (d.nets.currentIndex(), d.nets.placeholderText()) == (-1, "Gone not found")
    d.connect_button.click()
    assert "Gone not found" in d.error.text()
    w.apply(d)
    assert w.window.project.can.net == "Gone", "other settings can be changed meanwhile"


def test_connect_in_the_dialog(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    d = w.dialog()
    qtbot.keyClick(d.rx_id.edit, Qt.Key.Key_Return)
    assert d.connect_after
    with qtbot.waitSignal(w.channel.opened):
        w.window.set_connection(d)
    assert len(w.devices) == 1


def test_frames_failing_on_a_net_are_discarded(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """A device can know by itself that sending fails, without error frames."""
    w = Window(qtbot, monkeypatch, [])
    w.window.project.can = CanConfig(net="Bench")
    device = w.connect()
    device.ack_time = 0.1
    device.sending_fails = True
    w.window._send_at_once("motor start")
    qtbot.waitUntil(lambda: len(w.devices) == 2)
    assert w.nets == ["Bench", "Bench"]
    assert device.closed
    qtbot.waitUntil(lambda: "another program uses this net" in "\n".join(w.window.command_panel.strip.notes))


def test_bus_off_is_shown_and_reset_by_the_user(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    assert w.opened == ("PCAN_USBBUS1", 250_000, 1)
    device.incoming.put(frame(b"12345678"))
    qtbot.waitUntil(lambda: value(w, "RX all") == "1")
    strip = w.window.command_panel.strip
    assert strip.notes == []

    device.code = 0x10
    qtbot.waitUntil(lambda: len(strip.notes) == 1)
    assert "press Reset bus" in strip.notes[0]
    assert "Bus off" in w.panel.state_label.text()
    assert len(w.devices) == 1
    w.hover()
    assert w.panel.details.help.isVisible()
    assert len(w.devices) == 1, "hovering alone resets nothing"

    with qtbot.waitSignal(w.channel.was_reset):
        w.click(w.panel.details.reset_button)
    qtbot.waitUntil(lambda: "OK" in w.panel.state_label.text())
    assert len(w.devices) == 2
    assert not w.panel.details.help.isVisible()


def test_the_load_graph_is_only_in_the_popup(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """User, 2026-12-03: the status bar shows the load as text."""
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    qtbot.waitUntil(lambda: w.panel.load_label.text() == "0%")
    meters = w.panel.findChildren(can_status.LoadMeter)
    assert meters == [w.panel.details.meter]
    assert w.panel.details.meter.window() is w.panel.details


def test_disconnect_and_connect_again(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    w.window.disconnect_action.trigger()
    assert w.window.connect_action.isEnabled()
    assert w.devices[0].closed
    qtbot.waitUntil(lambda: w.panel.state_label.text() == "")
    w.connect()
    assert len(w.devices) == 2


def test_lost_adapter_is_reported(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect().code = 0x1400
    strip = w.window.command_panel.strip
    qtbot.waitUntil(lambda: len(strip.notes) == 1)
    assert "adapter is gone" in strip.notes[0]
    qtbot.waitUntil(w.window.connect_action.isEnabled)


def test_closing_the_window_releases_the_channel(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    w.window.close()
    assert device.closed


# ---------------------------------------------------------------------- one connection at a time


def test_the_connection_can_not_be_changed_while_connected(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    actions = w.window.connect_action, w.window.disconnect_action, w.window.connection_settings_action
    assert [a.isEnabled() for a in actions] == [True, False, True]
    w.connect()
    assert [a.isEnabled() for a in actions] == [False, True, False]
    assert w.window.connection_status.text() == "● CAN: Connected", "the rest is in the tooltip"
    assert "PCAN_USBBUS1, 250 kbit/s" in w.window.connection_status.details()
    w.window.disconnect_action.trigger()
    assert [a.isEnabled() for a in actions] == [True, False, True]
    assert "Not connected" in w.window.connection_status.text()


def test_failure_to_open_is_explained(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])

    def fail(channel: str, bitrate: int, device_id: int | None) -> FakeDevice:
        raise ValueError("no such channel")

    monkeypatch.setattr(w.channel, "_open_device", fail)
    w.window.connect_action.trigger()
    qtbot.waitUntil(lambda: "no such channel" in "\n".join(w.window.command_panel.strip.notes))
    qtbot.waitUntil(w.window.connect_action.isEnabled)


def test_commands_and_output_over_can(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    d = w.dialog()
    d.tx_id.setEditText("18DA10F1")
    d.tx_extended.setChecked(True)
    d.rx_id.setEditText("0x7FF")
    w.apply(d)
    device = w.connect()
    line = w.window.command_panel.input
    line.setText("motor start")
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert line.text() == ""
    assert [bytes(m.data) for m in device.sent] == [b"motor st", b"art\r"]
    assert {(m.arbitration_id, m.is_extended_id) for m in device.sent} == {(0x18DA10F1, True)}
    for part in (b"\x1b[2", b";3Hhe", b"llo"):
        device.incoming.put(frame(part, 0x7FF))
    device.incoming.put(frame(b"not ours", 0x600))
    qtbot.waitUntil(lambda: w.window._screen.text[1].strip() == "hello")


def test_bus_off_keeps_the_command(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect().code = 0x10
    qtbot.waitUntil(lambda: "Bus off" in w.panel.state_label.text())
    line = w.window.command_panel.input
    line.setText("motor start")
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert line.text() == "motor start"
    assert "Nothing was sent: bus off" in "\n".join(w.window.command_panel.strip.notes)


@pytest.mark.parametrize(
    ("text", "extended"), [("800", False), ("xyz", False), ("", False), ("20000000", True)]
)
def test_invalid_identifiers_are_explained(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, text: str, extended: bool
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    d = w.dialog()
    d.tx_id.setEditText(text)
    d.tx_extended.setChecked(extended)
    d.connect_button.click()
    assert "TX identifier" in d.error.text()
    assert d.isVisible()


def test_the_adapter_is_found_by_its_device_id(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    swapped = [
        ChannelInfo("PCAN_USBBUS1", "PCAN-USB", 255, True),
        ChannelInfo("PCAN_USBBUS2", "PCAN-USB", 1, True),
    ]
    monkeypatch.setattr(connection_dialog, "list_channels", lambda: swapped)
    assert w.dialog().channels.currentData() == "PCAN_USBBUS2"
    w.connect()
    assert w.opened == ("PCAN_USBBUS2", 250_000, 1)
    assert load(w.window.file.path).project.can.channel == "PCAN_USBBUS2"


@pytest.mark.parametrize(
    "left",
    [[USED], [ChannelInfo("PCAN_USBBUS1", "PCAN-USB", 255, True)], []],
    ids=["other channel", "same channel, other adapter", "none"],
)
def test_no_other_adapter_is_selected_when_one_is_gone(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, left: list[ChannelInfo]
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    monkeypatch.setattr(connection_dialog, "list_channels", lambda: left)
    w.window.connect_action.trigger()
    assert w.devices == []
    d = w.dialog()
    assert d.channels.currentIndex() == -1
    d.refresh()
    assert d.channels.currentIndex() == -1, "searching again does not choose another one either"
    monkeypatch.setattr(connection_dialog, "list_channels", lambda: [USED, ADAPTER])
    d.refresh()
    assert d.channels.currentData() == "PCAN_USBBUS1"


def test_with_equal_device_ids_the_channel_counts(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    same = [ChannelInfo(f"PCAN_USBBUS{i}", "PCAN-USB", 255, True) for i in (1, 2)]
    w = Window(qtbot, monkeypatch, same)
    d = w.dialog()
    d.channels.setCurrentIndex(1)
    w.apply(d)
    w.connect()
    assert w.opened == ("PCAN_USBBUS2", 250_000, 255)
    assert w.dialog().channels.currentData() == "PCAN_USBBUS2"


def test_the_bus_is_only_shown_for_can(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    assert w.panel.isVisible()
    assert w.panel.load_label.text() == ""
    w.connect()
    assert w.panel.load_label.text() == "0%"
    w.window.disconnect_action.trigger()
    qtbot.waitUntil(lambda: w.panel.load_label.text() == "")
    d = w.dialog()
    d.select(connection_dialog.TCP)
    w.apply(d)
    assert not w.panel.isVisible()


def test_frames_of_the_configured_identifiers_are_counted_and_can_be_reset(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    w.window.command_panel.input.setText("motor start")
    qtbot.keyClick(w.window.command_panel.input, Qt.Key.Key_Return)
    for can_id in (0x601, 0x123, 0x601):
        device.incoming.put(frame(b"1", can_id))
    qtbot.waitUntil(lambda: counters(w) == ["2", "2", "3"])
    assert (w.panel.counters.tx.text(), w.panel.counters.rx.text()) == ("TX 2", "RX 2"), "always shown"
    w.hover()
    assert all(label.toolTip() for label in w.panel.details.names + w.panel.details.values)
    w.click(w.panel.details.counters_button)
    qtbot.waitUntil(lambda: counters(w) == ["0", "0", "0"])
    device.incoming.put(frame(b"1", 0x601))
    qtbot.waitUntil(lambda: counters(w) == ["0", "1", "1"])
    assert len(w.devices) == 1, "the bus is not reset"


def test_the_details_go_away_and_never_take_the_focus(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    details = w.panel.details
    w.panel.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
    qtbot.wait(300)
    assert not details.isVisible(), "nothing to show without connection"
    w.connect()
    focus = QApplication.focusWidget()
    w.hover()
    assert QApplication.focusWidget() is focus
    w.panel.leaveEvent(QEvent(QEvent.Type.Leave))
    details.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
    qtbot.wait(600)
    assert details.isVisible(), "the mouse is in the popup"
    details.leaveEvent(QEvent(QEvent.Type.Leave))
    qtbot.waitUntil(lambda: not details.isVisible())
    w.hover()
    w.window.disconnect_action.trigger()
    qtbot.waitUntil(lambda: not details.isVisible())


def test_nothing_in_the_status_bar_moves(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """User, 2026-12-13: connecting, bus state, load and a selection change only the text of their field."""
    w = Window(qtbot, monkeypatch, [ADAPTER])
    window = w.window

    def places() -> list[object]:
        qtbot.wait(50)
        fields = (window.connection_status, w.panel, w.panel.counters.tx, w.panel.counters.rx)
        return [f.geometry() for f in (*fields, window._position_label, window._size_label)]

    before = places()
    device = w.connect()
    assert places() == before
    device.incoming.put(frame(b"some text"))
    window.terminal.select_all()
    window.terminal.setFocus()
    assert places() == before
    assert "selected" in window._selection_label.text()
    for state in BusState:
        w.panel._on_stats(BusStats(state=state, load=1.0, tx_frames=99_999, rx_own=5_000_000))
        for label in (w.panel.state_label, w.panel.load_label, w.panel.counters.tx, w.panel.counters.rx):
            assert label.sizeHint().width() <= label.width(), label.text()
        assert places() == before
    window.start_recording()
    window.toggle_pause_display()
    assert places() == before
    window.toggle_pause_display()
    window.runner.start(Script("Warm-up", (Step("status", 5000),) * 12), ["status"] * 12)
    assert window.runner.script and places() == before
    window.stop_script()
    window.stop_recording()


def test_lost_frames_are_reported_once(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """The status bar doesn't show them any more, but they must not go unnoticed."""
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    told: list[str] = []
    w.panel.problem.connect(told.append)
    for overruns in (1, 2, 3):
        w.panel._on_stats(BusStats(overruns=overruns))
    assert len(told) == 1 and "lost" in told[0]
    assert "lost" in "\n".join(w.window.command_panel.strip.notes)
    w.panel._on_stats(BusStats())  # counters reset
    w.panel._on_stats(BusStats(overruns=1))
    assert len(told) == 2


def test_pausing_and_snapshots_do_not_resize_the_window(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also with the bus and a recording in the status bar (user, 2026-12-12)."""
    w = Window(qtbot, monkeypatch, [ADAPTER])
    window = w.window
    w.connect()
    window.start_recording()
    qtbot.wait(50)

    def layout() -> list[object]:
        qtbot.wait(50)
        return [window.size(), window.terminal.geometry(), window.statusBar().height()]

    before = layout()
    window.toggle_pause_display()
    assert layout() == before
    assert window.banner.isVisible()
    button = window.banner_button
    assert button.width() > button.fontMetrics().horizontalAdvance(button.text()) + 8
    window.toggle_pause_display()
    window.take_snapshot()
    window.show_snapshot(window.snapshots.store.snapshots[0])
    assert layout() == before
    window.go_live()
    assert layout() == before
    window.stop_recording()


# ---------------------------------------------------------------------- identifiers


@pytest.mark.parametrize(
    ("typed", "extended", "shown", "valid"),
    [
        ("600", False, "0x600", True),
        ("0x7ff", False, "0x7FF", True),
        ("800", False, "0x800", True),
        ("20000000", False, "0x20000000", False),
        ("18da10f1", True, "0x18DA10F1", True),
        ("xyz", False, "xyz", False),
    ],
)
def test_identifiers_show_how_they_are_understood(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, typed: str, extended: bool, shown: str, valid: bool
) -> None:
    d = Window(qtbot, monkeypatch, [ADAPTER]).dialog()
    d.tx_extended.setChecked(extended)
    edit = d.tx_id.lineEdit()
    assert edit is not None
    edit.setText(typed)
    edit.editingFinished.emit()
    assert edit.text() == shown
    assert ("color" in edit.styleSheet()) is not valid
    assert "0x600" in d.tx_id.toolTip()


def test_extended_follows_the_identifier_until_the_user_selects_it(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = Window(qtbot, monkeypatch, [ADAPTER]).dialog()
    edit = d.tx_id.lineEdit()
    assert edit is not None
    extended = d.tx_extended

    def typed(text: str) -> bool:
        edit.selectAll()
        qtbot.keyClicks(edit, text)
        return extended.isChecked()

    assert [typed("0"), typed("7FF"), typed("800"), typed("18DA10F1"), typed("1")] == [
        False,
        False,
        True,
        True,
        False,
    ]
    extended.click()
    assert [typed("2"), typed("18DA10F1"), typed("3")] == [True, True, True]
    extended.click()
    assert [typed("4"), typed("800"), typed("5")] == [False, True, False]
    typed("800")
    extended.click()
    assert extended.isChecked(), "0x800 is never a standard identifier"
    assert typed("6") is False
    assert not d.rx_extended.isChecked()


def test_extended_selected_before_the_first_entry_stays(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = Window(qtbot, monkeypatch, [ADAPTER]).dialog()
    d.rx_id.setEditText("")
    d.rx_extended.click()
    edit = d.rx_id.lineEdit()
    assert edit is not None
    qtbot.keyClicks(edit, "12")
    assert d.rx_extended.isChecked()


def test_a_standard_number_that_is_extended_in_the_project_stays_so(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = Window(qtbot, monkeypatch, [ADAPTER]).dialog()
    d.show_can(CanConfig(tx_id=0x12, tx_extended=True, rx_id=0x18DA10F1, rx_extended=True))
    for box in (d.tx_id, d.rx_id):
        edit = box.lineEdit()
        assert edit is not None
        edit.selectAll()
        qtbot.keyClicks(edit, "34")
    assert (d.tx_extended.isChecked(), d.rx_extended.isChecked()) == (True, False)


def test_used_identifiers_are_offered_again(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    for text, extended in (("0x18DA10F1", True), ("0x123", False)):
        d = w.dialog()
        d.tx_id.setEditText(text)
        d.tx_extended.setChecked(extended)
        w.apply(d)
        w.connect()
        w.window.disconnect_action.trigger()
    again = MainWindow(PcanChannel(w._open))
    qtbot.addWidget(again)
    d = again.connection_dialog()
    qtbot.addWidget(d)
    box = d.tx_id
    assert [box.itemText(i) for i in range(box.count())] == ["0x123", "0x18DA10F1 ext"]
    assert box.currentText() == "0x123"
    box.activated.emit(1)
    assert (box.currentText(), d.tx_extended.isChecked()) == ("0x18DA10F1", True)
    again.close()


class Ids:
    """The TX field with three identifiers used before; 0x600 is stored in the project."""

    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
        self.w = Window(qtbot, monkeypatch, [ADAPTER])
        self.qtbot = qtbot
        self.dialog = self.w.dialog()
        self.box, self.extended = self.dialog.tx_id, self.dialog.tx_extended
        self.dialog.set_identifiers(["0x18DA10F1 ext", "0x123", "0x12 ext"], [])
        qtbot.waitUntil(self.dialog.isActiveWindow)
        self.box.setFocus()

    def press(self, key: Qt.Key, modifier: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> str:
        self.qtbot.keyClick(self.box, key, modifier)
        return self.shown

    @property
    def shown(self) -> str:
        return self.box.currentText() + (" ext" if self.extended.isChecked() else "")

    def type(self, text: str) -> None:
        self.box.edit.selectAll()
        self.qtbot.keyClicks(self.box.edit, text)


@pytest.fixture
def ids(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> Ids:
    return Ids(qtbot, monkeypatch)


def test_up_and_down_go_through_the_used_identifiers(ids: Ids) -> None:
    up, down = Qt.Key.Key_Up, Qt.Key.Key_Down
    assert ids.press(down) == "0x600"
    assert [ids.press(up) for _ in range(4)] == ["0x18DA10F1 ext", "0x123", "0x12 ext", "0x12 ext"]
    assert [ids.press(down) for _ in range(4)] == ["0x123", "0x18DA10F1 ext", "0x600", "0x600"]
    ids.press(up)
    assert ids.press(Qt.Key.Key_Escape) == "0x600"
    ids.type("7")
    assert [ids.press(up), ids.press(down)] == ["0x600", "7"], "what was typed comes back"
    assert ids.w.window.project.can.tx_id == 0x600, "nothing is stored before OK"


def test_a_selected_ext_comes_back_with_what_was_typed(ids: Ids) -> None:
    ids.type("123")
    ids.extended.click()
    ids.box.setFocus()
    assert ids.shown == "0x123 ext"
    # 0x600 stays in the list: it is the one loaded with the project.
    assert [ids.press(Qt.Key.Key_Up) for _ in range(3)] == ["0x600", "0x18DA10F1 ext", "0x123"]
    assert ids.press(Qt.Key.Key_Escape) == "0x123 ext"
    ids.type("5")
    assert ids.shown == "5 ext", "it stays selected"


def test_an_identifier_found_with_the_keys_is_stored(ids: Ids) -> None:
    ids.press(Qt.Key.Key_Up)
    ids.press(Qt.Key.Key_Up)
    ids.press(Qt.Key.Key_Up)
    ids.w.apply(ids.dialog)
    can = ids.w.window.project.can
    assert (can.tx_id, can.tx_extended) == (0x12, True)


def test_tab_completes_identifiers(ids: Ids) -> None:
    tab = Qt.Key.Key_Tab
    ids.type("1")
    assert [ids.press(tab) for _ in range(4)] == ["0x18DA10F1 ext", "0x123", "0x12 ext", "0x18DA10F1 ext"]
    assert ids.press(Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier) == "0x12 ext"
    assert ids.press(Qt.Key.Key_Escape) == "1"
    ids.type("da1")
    assert ids.press(tab) == "0x18DA10F1 ext"
    assert QApplication.focusWidget() in (ids.box, ids.box.edit)
    ids.press(tab)
    assert QApplication.focusWidget() not in (ids.box, ids.box.edit), "nothing left to complete"


def test_tab_moves_the_focus_if_nothing_matches_or_was_typed(ids: Ids) -> None:
    ids.press(Qt.Key.Key_Tab)
    assert QApplication.focusWidget() not in (ids.box, ids.box.edit)
    ids.box.setFocus()
    ids.type("77")
    ids.press(Qt.Key.Key_Tab)
    assert QApplication.focusWidget() not in (ids.box, ids.box.edit)
    assert ids.box.currentText() == "0x77"


def _bold(ids: Ids) -> list[str]:
    fonts = [
        (ids.box.itemText(i), ids.box.itemData(i, Qt.ItemDataRole.FontRole)) for i in range(ids.box.count())
    ]
    return [text for text, font in fonts if font and font.bold()]


def test_the_identifier_as_loaded_is_highlighted(ids: Ids) -> None:
    assert _bold(ids) == ["0x600"], "also if it was never used"
    assert ids.box.edit.font().bold()
    ids.press(Qt.Key.Key_Up)
    assert not ids.box.edit.font().bold()
    ids.press(Qt.Key.Key_Down)
    assert ids.box.edit.font().bold()
    ids.extended.setChecked(True)
    assert not ids.box.edit.font().bold(), "0x600 extended is another one"
    ids.extended.setChecked(False)
    assert ids.box.edit.font().bold()


def test_a_changed_identifier_is_saved_but_not_bold(ids: Ids, tmp_path: Path) -> None:
    """Bold is what the project was loaded with; saving doesn't change that (user, 2026-12-03)."""
    window = ids.w.window

    def reopened() -> tuple[list[str], bool]:
        ids.dialog = ids.w.dialog()
        ids.box = ids.dialog.tx_id
        return _bold(ids), ids.box.edit.font().bold()

    ids.type("123")
    ids.w.apply(ids.dialog)
    assert load(window.file.path).project.can.tx_id == 0x123, "saved at once"
    assert reopened() == (["0x600"], False)
    window.save_project()
    assert reopened() == (["0x600"], False)
    window.save_as(tmp_path / "copy.termy")
    assert reopened() == (["0x600"], False)

    window.open_project(tmp_path / "copy.termy")
    assert reopened() == (["0x123"], True), "another project was loaded"


def test_settings_belong_to_the_project(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    first = tmp_path / "first.termy"
    w.window.save_as(first)
    d = w.dialog()
    d.tx_id.setEditText("18DA10F1")
    d.tx_extended.setChecked(True)
    d.rx_id.setEditText("7A1")
    d.bitrates.setCurrentIndex(d.bitrates.findData(125_000))
    d.channels.setCurrentIndex(1)
    w.apply(d)
    w.window.new_project(tmp_path / "second.termy")
    d = w.dialog()
    assert (d.tx_id.currentText(), d.tx_extended.isChecked()) == ("0x600", False)
    assert d.bitrates.currentData() == 250_000
    w.window.open_project(first)
    d = w.dialog()
    assert (d.tx_id.currentText(), d.tx_extended.isChecked()) == ("0x18DA10F1", True)
    assert d.rx_id.currentText() == "0x7A1"
    assert d.bitrates.currentData() == 125_000
    assert d.channels.currentData() == "PCAN_USBBUS2"


def test_invalid_input_in_the_other_tab_is_ignored(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    d = w.dialog()
    d.tx_id.setEditText("nonsense")
    d.select(connection_dialog.TCP)
    d.host.setText("ecu")
    w.apply(d)
    project = load(w.window.file.path).project
    assert (project.transport, project.tcp.host) == ("tcp", "ecu")
    assert project.can.tx_id == 0x600


def test_cancel_changes_nothing(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    before = w.window.project.can
    monkeypatch.setattr(ConnectionDialog, "exec", lambda d: d.tx_id.setEditText("123") or 0)
    w.window.edit_connection()
    assert w.window.project.can == before
