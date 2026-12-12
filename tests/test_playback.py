"""Recording in the controller, the player, and both in the window."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QGuiApplication
from pytestqt.qtbot import QtBot

from termy.core.commands import Catalog, Command
from termy.core.project import Project, ProjectFile, SnapshotConfig
from termy.core.recording import Recording, load_recording
from termy.core.scripts import Script, Step
from termy.core.snapshots import SnapshotStore
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot
from termy.transport.base import CanFrame, RxChunk, State, Transport
from termy.ui import controller, main_window
from termy.ui.controller import Controller
from termy.ui.main_window import MainWindow
from termy.ui.player import Player, format_time


class Device(Transport):
    """Connected at once; the test plays the device."""

    def open(self) -> None:
        self._set_state(State.CONNECTED)

    def close(self) -> None:
        self._set_state(State.DISCONNECTED)

    def send(self, data: bytes) -> bool:
        return True

    def says(self, data: bytes, frames: tuple[CanFrame, ...] = ()) -> None:
        self.received.emit(RxChunk(data, frames=frames))


class Rig:
    def __init__(self, qtbot: QtBot, tmp_path: Path) -> None:
        self.qtbot = qtbot
        self.path = tmp_path / "a.termyrec"
        self.screen = Screen(20, 5)
        self.controller = Controller(self.screen)
        self.errors: list[str] = []
        self.controller.error.connect(self.errors.append)
        self.device = Device()
        self.controller.connect_to(self.device)

    def start(self, **snapshots: Any) -> None:
        header = {"terminal": {"cols": self.screen.cols, "rows": self.screen.rows}}
        assert self.controller.start_recording(self.path, header, SnapshotConfig(**snapshots))

    def stop(self) -> Recording:
        self.controller.stop_recording()
        return load_recording(self.path)


@pytest.fixture
def rig(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    monkeypatch.setattr(controller, "_TICK_MS", 20)
    rig = Rig(qtbot, tmp_path)
    yield rig
    rig.controller.stop_recording()


def kinds(recording: Recording) -> list[str]:
    return [e["e"] for e in recording.events]


def whys(recording: Recording) -> list[str]:
    return [recording.events[i]["why"] for i in recording.snapshots]


# ---------------------------------------------------------------------- recording


def test_everything_is_recorded_in_order(rig: Rig) -> None:
    rig.controller.configure("utf-8", local_echo=True)
    rig.start(idle_ms=0)
    rig.device.says(b"\x1b[2J\xff\x00", (CanFrame(0x601, True, 1.25, b"\x1b[2J\xff\x00"),))
    assert rig.controller.send("motor start\r\n")
    recording = rig.stop()
    assert kinds(recording) == ["state", "rx", "tx", "echo"]
    rx = recording.events[1]
    assert rx["d"].encode("latin-1") == b"\x1b[2J\xff\x00"
    assert rx["can"] == [["0x601", True, 1.25, "1b5b324aff00"]]
    assert recording.events[2]["d"] == "motor start\r\n"
    assert recording.header["encoding"] == "utf-8"


def test_nothing_is_recorded_without_recording(rig: Rig) -> None:
    rig.device.says(b"x")
    rig.controller.take_snapshot()
    rig.controller.pause_recording()
    rig.controller.resume_recording()
    assert not rig.path.exists()


def test_snapshot_before_a_clear_shows_the_finished_screen(rig: Rig) -> None:
    rig.start(idle_ms=0)
    rig.device.says(b"finished\x1b[2J\x1b[Hnew")
    recording = rig.stop()
    assert whys(recording) == ["clear"]
    assert recording.events[recording.snapshots[0]]["screen"]["lines"][0] == [["finished"]]
    assert kinds(recording)[:3] == ["state", "rx", "snap"]


def test_marker_snapshot_is_exact(rig: Rig) -> None:
    rig.start(idle_ms=0, marker=r"\x1b[6n")
    rig.device.says(b"one\x1b[6")
    rig.device.says(b"n\x1b[Htwo")
    recording = rig.stop()
    assert whys(recording) == ["marker"]
    assert recording.events[recording.snapshots[0]]["screen"]["lines"][0] == [["one"]]


def test_idle_snapshot_once(rig: Rig) -> None:
    rig.start(idle_ms=40)
    rig.device.says(b"text")
    rig.qtbot.wait(300)
    assert whys(rig.stop()) == ["idle"]


def test_unchanged_and_empty_screens_give_no_automatic_snapshot(rig: Rig) -> None:
    rig.start(idle_ms=40)
    rig.device.says(b"\x1b[H")
    rig.qtbot.wait(150)
    rig.device.says(b"text")
    rig.qtbot.wait(150)
    rig.device.says(b"\x1b[Htext")
    rig.qtbot.wait(150)
    rig.controller.take_snapshot()
    assert whys(rig.stop()) == ["idle", "manual"]


def test_a_pause_is_bridged_by_the_whole_state(rig: Rig) -> None:
    rig.start(idle_ms=0)
    rig.device.says(b"a")
    rig.controller.pause_recording()
    rig.device.says(b"\x1b[31mb\x1b[2")
    rig.controller.take_snapshot()
    rig.controller.resume_recording()
    rig.device.says(b";3Hc")
    recording = rig.stop()
    assert kinds(recording) == ["state", "rx", "pause", "resume", "state", "rx"]
    player = Player(recording)
    player.seek(99)
    assert dump_snapshot(player.screen) == dump_snapshot(rig.screen)


def test_an_unwritable_place_is_reported(rig: Rig, tmp_path: Path) -> None:
    (tmp_path / "file").write_text("")
    assert not rig.controller.start_recording(tmp_path / "file" / "x", {}, SnapshotConfig())
    assert "can't be written" in rig.errors[0]
    assert rig.controller.recorder is None


def test_a_full_disk_ends_the_recording_but_not_the_terminal(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.start(idle_ms=0)
    recorder = rig.controller.recorder
    assert recorder is not None

    def fail(*_: object, **__: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(recorder, "data", fail)
    rig.device.says(b"text")
    assert "disk full" in rig.errors[0]
    assert rig.controller.recorder is None
    assert rig.screen.text[0].strip() == "text"


def test_data_reaches_the_file_within_a_second(rig: Rig) -> None:
    rig.start(idle_ms=0)
    rig.device.says(b"important")
    rig.qtbot.waitUntil(lambda: "important" in rig.path.read_text(), timeout=2000)


# ---------------------------------------------------------------------- player


def recording_of(*events: tuple[float, str, dict[str, Any]], **header: Any) -> Recording:
    data = [{"t": round(t * 1e9), "e": kind, **fields} for t, kind, fields in events]
    snapshots = [i for i, e in enumerate(data) if e["e"] == "snap"]
    return Recording({"terminal": {"cols": 10, "rows": 3}, **header}, data, snapshots=snapshots)


def snap(text: str, why: str = "idle") -> dict[str, Any]:
    screen = Screen(10, 3)
    screen.put(text)
    return {"why": why, "screen": json.loads(json.dumps(dump_snapshot(screen)))}


SIMPLE = (
    (0.0, "rx", {"d": "a"}),
    (0.1, "tx", {"d": "not shown"}),
    (0.2, "rx", {"d": "b"}),
    (0.2, "snap", snap("first")),
    (0.3, "rx", {"d": "c"}),
    (0.4, "snap", snap("second", "clear")),
    (0.5, "rx", {"d": "d"}),
)


@pytest.fixture
def player(qtbot: QtBot) -> Player:
    return Player(recording_of(*SIMPLE))


def line(player: Player) -> str:
    return player.screen.text[0].rstrip()


def test_playing_keeps_the_time(player: Player, qtbot: QtBot) -> None:
    assert (player.screen.cols, player.screen.rows) == (10, 3)
    player.play()
    qtbot.waitUntil(lambda: line(player) == "ab")
    assert player.playing
    qtbot.waitUntil(lambda: player.at_end)
    assert (line(player), player.playing) == ("abcd", False)
    assert player.time == 0.5
    player.play()
    assert line(player) in ("", "a"), "playing again starts at the beginning"


@pytest.mark.parametrize(("speed", "low", "high"), [(1.0, 400, 900), (5.0, 50, 300), (float("inf"), 0, 150)])
def test_speed(player: Player, qtbot: QtBot, speed: float, low: int, high: int) -> None:
    player.set_speed(speed)
    elapsed: list[float] = []
    import time

    start = time.perf_counter()
    player.play()
    qtbot.waitUntil(lambda: player.at_end, timeout=3000)
    elapsed.append(1000 * (time.perf_counter() - start))
    assert low <= elapsed[0] <= high


def test_slow_motion(player: Player, qtbot: QtBot) -> None:
    player.set_speed(0.1)
    player.play()
    qtbot.wait(300)
    assert line(player) == "a"
    player.pause()
    assert not player.playing


def test_stepping_stops_at_what_changes_the_screen(player: Player) -> None:
    shown = []
    while not player.at_end:
        player.step()
        shown.append(line(player))
    assert shown == ["a", "ab", "abc", "abcd"]


def test_seeking_both_ways(player: Player) -> None:
    for seconds, want in ((0.35, "abc"), (0.0, "a"), (9.0, "abcd"), (0.25, "ab")):
        player.seek_time(seconds)
        assert line(player) == want
    assert player.time == 0.25


def test_snapshots_are_shown_and_playing_goes_on_from_there(player: Player, qtbot: QtBot) -> None:
    player.next_snapshot()
    assert (line(player), player.snapshot_number) == ("first", 1)
    player.next_snapshot()
    assert (line(player), player.snapshot_number, player.time) == ("second", 2, 0.4)
    player.next_snapshot()
    assert line(player) == "second", "there is no other one"
    player.previous_snapshot()
    assert line(player) == "first"
    player.step()
    assert line(player) == "abc"
    player.next_snapshot()
    player.play()
    qtbot.waitUntil(lambda: player.at_end)
    assert line(player) == "abcd"


def test_text_of_all_snapshots(player: Player) -> None:
    assert player.text().split("\n") == [
        "--- snapshot 1, 00:00.200, idle ---",
        "first",
        "",
        "",
        "--- snapshot 2, 00:00.400, clear ---",
        "second",
        "",
        "",
        "",
    ]


@pytest.mark.parametrize(
    "bad",
    [
        (0.1, "rx", {}),
        (0.1, "rx", {"d": 5}),
        (0.1, "rx", {"d": "€"}),
        (0.1, "resize", {"cols": 0, "rows": 1}),
        (0.1, "state", {"encoding": "klingon", "screen": {}, "parser": {}}),
    ],
)
def test_a_damaged_event_ends_the_playback_with_a_message(
    qtbot: QtBot, bad: tuple[float, str, dict[str, Any]]
) -> None:
    player = Player(recording_of((0.0, "rx", {"d": "a"}), bad, (0.2, "rx", {"d": "b"})))
    failures: list[str] = []
    player.failed.connect(failures.append)
    player.play()
    qtbot.waitUntil(lambda: bool(failures))
    assert "Event 2 is damaged" in failures[0]
    assert not player.playing
    assert line(player) == "a"


def test_a_damaged_snapshot_is_reported(qtbot: QtBot) -> None:
    player = Player(recording_of((0.0, "snap", {"why": "idle", "screen": {}})))
    failures: list[str] = []
    player.failed.connect(failures.append)
    player.next_snapshot()
    assert "damaged" in failures[0]


def test_an_empty_recording_does_nothing(qtbot: QtBot) -> None:
    player = Player(recording_of())
    player.play()
    player.step()
    player.next_snapshot()
    player.seek_time(5)
    assert (player.at_end, player.text()) == (True, "")


def test_time_format() -> None:
    assert (format_time(0), format_time(75.5), format_time(75.5, True)) == ("00:00", "01:15", "01:15.500")


# ---------------------------------------------------------------------- window


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MainWindow]:
    file = ProjectFile(tmp_path / "bench.termy", Project("Motor / ECU"))
    file.save()
    window = MainWindow(project_path=file.path)
    qtbot.addWidget(window)
    window.show()
    yield window
    window.close()


def enabled(*actions: QAction) -> list[bool]:
    return [a.isEnabled() for a in actions]


def record(window: MainWindow) -> Path:
    device = Device()
    window.controller.connect_to(device)
    window.start_recording()
    device.says(b"\x1b[2J\x1b[Hhello")
    window.terminal.clear_terminal()
    device.says(b"after clear")
    window.terminal.resize_screen(40, 10)
    device.says(b"\r\nend")
    window.controller.take_snapshot()
    window.stop_recording()
    assert window.last_recording is not None
    return window.last_recording


def test_actions_and_indicator_follow_the_state(window: MainWindow) -> None:
    start, pause, stop = window._start_action, window._pause_action, window._stop_action
    assert enabled(start, pause, stop, window.snapshots.take_action) == [True, False, False, True], "always"
    start.trigger()
    assert enabled(start, pause, stop, window.snapshots.take_action) == [False, True, True, True]
    assert "REC 00:00" in window._recording_label.text()
    pause.trigger()
    assert pause.text() == "&Resume"
    assert "❚❚" in window._recording_label.text()
    assert window.snapshots.take_action.isEnabled(), "taken without the recording"
    pause.trigger()
    stop.trigger()
    assert window._recording_label.text() == ""
    assert "Recorded to" in window.statusBar().currentMessage()
    assert window.last_recording is not None
    assert window.last_recording.name.startswith("Motor_ECU-")


def test_playback_shows_what_was_seen_and_returns_to_the_live_screen(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = record(window)
    seen = dump_snapshot(window._screen)
    recording = load_recording(path)
    assert kinds(recording)[:3] == ["state", "rx", "clear"]
    assert recording.header["project"]["name"] == "Motor / ECU"
    monkeypatch.setattr(window, "ask", lambda text: True)
    window.open_recording(path)
    assert window.player is not None
    assert path.name in window.windowTitle()
    assert not window.command_panel.isEnabled()
    assert not window.command_buttons.isEnabled()
    assert not window.connect_action.isEnabled()
    assert not window.connection_settings_action.isEnabled()
    assert window.playback_bar.isVisible()
    assert window.playback_bar.x() < 20
    window.playback_bar.speed.setCurrentIndex(window.playback_bar.speed.count() - 1)
    qtbot.mouseClick(window.playback_bar.play_button, Qt.MouseButton.LeftButton)
    player = window.player
    qtbot.waitUntil(lambda: player.at_end)
    assert dump_snapshot(player.screen) == seen
    window.playback_bar.close_button.click()
    assert window.player is None
    assert window.terminal.model is window._screen
    assert window.command_panel.isEnabled()
    assert path.name not in window.windowTitle()
    assert not window.playback_bar.isVisible()


def test_the_connection_goes_on_during_a_playback(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = record(window)
    device = window.controller._transport
    assert isinstance(device, Device)
    sent: list[bytes] = []
    monkeypatch.setattr(device, "send", lambda data: sent.append(data) or True)
    monkeypatch.setattr(window, "ask", lambda text: pytest.fail("there is nothing to ask"))
    window.set_commands(Catalog([Command("status")]))
    window.open_recording(path)
    assert window.player is not None
    assert window.controller.state is State.CONNECTED
    assert "connected to" in window._connection_summary.text()
    assert window.disconnect_action.isEnabled()

    shown = dump_snapshot(window.player.screen)
    device.says(b"\x1b[2J\x1b[Hmeanwhile")
    assert dump_snapshot(window.player.screen) == shown
    assert window.terminal.model is window.player.screen

    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    qtbot.keyClick(window, Qt.Key.Key_F1)
    window.set_commands(window.project.commands)  # makes new shortcuts
    qtbot.keyClick(window, Qt.Key.Key_F1)
    assert sent == [], "a key must not send to a device that is not shown"

    window.close_playback()
    assert window.controller.state is State.CONNECTED
    assert window.terminal.model.text[0].rstrip() == "meanwhile"
    qtbot.keyClick(window, Qt.Key.Key_F1)
    assert len(sent) == 1


def test_a_script_goes_on_during_a_playback(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = record(window)
    sent: list[bytes] = []
    monkeypatch.setattr(window.controller._transport, "send", lambda data: sent.append(data) or True)
    window.run_script(Script("poll", (Step("one", 100), Step("two"))))
    window.open_recording(path)
    assert window.stop_script_button.isEnabled()
    qtbot.waitUntil(lambda: len(sent) == 2)
    window.close_playback()


def test_a_connection_that_is_lost_during_a_playback(window: MainWindow) -> None:
    path = record(window)
    window.open_recording(path)
    window.controller.disconnect_from()
    assert window.player is not None
    assert "Not connected" in window._connection_summary.text()
    assert not window.connect_action.isEnabled()
    window.close_playback()
    assert window.connect_action.isEnabled()


def test_a_recording_goes_on_during_a_playback(window: MainWindow) -> None:
    path = record(window)
    device = window.controller._transport
    assert isinstance(device, Device)
    window.start_recording()
    window.open_recording(path)
    assert window.player is not None
    assert window.controller.recording_now
    assert enabled(window._start_action, window._pause_action, window._stop_action) == [False, True, True]
    device.says(b"\x1b[2J\x1b[Hmeanwhile")
    window.terminal.clear_terminal()  # only what is played
    window.close_playback()
    device.says(b" and after")
    seen = dump_snapshot(window._screen)
    window.stop_recording()
    assert window.last_recording is not None
    recording = load_recording(window.last_recording)
    assert "clear" not in kinds(recording)
    player = Player(recording)
    player.seek(len(recording.events))
    assert dump_snapshot(player.screen) == seen
    assert line(player) == "meanwhile and after"


def test_a_snapshot_of_a_playback(window: MainWindow) -> None:
    path = record(window)
    device = window.controller._transport
    assert isinstance(device, Device)
    window.start_recording()
    window.open_recording(path)
    player = window.player
    assert player is not None
    player.next_snapshot()
    shown = dump_snapshot(player.screen)
    device.says(b"\x1b[2J\x1b[Hlive")
    assert window.snapshots.take_action.isEnabled()
    window.snapshots.take_action.trigger()
    taken = next(s for s in window.snapshots.store.snapshots if s.source)
    assert taken.screen == shown
    assert not taken.recorded
    assert taken.source == f"{path.name} at {format_time(player.time, True)}"
    assert taken.source in QGuiApplication.clipboard().text()
    assert taken.path is not None
    stored = SnapshotStore(taken.path.parent).snapshots
    assert taken.source in [s.source for s in stored]
    window.close_playback()
    window.show_snapshot(taken)
    assert "from recording" in window._banner_text.text()
    assert path.name in window.banner.toolTip()
    window.stop_recording()
    assert window.last_recording is not None
    assert "manual" not in whys(load_recording(window.last_recording))


def test_a_bad_file_is_not_played(window: MainWindow, tmp_path: Path) -> None:
    window.open_recording(tmp_path / "missing")
    assert "could not be read" in "\n".join(window.command_panel.strip.notes)
    assert window.player is None


def test_saving_also_works_while_recording(window: MainWindow, tmp_path: Path) -> None:
    device = Device()
    window.controller.connect_to(device)
    window.start_recording()
    device.says(b"so far")
    window.save_recording(tmp_path / "copy.termyrec")
    assert any(e.get("d") == "so far" for e in load_recording(tmp_path / "copy.termyrec").events)
    (tmp_path / "file").write_text("")
    window.save_recording(tmp_path / "file" / "x")
    assert "could not be saved" in "\n".join(window.command_panel.strip.notes)


def test_exported_text_names_project_and_times(qtbot: QtBot) -> None:
    started = datetime(2026, 12, 2, 15, 0, 0).astimezone()
    taken = datetime(2026, 12, 2, 15, 9, 0).astimezone()
    screen = dump_snapshot(Screen(5, 1))

    def snap(t: float, **fields: Any) -> dict[str, Any]:
        return {"t": int(t * 1e9), "e": "snap", "why": "manual", "screen": screen, **fields}

    def titles(header: dict[str, Any]) -> list[str]:
        events = [snap(1), {"t": 0, "e": "pause"}, snap(2), snap(3, at=taken.isoformat())]
        text = Player(Recording(header, events, snapshots=[0, 2, 3])).text()
        return [row for row in text.split("\n") if row]

    header = {"project": {"name": "Motor ECU"}, "started": started.isoformat()}
    assert titles(header) == [
        "Project: Motor ECU",
        "Recorded: 2026-12-02 15:00:00",
        "--- snapshot 1, 2026-12-02 15:00:01, 00:01.000, manual ---",
        "--- snapshot 2, 00:02.000, manual ---",
        "--- snapshot 3, 2026-12-02 15:09:00, 00:03.000, manual ---",
    ]
    damaged: dict[str, Any] = {"project": 5, "started": "x"}
    assert titles(damaged)[0] == "--- snapshot 1, 00:01.000, manual ---"


def test_the_export_suggests_a_name_with_project_and_time(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = record(window)
    monkeypatch.setattr(window, "ask", lambda text: True)
    window.open_recording(path)
    names: list[str] = []
    dialog = SimpleNamespace(getSaveFileName=lambda *args: (names.append(args[2]), ("", ""))[1])
    monkeypatch.setattr(main_window, "QFileDialog", dialog)
    window._export_snapshots()
    assert re.fullmatch(r"Motor_ECU-\d{8}-\d{6}-snapshots\.txt", names[0])
    player = window.player
    assert player is not None
    assert "at" in player.recording.events[player.recording.snapshots[0]]


def test_snapshots_are_exported(window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = record(window)
    monkeypatch.setattr(window, "ask", lambda text: True)
    window.open_recording(path)
    window.export_snapshots(tmp_path / "s.txt")
    text = (tmp_path / "s.txt").read_text(encoding="utf-8")
    assert "manual ---\nafter clear\nend" in text


def test_switching_the_project_ends_recording_and_playback(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = record(window)
    monkeypatch.setattr(window, "ask", lambda text: True)
    window.open_recording(path)
    window.new_project(tmp_path / "other.termy")
    assert window.player is None
    assert window.terminal.model is window._screen
    window.start_recording()
    window.open_project(tmp_path / "bench.termy")
    assert window.controller.recorder is None


def test_settings_during_playback_do_not_touch_the_recording(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = record(window)
    monkeypatch.setattr(window, "ask", lambda text: True)
    window.open_recording(path)
    window._show_project()
    assert window.player is None
    assert (window._screen.cols, window._screen.rows) == (80, 23)


def test_closing_the_window_finishes_the_recording(window: MainWindow) -> None:
    window.start_recording()
    window.close()
    assert window.controller.recorder is None
    assert window.last_recording is not None
    assert kinds(load_recording(window.last_recording))[0] == "state"


def test_older_recordings_with_origin_mode_can_be_played(rig: Rig) -> None:
    """They have more flags; origin mode itself is no longer followed (ADR-034)."""
    rig.start(idle_ms=0)
    recording = rig.stop()
    screen = recording.events[0]["screen"]
    screen["flags"] |= {"origin": True, "ignore_origin": False}
    screen["saved"]["origin"] = True
    player = Player(recording)
    player.seek(1)
    assert player.position == 1


# ---------------------------------------------------------------------- example


def test_the_example_recording_can_be_played(qtbot: QtBot) -> None:
    recording = load_recording(Path(__file__).parents[1] / "examples" / "demo.termyrec")
    assert recording.skipped == 0
    player = Player(recording)
    player.seek(len(recording.events))
    assert "demo ECU" in player.screen.text[0]
    assert any("ok enable = 5" in row for row in player.screen.text)
