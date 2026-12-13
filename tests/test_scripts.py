"""Scripts: model, project file, running, and the manager."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from termy.core.commands import Catalog, Command
from termy.core.history import History
from termy.core.project import Project, ProjectFile, load
from termy.core.scripts import Script, Step
from termy.ui.main_window import MainWindow
from termy.ui.script_manager import ScriptManager
from termy.ui.script_runner import ScriptRunner
from test_project_ui import Loopback


def script(*steps: tuple[str, int], name: str = "Test", repeat: int = 1) -> Script:
    return Script(name, tuple(Step(c, w) for c, w in steps), repeat)


# ---------------------------------------------------------------------- model


def test_aliases_are_replaced_and_placeholders_refused_before_the_start() -> None:
    catalog = Catalog([Command("motor start", "start"), Command("set <name> <value>", "s")])
    assert script(("start", 0), ("s a 1", 0), ("other", 0)).lines(catalog) == [
        "motor start",
        "set a 1",
        "other",
    ]
    with pytest.raises(ValueError, match="step 2"):
        script(("start", 0), ("set <name> 1", 0)).lines(catalog)


def test_invalid_scripts_are_refused() -> None:
    for build in (
        lambda: Step(" "),
        lambda: Step("a\nb"),
        lambda: Step("a", -1),
        lambda: Script("x", ()),
        lambda: script(("a", 1), name=" "),
        lambda: script(("a", 0), repeat=0),
    ):
        with pytest.raises(ValueError):
            build()


def test_scripts_are_stored_in_the_project(tmp_path: Path) -> None:
    path = tmp_path / "p.termy"
    project = Project("P")
    ProjectFile(path, project).save()
    assert "scripts" not in json.loads(path.read_text()), "nothing new for older versions"
    project.scripts = [script(("a", 10), ("b", 0), repeat=3), script(("c", 5), name="Other", repeat=0)]
    ProjectFile(path, project).save()
    file = load(path)
    assert (file.project.scripts, file.problems) == (project.scripts, [])


def test_a_script_with_a_bad_step_is_left_out_as_a_whole(tmp_path: Path) -> None:
    path = tmp_path / "p.termy"
    good = {"name": "Good", "steps": [{"command": "a", "wait_ms": 1, "new": 1}], "later": True}
    bad = [
        {"name": "Bad", "steps": [{"command": "a"}, {"command": "", "wait_ms": 1}]},
        {"name": "Bad 2", "steps": [{"command": "a", "wait_ms": "1"}]},
        {"name": "Bad 3", "steps": [{"command": "a"}, "b"]},
        {"name": "Good", "steps": [{"command": "a"}]},
    ]
    data = {"schema": "termy-project", "version": 3, "name": "P", "scripts": [good, *bad]}
    path.write_text(json.dumps(data))
    file = load(path)
    assert [s.name for s in file.project.scripts] == ["Good"]
    assert len(file.problems) == 4
    file.save()
    assert json.loads(path.read_text())["scripts"] == [good | {"repeat": 1}], "unknown fields are kept"


# ---------------------------------------------------------------------- runner


class Run:
    def __init__(self, qtbot: QtBot) -> None:
        self.sent: list[tuple[str, float]] = []
        self.works = True
        self.runner = ScriptRunner(self._send)
        self.finished: list[str] = []
        self.runner.finished.connect(self.finished.append)
        self.qtbot = qtbot

    def _send(self, line: str) -> bool:
        self.sent.append((line, time.monotonic()))
        return self.works

    def start(self, s: Script) -> None:
        self.runner.start(s, s.lines(Catalog()))

    @property
    def lines(self) -> list[str]:
        return [line for line, _ in self.sent]


def test_steps_are_sent_in_order_after_their_waits(qtbot: QtBot) -> None:
    run = Run(qtbot)
    run.start(script(("a", 150), ("b", 0), ("c", 10_000)))
    assert run.lines == ["a"], "the first one at once"
    qtbot.waitUntil(lambda: run.finished == ["Test"], timeout=2000)  # not after the last wait
    assert run.lines == ["a", "b", "c"]
    times = [t for _, t in run.sent]
    assert 0.14 < times[1] - times[0] < 0.6
    assert times[2] - times[1] < 0.1


def test_repetitions(qtbot: QtBot) -> None:
    run = Run(qtbot)
    run.start(script(("a", 1), ("b", 1), repeat=3))
    qtbot.waitUntil(lambda: bool(run.finished))
    assert run.lines == ["a", "b"] * 3
    run.start(script(("x", 1), repeat=0))
    qtbot.waitUntil(lambda: len(run.sent) > 12)
    assert "run " in run.runner.progress
    run.runner.stop()
    count = len(run.sent)
    qtbot.wait(30)
    assert (len(run.sent), run.finished) == (count, ["Test"])


def test_a_failure_ends_the_script(qtbot: QtBot) -> None:
    run = Run(qtbot)
    run.works = False
    run.start(script(("a", 0), ("b", 0)))
    qtbot.wait(30)
    assert (run.lines, run.finished, run.runner.script) == (["a"], [], None)


# ---------------------------------------------------------------------- window


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    project = Project("Bench")
    project.commands.add(Command("motor start", "start"))
    project.scripts = [script(("start", 60), ("version", 60), ("stop", 0), name="Warm & up")]
    file = ProjectFile(tmp_path / "bench.termy", project)
    file.save()
    window = MainWindow(project_path=file.path)
    qtbot.addWidget(window)
    window.show()
    yield window
    window.close()


def test_a_script_is_run_from_the_menu(window: MainWindow, qtbot: QtBot) -> None:
    action = window.script_actions[0]
    assert not action.isEnabled(), "not connected"
    transport = Loopback()
    window.controller.connect_to(transport)
    action.trigger()
    assert transport.sent == b"motor start\r"
    assert not action.isEnabled(), "one at a time"
    assert window.stop_script_button.isVisible()
    assert "1/3" in window._script_label.text() and "step 1/3" in window._script_label.toolTip()
    qtbot.waitUntil(lambda: transport.sent == b"motor start\rversion\rstop\r")
    entries = window.command_panel.input.history.entries
    assert [e.command for e in entries] == ["motor start", "version", "stop"]
    assert len({e.script for e in entries}) == 1 and entries[0].script, "marked with the script"
    assert "has finished" in window.statusBar().currentMessage()
    assert not window.stop_script_button.isVisible()
    assert action.isEnabled()


@pytest.mark.parametrize("how", ["button", "disconnect", "error", "project"])
def test_what_stops_a_script(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, how: str
) -> None:
    transport = Loopback()
    window.controller.connect_to(transport)
    window.script_actions[0].trigger()
    if how == "button":
        window.stop_script_button.click()
        assert "Script stopped" in window.statusBar().currentMessage()
    elif how == "disconnect":
        window.disconnect_action.trigger()
    elif how == "error":
        transport.error.emit("No device acknowledged the last command.")
        text = "\n".join(window.command_panel.strip.notes)
        assert "acknowledged" in text and "script was stopped" in text
    else:
        monkeypatch.setattr(window, "ask", lambda text: True)
        window.new_project(tmp_path / "other.termy")
        assert window.script_actions == []
    qtbot.wait(100)
    assert transport.sent == b"motor start\r"
    assert window.runner.script is None


def test_every_run_is_in_the_history(window: MainWindow, qtbot: QtBot) -> None:
    """User, 2026-12-12 (D31). Fast scripts are shown and stored together, not command by command."""
    transport = Loopback()
    window.controller.connect_to(transport)
    panel = window.command_panel
    window.run_script(script(("a", 1), ("b", 1), repeat=2))
    qtbot.waitUntil(lambda: window.runner.script is None)
    assert panel.input.history.commands == ["a", "b"] * 2
    panel.show_error("lost")
    assert panel.strip.shown == ["a", "b", "a", "b", "▲ lost"], "below the last command"
    path = panel.input.history._path
    assert History(path).commands == ["a", "b"] * 2


def test_what_a_script_sent_is_stored_when_the_window_closes(window: MainWindow) -> None:
    window.controller.connect_to(Loopback())
    window.run_script(script(("a", 0)))
    window.close()
    assert History(window.command_panel.input.history._path).commands == ["a"]


def test_a_missing_value_sends_nothing(window: MainWindow) -> None:
    transport = Loopback()
    window.controller.connect_to(transport)
    window.run_script(script(("start", 0), ("set <x>", 0)))
    assert transport.sent == b""
    assert "step 2" in "\n".join(window.command_panel.strip.notes)


# ---------------------------------------------------------------------- manager


def cell(manager: ScriptManager, row: int, column: int, text: str) -> None:
    item = manager.table.item(row, column)
    assert item is not None
    item.setText(text)


def test_scripts_are_created_changed_and_saved(window: MainWindow, qtbot: QtBot) -> None:
    manager = ScriptManager("", window.project.scripts, window.project.commands)
    qtbot.addWidget(manager)
    manager.show()
    cell(manager, 1, 1, "1500")
    manager.table.selectRow(0)
    manager.move_step(1)
    manager.add()
    manager.name.setText("Second")
    manager.repeat.setValue(0)
    cell(manager, 0, 0, "version")
    manager.add_step()
    cell(manager, 1, 0, "stop")
    manager.add_step()  # left empty: skipped
    manager.accept()
    assert manager.scripts == [
        script(("version", 1500), ("start", 60), ("stop", 0), name="Warm & up"),
        script(("version", 500), ("stop", 500), name="Second", repeat=0),
    ]
    window.set_scripts(manager.scripts)
    assert [a.text() for a in window.script_actions] == ["▶ Warm && up", "▶ Second"]
    assert load(window.file.path).project.scripts == manager.scripts


def test_duplicate_and_delete(window: MainWindow, qtbot: QtBot) -> None:
    manager = ScriptManager("", window.project.scripts, window.project.commands)
    qtbot.addWidget(manager)
    manager.duplicate()
    assert [d.name for d in manager._drafts] == ["Warm & up", "Warm & up 1"]
    manager.table.selectRow(0)
    manager.delete_step()
    manager.list.setCurrentRow(0)
    manager.delete()
    manager.accept()
    assert manager.scripts == [script(("version", 60), ("stop", 0), name="Warm & up 1")]
    manager.delete()
    assert not manager._editor.isEnabled()
    manager.accept()
    assert manager.scripts == []


def test_the_manager_explains_what_is_wrong(window: MainWindow, qtbot: QtBot) -> None:
    manager = ScriptManager("", window.project.scripts, window.project.commands)
    qtbot.addWidget(manager)
    cell(manager, 1, 1, "soon")
    manager.accept()
    assert "step 2" in manager.error.text()
    cell(manager, 1, 1, "1")
    manager.duplicate()
    manager.name.setText("Warm & up")
    manager.accept()
    assert "exists twice" in manager.error.text()
    assert manager.result() == 0
