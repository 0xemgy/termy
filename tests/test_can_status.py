from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import QApplication, QPushButton
from pytestqt.qtbot import QtBot

from termy.core.project import CanConfig, load
from termy.transport import pcan
from termy.transport.pcan import ChannelInfo, PcanChannel
from termy.ui import can_status, connection_bar
from termy.ui.main_window import MainWindow
from test_pcan import FakeDevice, frame


class Window:
    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, channels: list[ChannelInfo]) -> None:
        monkeypatch.setattr(pcan, "TICK", 0.03)
        monkeypatch.setattr(connection_bar, "list_channels", lambda: channels)
        self.devices: list[FakeDevice] = []
        self.channel = PcanChannel(self._open)
        self.window = MainWindow(self.channel)
        self.panel = self.window.can_status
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

    def hover(self) -> None:
        """Move the mouse over the bus in the status bar."""
        self.panel.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
        self.qtbot.waitUntil(self.panel.details.isVisible)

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
    assert w.bar.channels.itemText(0) == "PCAN_USBBUS1"
    assert "device ID 1" in w.bar.channels.toolTip()


def test_connecting_is_possible_in_a_narrow_window(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.window.setMinimumWidth(0)
    w.window.terminal.setMinimumWidth(0)
    w.window.resize(400, 500)
    qtbot.wait(50)
    assert w.bar.connect_button.isVisible()
    assert w.bar.connect_button.geometry().right() < w.bar.width()


def test_bus_off_is_shown_and_reset_by_the_user(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    assert w.opened == ("PCAN_USBBUS1", 250_000, 1)
    device.incoming.put(frame(b"12345678"))
    qtbot.waitUntil(lambda: "RX all 1" in w.panel.counters.text())
    feedback = w.window.command_panel.feedback
    assert not feedback.isVisible()

    device.code = 0x10
    qtbot.waitUntil(feedback.isVisible)
    assert "press Reset bus" in feedback.text()
    assert "Bus off" in w.panel.state_label.text()
    assert "hover to reset" in w.panel.state_label.text()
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
    qtbot.waitUntil(lambda: "load" in w.panel.load_label.text())
    meters = w.panel.findChildren(can_status.LoadMeter)
    assert meters == [w.panel.details.meter]
    assert w.panel.details.meter.window() is w.panel.details


def test_disconnect_and_connect_again(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.connect()
    w.click(w.bar.connect_button)
    qtbot.waitUntil(lambda: w.bar.connect_button.text() == "Connect")
    assert w.devices[0].closed
    qtbot.waitUntil(lambda: not w.panel.counters.isVisible())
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
    assert "CAN: connected to PCAN_USBBUS1, 250 kbit/s" in w.window._connection_summary.text()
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
    w.bar.tx_id.setEditText("18DA10F1")
    w.bar.tx_extended.setChecked(True)
    w.bar.rx_id.setEditText("0x7FF")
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
    assert "Nothing was sent: bus off" in w.window.command_panel.feedback.text()


@pytest.mark.parametrize(
    ("text", "extended"), [("800", False), ("xyz", False), ("", False), ("20000000", True)]
)
def test_invalid_identifiers_are_explained(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, text: str, extended: bool
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.bar.tx_id.setEditText(text)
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


def test_the_bus_is_only_shown_for_can(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    assert w.panel.isVisible()
    assert not w.panel.counters.isVisible()
    w.connect()
    assert w.panel.counters.isVisible()
    w.click(w.bar.connect_button)
    qtbot.waitUntil(lambda: not w.panel.counters.isVisible())
    w.bar.select(connection_bar.TCP)
    qtbot.waitUntil(lambda: not w.panel.isVisible())


def test_frames_of_the_configured_identifiers_are_counted_and_can_be_reset(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    device = w.connect()
    w.window.command_panel.input.setText("motor start")
    qtbot.keyClick(w.window.command_panel.input, Qt.Key.Key_Return)
    for can_id in (0x601, 0x123, 0x601):
        device.incoming.put(frame(b"1", can_id))
    qtbot.waitUntil(lambda: w.panel.counters.text() == "TX 2  RX 2  RX all 3")
    w.hover()
    details = w.panel.details.text.text()
    assert "RX 0x601" in details and "2 received" in details and "3 received with any" in details
    w.click(w.panel.details.counters_button)
    qtbot.waitUntil(lambda: w.panel.counters.text() == "TX 0  RX 0  RX all 0")
    device.incoming.put(frame(b"1", 0x601))
    qtbot.waitUntil(lambda: w.panel.counters.text() == "TX 0  RX 1  RX all 1")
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
    w.click(w.bar.connect_button)
    qtbot.waitUntil(lambda: not details.isVisible())


def test_the_bus_replaces_the_hints(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    assert w.window._hint.isVisible()
    w.connect()
    qtbot.waitUntil(lambda: not w.window._hint.isVisible())
    w.click(w.bar.connect_button)
    qtbot.waitUntil(w.window._hint.isVisible)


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
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.bar.tx_extended.setChecked(extended)
    edit = w.bar.tx_id.lineEdit()
    assert edit is not None
    edit.setText(typed)
    edit.editingFinished.emit()
    assert edit.text() == shown
    assert ("color" in edit.styleSheet()) is not valid
    assert "0x600" in w.bar.tx_id.toolTip()


def test_extended_follows_the_identifier_until_the_user_selects_it(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    edit = w.bar.tx_id.lineEdit()
    assert edit is not None
    extended = w.bar.tx_extended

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
    assert not w.bar.rx_extended.isChecked()


def test_extended_selected_before_the_first_entry_stays(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.bar.rx_id.setEditText("")
    w.bar.rx_extended.click()
    edit = w.bar.rx_id.lineEdit()
    assert edit is not None
    qtbot.keyClicks(edit, "12")
    assert w.bar.rx_extended.isChecked()


def test_a_standard_number_that_is_extended_in_the_project_stays_so(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.bar.show_can(CanConfig(tx_id=0x12, tx_extended=True, rx_id=0x18DA10F1, rx_extended=True))
    for box in (w.bar.tx_id, w.bar.rx_id):
        edit = box.lineEdit()
        assert edit is not None
        edit.selectAll()
        qtbot.keyClicks(edit, "34")
    assert (w.bar.tx_extended.isChecked(), w.bar.rx_extended.isChecked()) == (True, False)


def test_used_identifiers_are_offered_again(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    for text, extended in (("0x18DA10F1", True), ("0x123", False)):
        w.bar.tx_id.setEditText(text)
        w.bar.tx_extended.setChecked(extended)
        w.connect()
        w.click(w.bar.connect_button)
        qtbot.waitUntil(lambda: w.bar.connect_button.text() == "Connect")
    again = MainWindow(PcanChannel(w._open))
    qtbot.addWidget(again)
    box = again.connection.tx_id
    assert [box.itemText(i) for i in range(box.count())] == ["0x123", "0x18DA10F1 ext"]
    assert box.currentText() == "0x123"
    box.activated.emit(1)
    assert (box.currentText(), again.connection.tx_extended.isChecked()) == ("0x18DA10F1", True)
    again.close()


class Ids:
    """The TX field with three identifiers used before; 0x600 is stored in the project."""

    def __init__(self, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
        self.w = Window(qtbot, monkeypatch, [ADAPTER])
        self.qtbot = qtbot
        self.box, self.extended = self.w.bar.tx_id, self.w.bar.tx_extended
        self.w.bar.set_identifiers(["0x18DA10F1 ext", "0x123", "0x12 ext"], [])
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
    assert ids.w.window.project.can.tx_id == 0x600, "nothing is stored before leaving the field"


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


def test_an_identifier_found_with_the_keys_is_stored_when_leaving(ids: Ids) -> None:
    ids.press(Qt.Key.Key_Up)
    ids.press(Qt.Key.Key_Up)
    ids.press(Qt.Key.Key_Up)
    ids.w.window.command_panel.input.setFocus()
    ids.qtbot.waitUntil(lambda: ids.w.window.project.can.tx_id == 0x12)
    assert ids.w.window.project.can.tx_extended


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
    """Bold is what the project was loaded with; autosave and Ctrl+S don't change that (user, 2026-12-03)."""
    window = ids.w.window
    ids.type("123")
    ids.press(Qt.Key.Key_Tab)
    window.command_panel.input.setFocus()
    ids.qtbot.waitUntil(lambda: window.project.can.tx_id == 0x123)
    assert load(window.file.path).project.can.tx_id == 0x123, "saved at once"
    assert _bold(ids) == ["0x600"]
    assert not ids.box.edit.font().bold()
    window.save_project()
    assert _bold(ids) == ["0x600"]
    window.save_as(tmp_path / "copy.termy")
    assert _bold(ids) == ["0x600"]
    assert not ids.box.edit.font().bold()

    window.open_project(tmp_path / "copy.termy")
    assert _bold(ids) == ["0x123"], "another project was loaded"
    assert ids.box.edit.font().bold()


def test_settings_belong_to_the_project_without_connecting(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER, USED])
    first = tmp_path / "first.termy"
    w.window.save_as(first)
    w.bar.tx_id.setEditText("18DA10F1")
    w.bar.tx_extended.setChecked(True)
    w.bar.rx_id.setEditText("7A1")
    w.bar.bitrates.setCurrentIndex(w.bar.bitrates.findData(125_000))
    w.bar.channels.setCurrentIndex(1)
    w.window.save_project()
    w.window.new_project(tmp_path / "second.termy")
    assert (w.bar.tx_id.currentText(), w.bar.tx_extended.isChecked()) == ("0x600", False)
    assert w.bar.bitrates.currentData() == 250_000
    w.window.open_project(first)
    assert (w.bar.tx_id.currentText(), w.bar.tx_extended.isChecked()) == ("0x18DA10F1", True)
    assert w.bar.rx_id.currentText() == "0x7A1"
    assert w.bar.bitrates.currentData() == 125_000
    assert w.bar.channels.currentData() == "PCAN_USBBUS2"
    assert w.bar.kind == connection_bar.CAN


@pytest.mark.parametrize("leave", ["open", "close"])
def test_unsaved_settings_are_not_lost(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, leave: str
) -> None:
    w = Window(qtbot, monkeypatch, [ADAPTER])
    w.window.save_as(tmp_path / "first.termy")
    w.bar.rx_id.setEditText("7A1")
    w.bar.tx_id.setEditText("nonsense")
    w.bar.bitrates.setCurrentIndex(w.bar.bitrates.findData(125_000))
    w.bar.select(connection_bar.TCP)
    w.bar.host.setText("ecu")
    if leave == "open":
        w.window.new_project(tmp_path / "second.termy")
    else:
        w.window.close()
    project = load(tmp_path / "first.termy").project
    assert (project.transport, project.tcp.host) == ("tcp", "ecu")
    assert (project.can.tx_id, project.can.rx_id) == (0x600, 0x601), "invalid input is not stored"
