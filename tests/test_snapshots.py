"""Display pause, snapshots without a recording, the snapshots menu and its store."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtWidgets import QMenu
from pytestqt.qtbot import QtBot

from termy.core.files import home
from termy.core.project import Project, ProjectFile
from termy.core.snapshots import Snapshot, SnapshotStore, file_name
from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot
from termy.transport.base import RxChunk, State, Transport
from termy.ui import controller, snapshot_menu
from termy.ui.main_window import LIVE, PAUSED, SNAPSHOT, MainWindow
from termy.ui.snapshot_menu import NEWEST, SnapshotMenu, as_text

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


# ---------------------------------------------------------------------- menu


class Clipboard:
    def __init__(self) -> None:
        self.text = self.html = ""

    def setMimeData(self, data: QMimeData) -> None:
        self.text, self.html = data.text(), data.html() if data.hasHtml() else ""


@pytest.fixture
def clipboard(monkeypatch: pytest.MonkeyPatch) -> Clipboard:
    board = Clipboard()
    monkeypatch.setattr(snapshot_menu, "QGuiApplication", SimpleNamespace(clipboard=lambda: board))
    return board


@pytest.fixture
def menu(qtbot: QtBot, tmp_path: Path) -> SnapshotMenu:
    menu = SnapshotMenu(lambda data: f"<pre>{data['cols']}</pre>")
    qtbot.addWidget(menu)
    menu.set_store(SnapshotStore(tmp_path / "store"), "Motor")
    return menu


def texts(menu: QMenu) -> list[str]:
    return [a.text() for a in menu.actions() if a.text()]


def test_the_menu_lists_the_snapshots(menu: SnapshotMenu) -> None:
    menu.refresh()
    assert texts(menu)[-1] == "No snapshots" and not menu.delete_all_action.isEnabled()
    for i in range(NEWEST + 2):
        menu.store.add(snapshot(f"m{i} & more".encode(), taken=T0 + timedelta(seconds=i)))
    menu.store.add(snapshot(b"by itself", "idle"))
    for _ in range(2):
        menu.refresh()
    own = [a.text() for a in menu.listed]
    assert len(own) == NEWEST + 2 and f"m{NEWEST + 1} && more" in own[0], "newest first"
    assert own[-2:] == ["&Older", "From &Recordings"]
    assert len(texts(menu.older)) == 2 and "m0" in texts(menu.older)[-1]
    assert ["idle" in t and "by itself" in t for t in texts(menu.recorded)] == [True]
    assert texts(menu)[-len(own) :] == own, "nothing is left of the first time"


def test_a_click_shows_a_snapshot_and_marks_it(menu: SnapshotMenu) -> None:
    stored = menu.store.add(snapshot(b"one"))
    shown: list[Snapshot] = []
    menu.view_requested.connect(shown.append)
    menu.refresh()
    menu.listed[0].trigger()
    assert shown == [stored]
    menu.show_current(stored)
    menu.refresh()
    assert menu.listed[0].isChecked()


def test_copy_has_text_and_colours(menu: SnapshotMenu, clipboard: Clipboard) -> None:
    menu.copy_action.trigger()
    assert clipboard.text == "" and not menu.copy_action.isEnabled(), "only what is shown"
    menu.show_current(snapshot(b"manual one"))
    menu.copy_action.trigger()
    assert clipboard.text.splitlines()[0].startswith("--- Motor, 2026-12-03 14:03:11, manual, 20")
    assert "manual one" in clipboard.text and "<pre>20</pre>" in clipboard.html


def test_saving_as_text_or_html(menu: SnapshotMenu, tmp_path: Path) -> None:
    chosen = snapshot(b"one")
    menu.save_to(tmp_path / "a.txt", chosen)
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == as_text("Motor", chosen)
    menu.save_to(tmp_path / "a.html", chosen)
    assert "<pre>20</pre>" in (tmp_path / "a.html").read_text(encoding="utf-8")


def test_deleting_asks_first(menu: SnapshotMenu) -> None:
    for text in (b"a", b"b", b"c"):
        menu.store.add(snapshot(text))
    menu.show_current(menu.store.snapshots[0])
    questions: list[str] = []
    menu.ask = lambda text: questions.append(text) or False
    menu.delete_shown()
    menu.delete_all()
    assert len(menu.store.snapshots) == 3 and "all 3" in questions[1]
    menu.ask = lambda _: True
    menu.delete_shown()
    assert len(menu.store.snapshots) == 2
    menu.delete_all()
    assert menu.store.snapshots == []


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
    assert "copied to the clipboard" in window.statusBar().currentMessage()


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
    assert not window.snapshots.take_action.isEnabled()
    qtbot.keyClick(window.terminal, Qt.Key.Key_Escape)
    assert window.view == LIVE and rig.shown == "newer"


def test_the_shown_snapshot_can_be_deleted(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    window = rig.window
    monkeypatch.setattr(window, "ask", lambda text: True)
    window.take_snapshot()
    window.snapshots.refresh()
    assert not window.snapshots.delete_action.isEnabled()
    window.snapshots.listed[0].trigger()
    assert window.view == SNAPSHOT
    window.snapshots.delete_action.trigger()
    assert window.view == LIVE and window.snapshots.store.snapshots == []
    assert not window.snapshots.delete_action.isEnabled()


def automatic(window: MainWindow) -> list[Snapshot]:
    return [s for s in window.snapshots.store.snapshots if s.automatic]


def test_automatic_snapshots_of_a_recording_are_listed(rig: Rig) -> None:
    window = rig.window
    window.start_recording()
    rig.device.says(b"\x1b[2J\x1b[Hnext")
    window.stop_recording()
    assert [s.why for s in automatic(window)] == ["clear"] and automatic(window)[0].recorded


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
