"""The whole window against the demo device."""

from __future__ import annotations

import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from termy.transport.base import State
from termy.ui import can_panel
from termy.ui.main_window import MainWindow

DEMO = Path(__file__).parent.parent / "tools" / "demo_device.py"


@pytest.fixture(scope="module")
def demo_port() -> Iterator[int]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen([sys.executable, str(DEMO), str(port)], stdout=subprocess.PIPE, text=True)
    assert process.stdout is not None
    assert "demo device" in process.stdout.readline()
    yield port
    process.terminate()
    process.wait()


class Window:
    def __init__(self, qtbot: QtBot, port: int) -> None:
        self.qtbot = qtbot
        self.window = MainWindow()
        qtbot.addWidget(self.window)
        self.window.port.setValue(port)
        self.window.show()
        self.input = self.window.command_panel.input
        self.feedback = self.window.command_panel.feedback

    @property
    def text(self) -> str:
        return "\n".join(self.window._screen.text)

    def connect(self) -> None:
        self.qtbot.mouseClick(self.window.connect_button, Qt.MouseButton.LeftButton)
        self.qtbot.waitUntil(lambda: self.window.controller.state is State.CONNECTED)
        self.qtbot.waitUntil(lambda: "Temperature" in self.text)

    def command(self, text: str) -> None:
        self.input.setText(text)
        self.qtbot.keyClick(self.input, Qt.Key.Key_Return)


@pytest.fixture
def window(qtbot: QtBot, demo_port: int, monkeypatch: pytest.MonkeyPatch) -> Iterator[Window]:
    monkeypatch.setattr(can_panel, "list_channels", lambda: [])
    window = Window(qtbot, demo_port)
    yield window
    window.window.close()


def test_command_and_reply(window: Window) -> None:
    window.connect()
    window.command("version")
    window.qtbot.waitUntil(lambda: "demo ECU 1.0.0" in window.text)
    assert window.input.text() == ""
    window.command("digital_in set enable 5")
    window.qtbot.waitUntil(lambda: "ok enable = 5" in window.text)


def test_unsent_command_is_kept_and_explained(window: Window) -> None:
    window.command("motor start")
    assert window.input.text() == "motor start"
    assert window.feedback.isVisible()
    assert "Nothing was sent" in window.feedback.text()


def test_fields_update_while_the_frame_stays(window: Window) -> None:
    window.connect()
    window.command("motor start")
    window.qtbot.waitUntil(lambda: "RUNNING" in window.text)
    assert "Uptime" in window.text
    assert "─" in window.text


def test_selection_survives_updating_fields(window: Window) -> None:
    window.connect()
    terminal = window.window.terminal
    terminal.selection.start((3, 4))
    terminal.selection.extend((3, 10))
    before = window.text
    window.qtbot.waitUntil(lambda: window.text != before)
    assert terminal.selection.text == "Uptime"


def test_incoming_data_never_takes_the_focus(window: Window) -> None:
    window.connect()
    window.input.setFocus()
    window.qtbot.waitUntil(lambda: QApplication.focusWidget() is window.input)
    window.command("page log")
    window.qtbot.waitUntil(lambda: "tick" in window.text)
    assert QApplication.focusWidget() is window.input
    window.command("page main")


def test_flood_arrives_completely(window: Window) -> None:
    window.connect()
    window.command("flood 200")
    window.qtbot.waitUntil(lambda: "flood done" in window.text, timeout=30_000)


def test_ctrl_l_clears_the_terminal(window: Window) -> None:
    window.connect()
    window.window.controller.disconnect_from()
    window.qtbot.keyClick(window.input, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
    assert window.text.strip() == ""


def test_line_endings(window: Window, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(window.window.controller, "send", lambda text: bool(sent.append(text)) or True)
    for name in ("None", "CR", "LF", "CRLF"):
        window.window.command_panel.line_ending.setCurrentText(name)
        window.command(" x ")
    assert sent == [" x ", " x \r", " x \n", " x \r\n"]


def test_disconnect_and_connect_again(window: Window) -> None:
    window.connect()
    window.qtbot.mouseClick(window.window.connect_button, Qt.MouseButton.LeftButton)
    assert window.window.controller.state is State.DISCONNECTED
    assert window.window.connect_button.text() == "Connect"
    window.connect()


def test_invalid_host_is_explained(window: Window) -> None:
    window.window.host.setText(" ")
    window.window.connect_button.click()
    assert "host" in window.feedback.text()
