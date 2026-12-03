"""Display pause, snapshots without a recording, the snapshot sidebar and its store."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QMimeData, Qt
from pytestqt.qtbot import QtBot

from termy.core.files import home
from termy.core.project import Project, ProjectFile, SnapshotConfig, load
from termy.core.snapshots import Snapshot, SnapshotStore, file_name
from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot
from termy.transport.base import RxChunk, State, Transport
from termy.ui import connection_bar, controller, snapshot_panel
from termy.ui.main_window import LIVE, PAUSED, SNAPSHOT, MainWindow
from termy.ui.snapshot_panel import SnapshotPanel, as_text

T0 = datetime(2026, 12, 3, 14, 3, 11, 123456).astimezone()


def screen_of(data: bytes, cols: int = 20, rows: int = 4) -> Screen:
    screen = Screen(cols, rows)
    Parser(screen).feed(data)
    return screen


def snapshot(text: bytes, why: str = "manual", taken: datetime = T0) -> Snapshot:
    return Snapshot(taken, why, dump_snapshot(screen_of(text)))


# ---------------------------------------------------------------------- Screen.copy


def test_a_copy_of_the_screen_stays_as_it_was() -> None:
    screen = screen_of(b"\x1b[31mred\x1b[0m\r\none\r\ntwo\r\nthree\r\nfour")
    copy = screen.copy()
    assert copy.text == screen.text and copy.scrollback[0].text.rstrip() == "red"
    assert copy.lines[0].attrs == screen.lines[0].attrs
    assert (copy.x, copy.y, copy.scrolled) == (screen.x, screen.y, screen.scrolled)
    Parser(screen).feed(b"\x1b[2J\x1b[Hnew")
    assert copy.text[0].rstrip() == "one" and screen.text[0].rstrip() == "new"


# ---------------------------------------------------------------------- store


def test_the_store_keeps_snapshots_until_they_are_deleted(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path / "p")
    first = store.add(snapshot(b"first"))
    second = store.add(snapshot(b"second", "idle", T0 + timedelta(seconds=1)))
    assert first.path is not None and first.path.name == "20261203-140311-123456.json"
    again = SnapshotStore(tmp_path / "p")
    assert [s.screen for s in again.snapshots] == [second.screen, first.screen], "newest first"
    assert again.snapshots[1].why == "manual" and again.snapshots[0].automatic
    again.delete([again.snapshots[1]])
    assert not first.path.exists()
    assert len(SnapshotStore(tmp_path / "p").snapshots) == 1


def test_the_store_never_overwrites_and_skips_damaged_files(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path)
    a, b = store.add(snapshot(b"a")), store.add(snapshot(b"b"))
    assert a.path != b.path and a.path is not None and b.path is not None
    (tmp_path / "20990101-000000-000000.json").write_text("{damaged", encoding="utf-8")
    (tmp_path / "20990101-000000-000001.json").write_text(json.dumps({"schema": "other"}), encoding="utf-8")
    assert len(SnapshotStore(tmp_path).snapshots) == 2


def test_without_a_folder_nothing_is_stored() -> None:
    store = SnapshotStore()
    assert store.add(snapshot(b"x")).path is None
    assert len(store.snapshots) == 1


def test_names_put_the_project_first() -> None:
    assert file_name("Motor / ECU", T0, ".txt") == "Motor___ECU_20261203-140311.txt"
    assert file_name("", T0, ".html") == "snapshot_20261203-140311.html"


# ---------------------------------------------------------------------- panel


class Clipboard:
    def __init__(self) -> None:
        self.text = self.html = ""

    def setMimeData(self, data: QMimeData) -> None:
        self.text, self.html = data.text(), data.html() if data.hasHtml() else ""


@pytest.fixture
def clipboard(monkeypatch: pytest.MonkeyPatch) -> Clipboard:
    board = Clipboard()
    monkeypatch.setattr(snapshot_panel, "QGuiApplication", SimpleNamespace(clipboard=lambda: board))
    return board


@pytest.fixture
def panel(qtbot: QtBot, tmp_path: Path) -> SnapshotPanel:
    panel = SnapshotPanel(lambda data: f"<pre>{data['cols']}</pre>")
    qtbot.addWidget(panel)
    panel.set_store(SnapshotStore(tmp_path / "store"), "Motor", automatic=True)
    panel.add(snapshot(b"manual one"))
    panel.add(snapshot(b"idle one", "idle", T0 + timedelta(seconds=1)), select=False)
    return panel


def reasons(panel: SnapshotPanel) -> list[str]:
    return [s.reason for s in panel.shown]


def test_the_list_filters_automatic_ones_and_searches(panel: SnapshotPanel) -> None:
    assert reasons(panel) == ["idle", "manual"]
    assert [s.reason for s in panel.selected] == ["manual"], "an automatic one keeps the selection"
    panel.automatic.setChecked(False)
    assert reasons(panel) == ["manual"]
    panel.automatic.setChecked(True)
    panel.search.setText("IDLE ONE")
    assert reasons(panel) == ["idle"]


def test_a_project_can_keep_automatic_ones_out(panel: SnapshotPanel) -> None:
    panel.set_store(panel.store, "Motor", automatic=False)
    assert reasons(panel) == ["manual"] and panel.automatic.isHidden()


def test_copy_as_text_and_as_html(panel: SnapshotPanel, clipboard: Clipboard) -> None:
    panel.list.selectAll()
    panel.copy_text()
    assert clipboard.text.splitlines()[0].startswith("--- Motor, 2026-12-03 14:03:11, manual, 20")
    assert "manual one" in clipboard.text and clipboard.text.index("manual one") < clipboard.text.index(
        "idle"
    )
    assert clipboard.html == ""
    panel.copy_html()
    assert "<pre>20</pre>" in clipboard.html and "manual one" in clipboard.text


def test_saving_as_text_or_html(panel: SnapshotPanel, tmp_path: Path) -> None:
    chosen = panel.selected
    panel.save_to(tmp_path / "a.txt", chosen)
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == as_text("Motor", chosen)
    panel.save_to(tmp_path / "a.html", chosen)
    assert "<pre>20</pre>" in (tmp_path / "a.html").read_text(encoding="utf-8")


def test_deleting_asks_first(panel: SnapshotPanel) -> None:
    questions: list[str] = []
    panel.ask = lambda text: questions.append(text) or False
    panel.delete_selected()
    assert len(panel.shown) == 2 and "Delete 1 snapshot" in questions[0]
    panel.ask = lambda _: True
    panel.delete_selected()
    assert reasons(panel) == ["idle"]


# ---------------------------------------------------------------------- window


class Device(Transport):
    def open(self) -> None:
        self._set_state(State.CONNECTED)

    def close(self) -> None:
        self._set_state(State.DISCONNECTED)

    def send(self, data: bytes) -> bool:
        return True

    def says(self, data: bytes) -> None:
        self.received.emit(RxChunk(data))


class Rig:
    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.device = Device()
        window.controller.connect_to(self.device)

    @property
    def shown(self) -> str:
        return self.window.terminal.model.text[0].rstrip()


@pytest.fixture
def rig(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clipboard: Clipboard) -> Iterator[Rig]:
    monkeypatch.setattr(connection_bar, "list_channels", lambda: [])
    monkeypatch.setattr(controller, "_TICK_MS", 20)
    file = ProjectFile(tmp_path / "bench.termy", Project("Motor"))
    file.save()
    window = MainWindow(project_path=file.path)
    qtbot.addWidget(window)
    window.show()
    rig = Rig(window)
    rig.device.says(b"\x1b[2J\x1b[Hbefore")
    yield rig
    window.close()


def test_pause_freezes_the_display_while_data_keeps_arriving(rig: Rig) -> None:
    window = rig.window
    window.start_recording()
    window._pause_display_action.trigger()
    assert window.view == PAUSED and window.banner.isVisible()
    rig.device.says(b"\x1b[Hafter ")
    assert rig.shown == "before" and window._screen.text[0].rstrip() == "after"
    assert window.controller.state is State.CONNECTED and window.controller.recording_now
    window._pause_display_action.trigger()
    assert window.view == LIVE and rig.shown == "after" and not window.banner.isVisible()
    window.stop_recording()


def test_clearing_and_resizing_go_back_to_the_live_screen(rig: Rig) -> None:
    window = rig.window
    window.toggle_pause_display()
    window.terminal.clear_terminal()
    assert window.view == LIVE and window.terminal.model is window._screen and rig.shown == ""
    window.toggle_pause_display()
    window.terminal.resize_screen(40, 10)
    assert window.view == LIVE and (window._screen.cols, window._screen.rows) == (40, 10)


def test_a_snapshot_is_taken_without_a_recording(rig: Rig, clipboard: Clipboard) -> None:
    window = rig.window
    window.take_snapshot()
    [taken] = window.snapshots.store.snapshots
    assert not taken.recorded and taken.path is not None
    assert taken.path.parent == home() / "snapshots" / window.project.id
    assert "before" in clipboard.text and "<html>" in clipboard.html
    assert "copied to the clipboard" in window.command_panel.feedback.text()


def test_a_snapshot_while_paused_is_what_is_shown(rig: Rig) -> None:
    window = rig.window
    window.start_recording()
    window.toggle_pause_display()
    rig.device.says(b"\x1b[Hlater ")
    window.take_snapshot()
    [taken] = window.snapshots.store.snapshots
    assert taken.screen["lines"][0][0][0].startswith("before") and not taken.recorded
    window.toggle_pause_display()
    window.take_snapshot()
    assert window.snapshots.store.snapshots[0].recorded
    window.stop_recording()


def test_a_snapshot_is_viewed_full_size_and_esc_goes_back(rig: Rig, qtbot: QtBot) -> None:
    window = rig.window
    window.take_snapshot()
    rig.device.says(b"\x1b[Hnewer ")
    window.show_snapshot(window.snapshots.store.snapshots[0])
    assert window.view == SNAPSHOT and rig.shown == "before" and "Snapshot" in window._banner_text.text()
    assert not window._snapshot_action.isEnabled()
    qtbot.keyClick(window.terminal, Qt.Key.Key_Escape)
    assert window.view == LIVE and rig.shown == "newer"


def test_clicking_a_snapshot_in_the_list_shows_it(rig: Rig, qtbot: QtBot) -> None:
    window = rig.window
    window.take_snapshot()
    item = window.snapshots.list.item(0)
    window.snapshots.list.itemClicked.emit(item)
    assert window.view == SNAPSHOT


def automatic(window: MainWindow) -> list[Snapshot]:
    return [s for s in window.snapshots.store.snapshots if s.automatic]


def test_automatic_snapshots_of_a_recording_are_listed(rig: Rig) -> None:
    window = rig.window
    window.start_recording()
    rig.device.says(b"\x1b[2J\x1b[Hnext")
    window.stop_recording()
    assert [s.why for s in automatic(window)] == ["clear"] and automatic(window)[0].recorded


def test_a_project_can_keep_automatic_snapshots_out_of_the_sidebar(rig: Rig) -> None:
    window = rig.window
    window.project.snapshots = SnapshotConfig(in_sidebar=False)
    window.start_recording()
    rig.device.says(b"\x1b[2J\x1b[Hnext")
    window.stop_recording()
    assert automatic(window) == []


def test_in_sidebar_is_written_only_when_it_is_off(tmp_path: Path) -> None:
    file = ProjectFile(tmp_path / "a.termy", Project("A"))
    file.save()
    assert "in_sidebar" not in file.path.read_text(encoding="utf-8")
    file.project.snapshots = SnapshotConfig(in_sidebar=False)
    file.save()
    data: dict[str, Any] = json.loads(file.path.read_text(encoding="utf-8"))
    assert data["snapshots"]["in_sidebar"] is False
    assert load(file.path).project.snapshots.in_sidebar is False


def test_the_status_bar_shows_the_selection_and_the_size(rig: Rig) -> None:
    window = rig.window
    assert window._size_label.text() == "80 \N{MULTIPLICATION SIGN} 23"
    assert window._selection_label.isHidden()
    window.terminal.select_all()
    assert window._selection_label.text() == f"{window.terminal.selected_count} selected"
    assert window.terminal.selected_count > 0 and not window._selection_label.isHidden()
    window.terminal.clear_selection()
    assert window._selection_label.isHidden()
    window.terminal.resize_screen(40, 10)
    assert window._size_label.text() == "40 \N{MULTIPLICATION SIGN} 10"
