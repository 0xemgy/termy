"""Projects, commands and settings in the window."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from pytestqt.qtbot import QtBot

from termy.core.commands import Catalog, Command
from termy.core.project import Project, ProjectFile, TcpConfig, TerminalConfig, load
from termy.term.screen import Screen
from termy.transport.base import State, Transport
from termy.ui import connection_bar
from termy.ui.command_manager import CommandBrowser, CommandManager, shortcut_problem
from termy.ui.dialogs import ProjectDialog, SettingsDialog
from termy.ui.fonts import monospaced
from termy.ui.main_window import MainWindow
from termy.ui.settings import Appearance, Settings
from termy.ui.terminal_widget import TerminalWidget


class Loopback(Transport):
    """Connected at once; keeps what is sent."""

    sent = b""

    def open(self) -> None:
        self._set_state(State.CONNECTED)

    def close(self) -> None:
        self._set_state(State.DISCONNECTED)

    def send(self, data: bytes) -> bool:
        self.sent += data
        return True


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MainWindow]:
    monkeypatch.setattr(connection_bar, "list_channels", lambda: [])
    project = Project("Bench")
    project.commands.add(Command("motor start", "start", category="Motor"))
    file = ProjectFile(tmp_path / "bench.termy", project)
    file.save()
    window = MainWindow(project_path=file.path)
    qtbot.addWidget(window)
    window.show()
    yield window
    window.close()


def answer(window: MainWindow, monkeypatch: pytest.MonkeyPatch, yes: bool) -> list[str]:
    """Answer every question, and collect them."""
    questions: list[str] = []
    monkeypatch.setattr(window, "ask", lambda text: questions.append(text) or yes)
    return questions


def test_local_echo(window: MainWindow) -> None:
    window.project.local_echo = True
    window._show_project()
    transport = Loopback()
    window.controller.connect_to(transport)
    window._on_submitted("motor start")
    assert transport.sent == b"motor start\r\n"
    assert window._screen.text[0].strip() == "motor start"
    assert (window._screen.x, window._screen.y) == (0, 1)


# ---------------------------------------------------------------------- projects


def test_new_open_and_recent(window: MainWindow, tmp_path: Path) -> None:
    first = window.file.path
    window.new_project(tmp_path / "new.termy")
    assert window.project.name == "new"
    assert window._screen.text[0].strip() == ""
    window.open_project(first)
    assert window.project.name == "Bench"
    assert [p.name for p in window.settings.recent] == ["bench.termy", "new.termy"]
    window._fill_recent()
    actions = window._recent_menu.actions()
    actions[1].trigger()
    assert window.project.name == "new"


def test_a_bad_file_leaves_everything_as_it_is(window: MainWindow, tmp_path: Path) -> None:
    window.controller.connect_to(Loopback())
    bad = tmp_path / "bad.termy"
    bad.write_text("no json")
    for path in (bad, tmp_path / "missing.termy"):
        window.open_project(path)
        assert window.project.name == "Bench"
        assert window.controller.state is State.CONNECTED
    assert "missing" in window.command_panel.feedback.text()


def test_opening_asks_while_connected(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ProjectFile(tmp_path / "other.termy", Project("Other")).save()
    window.controller.connect_to(Loopback())
    questions = answer(window, monkeypatch, yes=False)
    window.open_project(tmp_path / "other.termy")
    window.new_project(tmp_path / "new.termy")
    assert len(questions) == 2
    assert window.project.name == "Bench"
    assert window.controller.state is State.CONNECTED
    assert not (tmp_path / "new.termy").exists()
    answer(window, monkeypatch, yes=True)
    window.open_project(tmp_path / "other.termy")
    assert window.project.name == "Other"
    assert window.controller.state is State.DISCONNECTED


def test_save_as_makes_a_project_of_its_own(window: MainWindow, tmp_path: Path) -> None:
    window.command_panel.input.history.add("old history")
    first = window.project.id
    window.save_as(tmp_path / "copy.termy")
    window.set_commands(Catalog([Command("only in the copy")]))
    copied, original = load(tmp_path / "copy.termy").project, load(tmp_path / "bench.termy").project
    assert [c.command for c in copied.commands] == ["only in the copy"]
    assert [c.command for c in original.commands] == ["motor start"]
    assert copied.id != original.id == first
    assert window.command_panel.input.history.entries == []
    (tmp_path / "file").write_text("")
    window.save_as(tmp_path / "file" / "x.termy")
    assert window.file.path == tmp_path / "copy.termy"


def test_switching_changes_everything(window: MainWindow, tmp_path: Path) -> None:
    other = Project("Other", terminal=TerminalConfig(40, 10, 5), line_ending="LF", tcp=TcpConfig("ecu", 7))
    ProjectFile(tmp_path / "other.termy", other).save()
    window.command_panel.input.history.add("only in bench")
    window.open_project(tmp_path / "other.termy")
    assert "Other" in window.windowTitle()
    assert (window._screen.cols, window._screen.rows, window._screen.scrollback.maxlen) == (40, 10, 5)
    assert window.command_panel.line_ending.currentText() == "LF"
    assert (window.connection.host.text(), window.connection.port.value()) == ("ecu", 7)
    assert window.command_panel.input.history.entries == []
    window.open_project(tmp_path / "bench.termy")
    assert (window._screen.cols, window._screen.rows) == (80, 23)
    assert window.command_panel.input.history.entries == ["only in bench"]


def test_the_last_project_is_opened_again(window: MainWindow, qtbot: QtBot, tmp_path: Path) -> None:
    window.close()
    again = MainWindow()
    qtbot.addWidget(again)
    assert again.file.path.name == "bench.termy"
    again.close()


def test_project_dialog(qtbot: QtBot) -> None:
    project = Project("p", terminal=TerminalConfig(extra={"x": 1}))
    dialog = ProjectDialog(project)
    qtbot.addWidget(dialog)
    dialog.name.setText(" ")
    dialog.accept()
    assert not dialog.error.isHidden()
    dialog.name.setText("New")
    dialog.line_ending.setCurrentText("LF")
    dialog.local_echo.setChecked(True)
    dialog.auto_reconnect.setChecked(True)
    dialog.timeout.setValue(1234)
    dialog.cols.setValue(100)
    dialog.encoding.setCurrentText("cp437")
    dialog.accept()
    dialog.apply_to(project)
    assert (project.name, project.line_ending, project.local_echo) == ("New", "LF", True)
    assert (project.tcp.auto_reconnect, project.tcp.timeout_ms) == (True, 1234)
    assert (project.terminal.cols, project.terminal.encoding) == (100, "cp437")
    assert project.terminal.extra == {"x": 1}


# ---------------------------------------------------------------------- commands


def manager_for(qtbot: QtBot, *commands: Command) -> CommandManager:
    manager = CommandManager("Commands", Catalog(commands))
    qtbot.addWidget(manager)
    return manager


def set_row(manager: CommandManager, row: int, *texts: str) -> None:
    for column, text in enumerate(texts):
        manager._item(row, column).setText(text)


def test_manager_adds_with_the_command_alone(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("version", extra={"x": 1}))
    manager.add()
    set_row(manager, 1, "motor start")
    manager.add()
    manager.accept()
    assert [c.command for c in manager.catalog] == ["version", "motor start"], "empty rows are skipped"
    assert manager.catalog.by_command("version") == Command("version", extra={"x": 1})


def test_manager_duplicates_and_deletes(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("a", "x", "text", "cat", "F9"), Command("b"))
    manager.table.selectRow(0)
    manager.duplicate()
    manager.table.clearSelection()  # an earlier test may have left Ctrl pressed
    manager.table.selectRow(2)
    manager.delete()
    manager.accept()
    assert list(manager.catalog) == [
        Command("a", "x", "text", "cat", "F9"),
        Command("a (copy)", "", "text", "cat"),
    ]


@pytest.mark.parametrize(
    ("row", "problem"),
    [
        (("a", ""), "already in the catalog"),
        (("b", "x"), "already in use"),
        (("", "alias"), "empty"),
        (("b", "two words"), "not one word"),
        (("b", "", "", "", "Ctrl+R"), "used by termy"),
        (("b", "", "", "", "F9"), "used twice"),
        (("b", "", "", "", "nonsense"), "not a shortcut"),
    ],
)
def test_manager_explains_what_is_wrong(qtbot: QtBot, row: tuple[str, ...], problem: str) -> None:
    manager = manager_for(qtbot, Command("a", "x", shortcut="F9"))
    manager.add()
    set_row(manager, 1, *row)
    manager.accept()
    assert "Row 2" in manager.error.text()
    assert problem in manager.error.text()
    assert len(manager.catalog) == 1


@pytest.mark.parametrize("text", ["Ctrl+1", "F9", "Ctrl+Shift+M", "Alt+S"])
def test_usable_shortcuts(text: str) -> None:
    assert shortcut_problem(text, set()) == ""


@pytest.mark.parametrize("text", ["M", "Space", "F1", "Ctrl+C", "", "Ctrl+S"])
def test_unusable_shortcuts(text: str) -> None:
    assert shortcut_problem(text, set())


def test_manager_search(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("motor start", category="Motor"), Command("version"))
    manager.search.setText("MOTOR")
    assert [manager.table.isRowHidden(r) for r in range(2)] == [False, True]


def test_manager_import_and_export(qtbot: QtBot, tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    manager_for(qtbot, Command("a", "x"), Command("b")).export_to(path)
    other = manager_for(qtbot, Command("b", "mine"))
    other.import_from(path)
    assert "1 commands imported, 1 were there already" in other.error.text()
    other.accept()
    assert list(other.catalog) == [Command("b", "mine"), Command("a", "x")]
    other.import_from(tmp_path / "missing")
    assert "could not be read" in other.error.text()


def test_changed_commands_are_saved_and_used(window: MainWindow, qtbot: QtBot) -> None:
    window.set_commands(Catalog([Command("page main", "pm", shortcut="F9")]))
    assert [c.command for c in load(window.file.path).project.commands] == ["page main"]
    line = window.command_panel.input
    line.setFocus()
    qtbot.keyClick(line, Qt.Key.Key_F9)
    qtbot.waitUntil(lambda: line.text() == "page main")


def test_browser(qtbot: QtBot) -> None:
    browser = CommandBrowser()
    qtbot.addWidget(browser)
    catalog = Catalog([Command("motor start", "start", "Start it", "Motor"), Command("version")])
    browser.set_source(lambda: catalog)
    browser.set_recent(["help"])

    def shown() -> dict[str, list[str]]:
        top = [browser.tree.topLevelItem(i) for i in range(browser.tree.topLevelItemCount())]
        children = {t.text(0): [t.child(i) for i in range(t.childCount())] for t in top if t}
        return {title: [c.text(0) for c in items if c] for title, items in children.items()}

    assert shown() == {"Recently used": ["help"], "Motor": ["start"], "Other": ["version"]}
    browser.search.setText("START")
    assert shown() == {"Motor": ["start"]}
    group = browser.tree.topLevelItem(0)
    assert group is not None
    with qtbot.waitSignal(browser.loaded) as blocker:
        browser.tree.itemActivated.emit(group.child(0), 0)
    assert blocker.args == ["motor start"]


def test_browser_loads_into_the_input(window: MainWindow) -> None:
    window.browser.loaded.emit("motor start")
    assert window.command_panel.input.text() == "motor start"


# ---------------------------------------------------------------------- settings


def test_settings_survive_and_reject_nonsense(termy_home: Path) -> None:
    changed = Appearance("Consolas", 14, "#00ff00", "#000000", "bar", 6)
    settings = Settings()
    settings.appearance = changed
    del settings
    assert Settings().appearance == changed
    ini = termy_home / "termy.ini"
    assert ini.exists()
    ini.write_text(
        "[appearance]\nfont_size=abc\nforeground=nocolor\ncursor=laser\nhistory_rows=999\n", encoding="utf-8"
    )
    assert Settings().appearance == Appearance()


def test_settings_dialog(qtbot: QtBot) -> None:
    dialog = SettingsDialog(Appearance(cursor="bar"), monospaced(11))
    qtbot.addWidget(dialog)
    assert dialog.appearance.cursor == "bar"
    dialog.font_size.setValue(16)
    dialog.background.set_color("#102030")
    dialog.history_rows.setValue(7)
    a = dialog.appearance
    assert (a.font_size, a.background, a.history_rows) == (16, "#102030", 7)


def test_appearance_is_applied(window: MainWindow) -> None:
    before = window.terminal._cell_height
    window._apply_appearance(Appearance(font_size=24, background="#102030", history_rows=2))
    assert window.terminal._cell_height > before
    assert window.terminal._bg == QColor("#102030")
    for command in ("a", "b", "c"):
        window.command_panel.input.history.add(command)
    window.command_panel.strip.show_entries(window.command_panel.input.history.entries)
    assert window.command_panel.strip.count() == 2


@pytest.mark.parametrize(
    ("style", "corner", "bottom"),
    [("block", True, True), ("underline", False, True), ("bar", True, True), ("hidden", False, False)],
)
def test_cursor_styles(qtbot: QtBot, style: str, corner: bool, bottom: bool) -> None:
    widget = TerminalWidget(Screen(10, 3))
    qtbot.addWidget(widget)
    widget.resize(400, 300)
    widget.set_cursor_style(style)
    widget.show()
    qtbot.waitExposed(widget)
    image = widget.viewport().grab().toImage()
    scale = image.devicePixelRatio()
    foreground = QColor("#d4d4d4")

    def lit(y: float) -> bool:
        return image.pixelColor(int(0.5 * scale), int(y * scale)) == foreground

    assert (lit(2), lit(widget._cell_height - 1)) == (corner, bottom)


def test_window_geometry_is_remembered(window: MainWindow, qtbot: QtBot) -> None:
    window.resize(900, 500)
    size = window.size()
    window.close()
    again = MainWindow()
    qtbot.addWidget(again)
    assert again.size() == size
    again.close()
