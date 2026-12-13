"""The whole window against the demo device."""

from __future__ import annotations

import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from termy.core.project import TcpConfig
from termy.transport.base import State
from termy.ui.counters import short_count, size_text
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
    def __init__(self, qtbot: QtBot, port: int, project: Path | None = None) -> None:
        self.qtbot = qtbot
        self.window = MainWindow(project_path=project)
        qtbot.addWidget(self.window)
        self.window.project.transport = "tcp"
        self.window.project.tcp = TcpConfig("127.0.0.1", port)
        self.window.show()
        self.input = self.window.command_panel.input

    @property
    def text(self) -> str:
        return "\n".join(self.window._screen.text)

    def connect(self) -> None:
        self.window.connect_action.trigger()
        self.qtbot.waitUntil(lambda: self.window.controller.state is State.CONNECTED)
        self.qtbot.waitUntil(lambda: "Temperature" in self.text)

    def command(self, text: str) -> None:
        self.input.setText(text)
        self.qtbot.keyClick(self.input, Qt.Key.Key_Return)


@pytest.fixture
def window(qtbot: QtBot, demo_port: int, monkeypatch: pytest.MonkeyPatch) -> Iterator[Window]:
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
    assert "Nothing was sent" in window.window.command_panel.strip.notes[-1]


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
        window.window.project.line_ending = name
        window.command(" x ")
    assert sent == [" x ", " x \r", " x \n", " x \r\n"]


def test_no_control_characters_are_offered(window: Window) -> None:
    """Removed (user, 2026-12-03)."""
    texts = {a.text() for a in window.window.findChildren(QAction)}
    assert not any("Control Character" in t or "ETX" in t for t in texts)


def test_disconnect_and_connect_again(window: Window) -> None:
    window.connect()
    window.window.disconnect_action.trigger()
    assert window.window.controller.state is State.DISCONNECTED
    assert window.window.connect_action.isEnabled()
    assert not window.window.disconnect_action.isEnabled()
    window.connect()


def test_invalid_host_is_explained(window: Window) -> None:
    dialog = window.window.connection_dialog()
    window.qtbot.addWidget(dialog)
    dialog.host.setText(" ")
    dialog.ok_button.click()
    assert "host" in dialog.error.text()
    assert dialog.result() == 0


# ---------------------------------------------------------------------- project


def test_quick_add_history_and_connection_survive_a_restart(
    qtbot: QtBot, demo_port: int, monkeypatch: pytest.MonkeyPatch, termy_home: Path
) -> None:
    first = Window(qtbot, demo_port)
    first.connect()
    first.window.project.line_ending = "LF"
    first.command("digital_in set enable 7")
    qtbot.waitUntil(lambda: "ok enable = 7" in first.text)
    qtbot.keyClick(first.input, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert "Added to the catalog" in first.window.statusBar().currentMessage()
    qtbot.keyClick(first.input, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert "already in the catalog" in first.window.command_panel.strip.notes[-1]
    first.window.close()

    assert (termy_home / "default.termy").exists()
    second = MainWindow()
    qtbot.addWidget(second)
    assert [c.command for c in second.file.project.commands] == ["digital_in set enable 7"]
    assert second.command_panel.input.history.commands == ["digital_in set enable 7"]
    assert second.project.line_ending == "LF"
    assert second.project.tcp.port == demo_port
    second.close()


def test_project_settings_are_used(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "bench.termy"
    path.write_text(
        '{"schema": "termy-project", "version": 2, "name": "Bench", "terminal": {"cols": 40, "rows": 10},'
        '"commands": [{"command": "version", "alias": "v"}]}'
    )
    window = MainWindow(project_path=path)
    qtbot.addWidget(window)
    assert (window._screen.cols, window._screen.rows) == (40, 10)
    assert window.windowTitle().startswith("bench.termy")
    assert [c.alias for c in window.command_panel.input.catalog()] == ["v"]
    window.close()


@pytest.mark.parametrize(
    "content", ["no json", '{"schema": "termy-project", "version": 2, "terminal": {"rows": "x"}}']
)
def test_bad_project_is_explained_and_not_connected(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    path = tmp_path / "bad.termy"
    path.write_text(content)
    window = MainWindow(project_path=path)
    qtbot.addWidget(window)
    assert "bad.termy" in "\n".join(window.command_panel.strip.notes)
    window.connect_action.trigger()
    assert "Correct the project file" in "\n".join(window.command_panel.strip.notes)
    assert window.controller.state is State.DISCONNECTED
    assert path.read_text() == content
    window.close()


def test_traffic_is_in_the_tooltip_of_the_connection(window: Window) -> None:
    """User, 2026-12-13 (D40): the status bar only says whether there is a connection."""
    status = window.window.connection_status
    assert "Received" not in status.details()
    window.connect()
    window.command("help")
    traffic = window.window.controller.traffic
    assert traffic.sent == len("help\r") and traffic.received > 0
    assert status.text() == "● TCP/IP: Connected"
    details = status.details()
    for text in ("127.0.0.1:", "Connected for", "00:00:0", "Sent", "5 B", "Received", "Receive rate"):
        assert text in details
    window.qtbot.waitUntil(lambda: status._rate > 0)
    assert status.counters.tx.text() == "TX 5 B" and status.counters.rx.text() != "RX 0 B"
    window.window.disconnect_action.trigger()
    assert status.text() == "○ TCP/IP: Not connected" and not status._timer.isActive()
    window.connect()
    assert window.window.controller.traffic.sent == 0, "counted for each connection"


def test_sizes_are_short() -> None:
    sizes = [size_text(n) for n in (0, 999, 1000, 999_949, 999_950, 12_345_678)]
    assert sizes == ["0 B", "999 B", "1.0 kB", "999.9 kB", "1.0 MB", "12.3 MB"]
    assert [short_count(n) for n in (0, 99_999, 100_000, 999_999, 1_234_567)] == [
        "0",
        "99999",
        "100k",
        "999k",
        "1.2M",
    ]
