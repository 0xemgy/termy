"""Projects, commands and settings in the window."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QItemSelectionModel, QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QColor, QDropEvent
from PySide6.QtWidgets import QHeaderView, QMenu, QPushButton
from pytestqt.qtbot import QtBot

from termy.core.commands import Catalog, Command
from termy.core.history import History
from termy.core.project import (
    CanConfig,
    Project,
    ProjectFile,
    TcpConfig,
    TerminalConfig,
    load,
)
from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.transport.base import State, Transport
from termy.ui import command_manager, dialogs, main_window
from termy.ui.command_buttons import CommandButtons
from termy.ui.command_manager import ALIAS, COMMAND, SENDS, CommandManager, Row
from termy.ui.dialogs import SettingsDialog, SizeDialog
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
    project = Project("Bench")
    project.commands.add(Command("motor start", "start"))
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
    assert "missing" in "\n".join(window.command_panel.strip.notes)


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
    assert window.command_panel.input.history.commands == []
    (tmp_path / "file").write_text("")
    window.save_as(tmp_path / "file" / "x.termy")
    assert window.file.path == tmp_path / "copy.termy"


def test_switching_changes_everything(window: MainWindow, tmp_path: Path) -> None:
    other = Project("Other", terminal=TerminalConfig(40, 10, 5), line_ending="LF", tcp=TcpConfig("ecu", 7))
    ProjectFile(tmp_path / "other.termy", other).save()
    window.command_panel.input.history.add("only in bench")
    window.open_project(tmp_path / "other.termy")
    assert window.windowTitle().startswith("other.termy")
    assert (window._screen.cols, window._screen.rows, window._screen.scrollback.maxlen) == (40, 10, 5)
    assert window.project.line_ending == "LF"
    assert "nothing selected" in window.connection_status.details()
    assert window.project.tcp == TcpConfig("ecu", 7)
    assert window.command_panel.input.history.commands == []
    window.open_project(tmp_path / "bench.termy")
    assert (window._screen.cols, window._screen.rows) == (80, 23)
    assert window.command_panel.input.history.commands == ["only in bench"]


def test_the_last_project_is_opened_again(window: MainWindow, qtbot: QtBot, tmp_path: Path) -> None:
    window.close()
    again = MainWindow()
    qtbot.addWidget(again)
    assert again.file.path.name == "bench.termy"
    again.close()


def settings_dialog(
    qtbot: QtBot, project: Project | None = None, appearance: Appearance | None = None
) -> SettingsDialog:
    dialog = SettingsDialog(project or Project("p"), appearance or Appearance(), monospaced(11))
    qtbot.addWidget(dialog)
    return dialog


def test_settings_of_the_project(qtbot: QtBot) -> None:
    project = Project("p", terminal=TerminalConfig(extra={"x": 1}))
    dialog = settings_dialog(qtbot, project)
    dialog.tabs.setCurrentIndex(3)
    dialog.name.setText(" ")
    dialog.accept()
    assert not dialog.error.isHidden() and dialog.tabs.currentIndex() == 0, "the tab with the mistake"
    dialog.name.setText("New")
    dialog.line_ending.setCurrentText("LF")
    dialog.cols.setValue(100)
    dialog.terminal_history.setValue(500)
    dialog.accept()
    dialog.apply_to(project)
    assert (project.name, project.line_ending) == ("New", "LF")
    assert project.terminal == TerminalConfig(100, 23, 500, {"x": 1})


def test_only_changed_settings_are_applied(window: MainWindow, qtbot: QtBot) -> None:
    """Showing the project again would end the pause."""
    window.toggle_pause_display()
    dialog = settings_dialog(qtbot, window.project, window.settings.appearance)
    dialog.font_size.setValue(14)
    window.apply_settings(dialog)
    assert Settings().appearance.font_size == 14
    assert window.view == "paused"
    dialog.line_ending.setCurrentText("LF")
    window.apply_settings(dialog)
    assert load(window.file.path).project.line_ending == "LF"
    assert window.view == "live"


def test_timeout_and_reconnect_are_in_the_connection_dialog(window: MainWindow, qtbot: QtBot) -> None:
    window.project.transport = "tcp"
    dialog = window.connection_dialog()
    qtbot.addWidget(dialog)
    assert (dialog.timeout.value(), dialog.auto_reconnect.isChecked()) == (5000, False)
    dialog.timeout.setValue(1234)
    dialog.auto_reconnect.setChecked(True)
    dialog.accept()
    window.set_connection(dialog)
    stored = load(window.file.path).project.tcp
    assert (stored.timeout_ms, stored.auto_reconnect) == (1234, True)


# ---------------------------------------------------------------------- commands


def manager_for(qtbot: QtBot, *commands: Command) -> CommandManager:
    manager = CommandManager("Commands", Catalog(commands))
    qtbot.addWidget(manager)
    return manager


def set_row(manager: CommandManager, row: int, *texts: str) -> None:
    """Command and alias."""
    for column, text in zip((COMMAND, ALIAS), texts, strict=False):
        manager._item(row, column).setText(text)


def select(manager: CommandManager, *rows: int) -> None:
    """As Ctrl+click does."""
    manager.table.clearSelection()
    manager.table.setCurrentCell(rows[0], COMMAND, QItemSelectionModel.SelectionFlag.NoUpdate)
    for row in rows:
        index = manager.table.model().index(row, 0)
        flags = QItemSelectionModel.SelectionFlag
        manager.table.selectionModel().select(index, flags.Select | flags.Rows)


def commands_of(manager: CommandManager) -> list[str]:
    return [row.command for row in manager.rows]


def test_manager_adds_with_the_command_alone(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("version", extra={"x": 1}))
    manager.add()
    set_row(manager, 1, "motor start")
    manager.add()
    manager.accept()
    assert [c.command for c in manager.catalog] == ["version", "motor start"], "empty rows are skipped"
    assert manager.catalog.by_command("version") == Command("version", extra={"x": 1})


def test_manager_duplicates_and_keeps_the_command_selected(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("a", "x", {"y": 1}, False), Command("b"), Command("c"))
    select(manager, 0)
    manager.duplicate()
    assert (manager._selected(), manager.table.currentRow()) == ([0], 0)
    manager.duplicate()
    assert commands_of(manager) == ["a", "a (copy 2)", "a (copy)", "b", "c"]
    select(manager, 0, 3)
    manager.duplicate()
    assert manager._selected() == [0, 4], "each original, although the copies moved them"
    manager.undo()
    select(manager, 1, 3)
    manager.delete()
    assert manager._selected() == [1], "what is there now"
    manager.accept()
    assert list(manager.catalog) == [
        Command("a", "x", {"y": 1}, False),
        Command("a (copy)", "", {"y": 1}, False),
        Command("c"),
    ]


def test_buttons_of_the_manager_leave_the_focus_in_the_table(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("a"), Command("b"))
    buttons = {b.text(): b for b in manager.findChildren(QPushButton)}
    manager.show()
    manager.search.setFocus()
    select(manager, 1)
    for name in ("Duplicate", "Up", "Down", "Delete"):
        assert buttons[name].focusPolicy() is Qt.FocusPolicy.NoFocus
        buttons[name].click()
        assert manager.table.currentRow() == 1 - (name == "Up"), name
        assert manager.focusWidget() is manager.table, name


def test_manager_moves_rows(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, *(Command(c) for c in "abcde"))
    select(manager, 1)
    manager.move_selected(-1)
    manager.move_selected(-1)
    assert (commands_of(manager), manager._selected()) == (list("bacde"), [0]), "the first one stays"
    select(manager, 0, 2)
    manager.table.dropped.emit(5)  # dragged below the last row
    assert (commands_of(manager), manager._selected()) == (list("adebc"), [3, 4])
    manager.table.dropped.emit(1)
    assert (commands_of(manager), manager._selected()) == (list("abcde"), [1, 2])
    manager.move_selected(1)
    assert commands_of(manager) == list("adbce")
    assert keys_shown(manager) == ["F1", "F2", "F3", "F4", "F5"]


def test_a_drop_moves_rows_and_not_cells(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    manager = manager_for(qtbot, *(Command(c) for c in "abc"))
    manager.show()
    select(manager, 0)
    below_c = QPointF(manager.table.visualItemRect(manager._item(2, 0)).bottomLeft())
    none = Qt.KeyboardModifier.NoModifier
    data = QMimeData()
    event = QDropEvent(below_c, Qt.DropAction.MoveAction, data, Qt.MouseButton.LeftButton, none)
    monkeypatch.setattr(QDropEvent, "source", lambda _: manager.table)
    manager.table.dropEvent(event)
    assert commands_of(manager) == ["b", "c", "a"]
    assert event.dropAction() is Qt.DropAction.IgnoreAction, "Qt must not delete the row"


def test_manager_undo_and_redo(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("a"), Command("b"))
    manager.undo()
    set_row(manager, 0, "a2")
    manager._item(1, SENDS).setCheckState(Qt.CheckState.Unchecked)
    select(manager, 0)
    manager.delete()
    assert commands_of(manager) == ["b"]
    manager.undo()
    assert commands_of(manager) == ["a2", "b"] and not manager.rows[1].sends
    manager.undo()
    manager.undo()
    assert commands_of(manager) == ["a", "b"] and manager.rows[1].sends
    manager.redo()
    assert commands_of(manager) == ["a2", "b"]
    set_row(manager, 1, "b2")
    manager.redo()
    assert commands_of(manager) == ["a2", "b2"], "a change ends what can be redone"


def test_manager_copies_and_pastes(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    content = QMimeData()

    class Board:
        def setMimeData(self, data: QMimeData) -> None:
            nonlocal content
            content = data

        def mimeData(self) -> QMimeData:
            return content

    monkeypatch.setattr(command_manager, "QGuiApplication", SimpleNamespace(clipboard=Board))
    manager = manager_for(qtbot, Command("a", "x", {"y": 1}, False), Command("b"), Command("c"))
    manager.paste()
    assert len(manager.rows) == 3, "nothing to paste"
    select(manager, 0)
    manager.copy()
    assert content.text() == "x\ta\n"
    select(manager, 1)
    manager.paste()
    assert commands_of(manager) == ["a", "b", "a (copy)", "c"] and manager._selected() == [2]
    assert manager.rows[2] == Row("", "a (copy)", False, {"y": 1})
    select(manager, 0)
    manager.cut()
    select(manager, 2)
    manager.paste()
    assert commands_of(manager) == ["b", "a (copy)", "c", "a"]
    assert manager.rows[3].alias == "x", "free again after cutting"
    content = QMimeData()
    content.setText("version\n\nst\tstatus\n")
    manager.paste()
    assert manager.rows[4:] == [Row("", "version"), Row("st", "status")]


def test_hidden_rows_are_not_deleted(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("motor start"), Command("version"))
    select(manager, 0, 1)
    manager.search.setText("motor")
    manager.delete()
    assert commands_of(manager) == ["version"]


@pytest.mark.parametrize(
    ("row", "problem"),
    [
        (("a", ""), "already in the catalog"),
        (("b", "x"), "already in use"),
        (("", "alias"), "empty"),
        (("b", "two words"), "not one word"),
    ],
)
def test_manager_explains_what_is_wrong(qtbot: QtBot, row: tuple[str, ...], problem: str) -> None:
    manager = manager_for(qtbot, Command("a", "x"))
    manager.add()
    set_row(manager, 1, *row)
    manager.accept()
    assert "Row 2" in manager.error.text()
    assert problem in manager.error.text()
    assert len(manager.catalog) == 1


def keys_shown(manager: CommandManager) -> list[str]:
    items = [manager.table.verticalHeaderItem(r) for r in range(manager.table.rowCount())]
    return [item.text() for item in items if item]


def test_only_the_first_twelve_rows_have_a_key(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, *(Command(f"c{i}") for i in range(14)))
    assert keys_shown(manager)[11:] == ["F12", "13", "14"]
    manager.table.selectRow(0)
    manager.delete()
    assert keys_shown(manager)[11:] == ["F12", "13"]


def test_manager_search(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("motor start"), Command("version"))
    manager.search.setText("MOTOR")
    assert [manager.table.isRowHidden(r) for r in range(2)] == [False, True]


def test_every_column_of_the_manager_can_be_resized(qtbot: QtBot) -> None:
    manager = manager_for(qtbot, Command("a"))
    manager.show()
    header = manager.table.horizontalHeader()
    modes = {header.sectionResizeMode(c) for c in range(header.count())}
    assert modes == {QHeaderView.ResizeMode.Interactive}
    alias = header.sectionSize(0)
    header.resizeSection(1, 600)
    assert (header.sectionSize(0), header.sectionSize(1)) == (alias, 600)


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
    window.set_commands(Catalog([Command("page main", "pm")]))
    assert [c.command for c in load(window.file.path).project.commands] == ["page main"]
    transport = Loopback()
    window.controller.connect_to(transport)
    line = window.command_panel.input
    line.setFocus()
    qtbot.keyClick(line, Qt.Key.Key_F1)
    qtbot.waitUntil(lambda: transport.sent == b"page main\r")


class Buttons:
    def __init__(self, qtbot: QtBot, catalog: Catalog) -> None:
        self.qtbot = qtbot
        self.bar = CommandButtons()
        qtbot.addWidget(self.bar)
        self.bar.resize(600, 60)
        self.bar.set_commands(catalog)
        qtbot.waitExposed(self.bar)
        self.sent: list[str] = []
        self.loaded: list[str] = []
        self.bar.send_requested.connect(self.sent.append)
        self.bar.loaded.connect(self.loaded.append)

    def click(self, index: int, button: Qt.MouseButton = Qt.MouseButton.LeftButton) -> None:
        self.qtbot.mouseClick(self.bar.buttons[index], button)


CATALOG = Catalog(
    [
        Command("motor start", "start"),
        Command("motor stop", "stop"),
        Command("version"),
    ]
)


def test_buttons_show_name_and_key(qtbot: QtBot) -> None:
    b = Buttons(qtbot, CATALOG)
    assert [x.text() for x in b.bar.buttons] == ["start (F1)", "stop (F2)", "version (F3)"]
    assert b.bar.buttons[0].toolTip().startswith("motor start\n")
    b.bar.set_commands(Catalog([Command("a & b"), Command("x" * 40)]))
    assert [x.text() for x in b.bar.buttons] == ["a && b (F1)", "x" * 29 + "… (F2)"]


def test_buttons_left_click_sends_right_click_inserts(qtbot: QtBot) -> None:
    b = Buttons(qtbot, CATALOG)
    b.click(0)
    b.click(2, Qt.MouseButton.RightButton)
    b.click(2, Qt.MouseButton.MiddleButton)
    assert (b.sent, b.loaded) == (["motor start"], ["version"])


def test_a_double_click_on_a_button_sends_once(qtbot: QtBot) -> None:
    b = Buttons(qtbot, CATALOG)
    button = b.bar.buttons[2]
    b.click(2)
    qtbot.mouseDClick(button, Qt.MouseButton.LeftButton)
    qtbot.mouseRelease(button, Qt.MouseButton.LeftButton)
    assert b.sent == ["version"]


def test_the_button_under_the_mouse_is_highlighted(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    window.set_commands(Catalog([Command("motor start"), Command("stop")]))
    qtbot.wait(50)
    window.command_buttons.buttons[1].setEnabled(False)
    for button, changes in zip(window.command_buttons.buttons, (True, False), strict=True):
        point = QPoint(4, button.height() // 2)
        size, color = button.size(), button.grab().toImage().pixelColor(point)
        button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse)
        assert (button.grab().toImage().pixelColor(point) != color) is changes
        assert button.sizeHint() == button.size() == size


def test_buttons_wrap_and_vanish_without_commands(window: MainWindow, qtbot: QtBot) -> None:
    bar = window.command_buttons
    height = window.height()
    window.set_commands(Catalog(Command(f"command {i}") for i in range(30)))
    qtbot.wait(50)
    assert window.height() < height + 120, "only the rows that are needed"
    window.terminal.setMinimumSize(0, 50)
    window.resize(900, 600)
    qtbot.waitUntil(lambda: len({b.y() for b in bar.buttons}) > 1)
    assert all(b.geometry().right() <= bar.width() for b in bar.buttons)
    assert bar.buttons[-1].geometry().bottom() <= bar.height()
    assert bar.geometry().top() > window.command_panel.geometry().top()
    window.set_commands(Catalog())
    assert not bar.isVisible()


def test_commands_are_configured_in_the_menu(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(CommandManager, "exec", lambda self: opened.append(self.windowTitle()) or 0)
    next(a for a in window.findChildren(QAction) if a.text() == "&Commands…").trigger()
    assert opened == ["Commands of Bench"]


def test_buttons_send_and_keeps_what_is_typed(window: MainWindow) -> None:
    transport = Loopback()
    window.controller.connect_to(transport)
    window.command_panel.input.setText("unfinished")
    window.command_buttons.send_requested.emit("motor start")
    assert transport.sent == b"motor start\r"
    assert window.command_panel.input.text() == "unfinished"
    assert window.command_panel.strip.shown == ["motor start"]
    window.command_buttons.send_requested.emit("set <name>")
    assert transport.sent == b"motor start\r", "placeholders have to be filled in"
    assert window.command_panel.input.text() == "set <name>"


def test_the_history_sends_through_the_same_path(window: MainWindow) -> None:
    transport = Loopback()
    window.controller.connect_to(transport)
    window.command_panel.input.setText("unfinished")
    window.command_panel.strip.send_requested.emit("motor start")
    window.command_panel.strip.send_requested.emit("set <name>")
    assert transport.sent == b"motor start\r"
    assert window.command_panel.input.text() == "set <name>", "placeholders have to be filled in"


def test_the_first_twelve_commands_have_the_function_keys(window: MainWindow) -> None:
    """User, 2026-12-12: by position. Whether a key sends is set for each command."""
    transport = Loopback()
    window.controller.connect_to(transport)
    commands = [Command("stop"), Command("set <x>"), Command("careful", key_sends=False)]
    window.set_commands(Catalog([*commands, *(Command(f"c{i}") for i in range(12))]))
    assert [s.key().toString() for s in window._shortcuts] == [f"F{i}" for i in range(1, 13)]
    assert [b.text() for b in window.command_buttons.buttons][:2] == ["stop (F1)", "set <x> (F2)"]
    assert window.command_buttons.buttons[12].text() == "c9"
    window._shortcuts[2].activated.emit()
    assert (window.command_panel.input.text(), transport.sent) == ("careful", b"")
    stop, placeholder = window._shortcuts[:2]
    assert not stop.autoRepeat()
    window.command_panel.input.setText("typing")
    stop.activated.emit()
    assert (window.command_panel.input.text(), transport.sent) == ("typing", b"stop\r")
    placeholder.activated.emit()
    assert (window.command_panel.input.text(), transport.sent) == ("set <x>", b"stop\r")


def test_buttons_without_connection_explains(window: MainWindow) -> None:
    window.command_buttons.send_requested.emit("motor start")
    assert "Not connected" in "\n".join(window.command_panel.strip.notes)
    assert window.command_panel.input.history.commands == []


def test_the_command_line_stays_at_the_bottom_without_gaps(window: MainWindow, qtbot: QtBot) -> None:
    window._apply_appearance(Appearance(history_rows=8))
    window.terminal.setMinimumHeight(50)
    window.resize(900, 600)
    for rows, height in ((8, 600), (4, 600), (4, 900), (5, 500)):
        window._apply_appearance(Appearance(history_rows=rows))
        window.terminal.setMinimumHeight(50)
        window.resize(900, height)
        qtbot.wait(50)
        panel = window.command_panel
        assert panel.height() == panel.sizeHint().height()
        assert window.terminal.geometry().bottom() + 1 == panel.geometry().top()
        assert panel.input.geometry().top() - panel.strip.geometry().bottom() < 12


def test_menus(window: MainWindow) -> None:
    found = (a.menu() for a in window.menuBar().actions())
    menus = {m.title().replace("&", ""): m for m in found if isinstance(m, QMenu)}
    assert list(menus) == [
        "File",
        "Connection",
        "Scripts",
        "Snapshots",
        "Recording",
        "Configuration",
        "Help",
    ]

    def texts(name: str) -> list[str]:
        return [a.text().replace("&", "").split("\t")[0] for a in menus[name].actions() if a.text()]

    assert not any("Settings" in text for text in texts("File")), "one window for all (ADR-037)"
    assert texts("Connection") == ["Connect", "Disconnect", "Settings…"]
    assert texts("Scripts") == ["Stop Script"]
    assert texts("Configuration") == ["Commands…", "Scripts…", "Settings…"]
    assert all("Recording" in text for text in texts("Recording"))
    assert texts("Help") == ["Keyboard Shortcuts", "Unsupported Sequences…"]
    assert texts("Snapshots")[0] == "Take Snapshot"
    keys = {a.shortcut().toString() for a in window.findChildren(QAction)}
    assert {"Ctrl+F3", "Ctrl+F4"} <= keys
    assert not keys & {f"F{n}" for n in range(1, 13)}, "F1 to F12 belong to the commands"


def test_buttons_load_into_the_input(window: MainWindow) -> None:
    window.command_buttons.loaded.emit("motor start")
    assert window.command_panel.input.text() == "motor start"


# ---------------------------------------------------------------------- settings


def test_settings_survive_and_reject_nonsense(termy_home: Path) -> None:
    changed = Appearance("Consolas", 14, "#00ff00", "#000000", 0, 6, 0)
    settings = Settings()
    settings.appearance = changed
    del settings
    assert Settings().appearance == changed
    ini = termy_home / "termy.ini"
    assert ini.exists()
    ini.write_text(
        "[appearance]\nfont_size=abc\nforeground=nocolor\ncursor=laser\nhistory_rows=0\n",
        encoding="utf-8",
    )
    assert Settings().appearance == Appearance()


def test_settings_dialog(qtbot: QtBot) -> None:
    dialog = settings_dialog(qtbot, appearance=Appearance(show_cursor=0))
    assert dialog.appearance.show_cursor == 0
    dialog.font_size.setValue(16)
    dialog.background.set_color("#102030")
    dialog.history_rows.setValue(7)
    a = dialog.appearance
    assert (a.font_size, a.background, a.history_rows) == (16, "#102030", 7)


def test_appearance_is_applied(window: MainWindow) -> None:
    before = window.terminal._cell_height
    window._apply_appearance(Appearance(font_size=24, background="#102030", history_rows=4))
    assert window.terminal._cell_height > before
    assert window.terminal._bg == QColor("#102030")
    for command in "abcdef":
        window.command_panel.input.history.add(command)
    window.command_panel.strip.show_entries(window.command_panel.input.history.entries)
    assert window.command_panel.strip.shown == list("abcdef"), "all of them; four rows are visible"
    assert window.command_panel.strip.verticalScrollBar().maximum() > 0


@pytest.mark.parametrize(
    ("wanted", "loaded", "kind", "connects"),
    [(1, True, "tcp", True), (0, True, "tcp", False), (1, False, "tcp", False), (1, True, "can", False)],
)
def test_connecting_at_start(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch, wanted: int, loaded: bool, kind: str, connects: bool
) -> None:
    monkeypatch.setattr(main_window, "TcpTransport", lambda config: Loopback())
    window._apply_appearance(Appearance(connect_at_start=wanted))
    window.project.transport = kind
    window.project.can = CanConfig(channel="PCAN_USBBUS1", device_id=1)
    if not loaded:
        window.file.path.unlink()
    window.connect_at_start()
    assert (window.controller.state is State.CONNECTED) is connects
    missing = "adapter of the project (PCAN_USBBUS1) was not found" in "\n".join(
        window.command_panel.strip.notes
    )
    assert missing is (kind == "can")


def test_a_project_without_a_connection_is_not_connected_at_start(window: MainWindow) -> None:
    """The default is to connect, but not before a connection was configured (user, 2026-12-12)."""
    assert window.settings.appearance.connect_at_start
    window.project.transport = "can"
    window.project.can = CanConfig()
    window.connect_at_start()
    assert window.controller.state is State.DISCONNECTED
    assert window.command_panel.strip.notes == [], "no complaint either"


def test_the_window_is_as_large_as_its_content(window: MainWindow, qtbot: QtBot) -> None:
    """User, 2026-12-12 (D29). What is added and removed again leaves the same size."""
    terminal = window.terminal

    def size() -> tuple[int, int]:
        qtbot.wait(50)
        assert window.minimumSize() == window.maximumSize() == window.size()
        grid = (terminal.model.cols * terminal._cell_width, terminal.model.rows * terminal._cell_height)
        assert terminal.height() == grid[1], "not a pixel more"
        assert terminal.horizontalScrollBar().maximum() == 0
        assert window.command_buttons.geometry().bottom() < window.statusBar().geometry().top()
        return window.width(), window.height()

    start = size()
    window.command_panel.show_error("long " * 100)
    window.show_info("long " * 100)
    assert size() == start, "messages"
    window.playback_bar.show()
    assert size()[1] > start[1]
    window.playback_bar.hide()
    assert size() == start
    commands = window.project.commands
    window.set_commands(Catalog(Command(f"command {i}") for i in range(30)))
    assert size()[1] > start[1]
    window.set_commands(commands)
    assert size() == start
    window._apply_appearance(Appearance(history_rows=6))
    assert size()[1] > start[1]
    window._apply_appearance(Appearance())
    terminal.resize_screen(60, 15)
    assert size() < start and size()[1] < start[1]
    terminal.resize_screen(80, 23)
    assert size() == start


def test_a_grid_larger_than_the_screen_leaves_the_window_to_the_user(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.terminal.resize_screen(80, 300)
    qtbot.wait(50)
    assert window.maximumHeight() > window.height()
    assert window.frameGeometry().height() <= window.screen().availableGeometry().height()
    window.resize(window.width() - 50, window.height() - 50)
    window.terminal.resize_screen(80, 23)
    qtbot.wait(50)
    assert window.minimumSize() == window.maximumSize()


@pytest.mark.parametrize("shown", [True, False])
def test_the_cursor_is_a_block_or_hidden(qtbot: QtBot, shown: bool) -> None:
    widget = TerminalWidget(Screen(10, 3))
    qtbot.addWidget(widget)
    widget.resize(400, 300)
    widget.set_cursor_shown(shown)
    widget.show()
    qtbot.waitExposed(widget)
    image = widget.viewport().grab().toImage()
    scale = image.devicePixelRatio()
    for y in (2, widget._cell_height - 1):
        color = image.pixelColor(int((widget._left + 0.5) * scale), int(y * scale))
        assert (color == QColor("#d4d4d4")) is shown


def test_the_position_of_the_window_is_remembered(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    window.move(window.pos() + QPoint(30, 20))
    qtbot.wait(50)
    position, size = window.pos(), window.size()
    window.showMaximized()  # as older versions could store it
    window.showNormal()
    window.close()
    again = MainWindow()
    qtbot.addWidget(again)
    again.show()
    qtbot.wait(50)
    assert (again.pos(), again.size()) == (position, size)
    assert not again.isMaximized()
    again.close()


# ---------------------------------------------------------------------- view


def test_the_title_names_the_file(window: MainWindow, tmp_path: Path) -> None:
    assert window.windowTitle() == f"bench.termy – {tmp_path} – termy"
    window.save_as(tmp_path / "copy.termy")
    assert window.windowTitle().startswith("copy.termy")
    assert window.project.name == "copy", "Save As gives the project the name of the file"


def test_the_cursor_can_be_switched_off(window: MainWindow, qtbot: QtBot) -> None:
    dialog = settings_dialog(qtbot, window.project, window.settings.appearance)
    dialog.show_cursor.setChecked(False)
    window.apply_settings(dialog)
    assert not window.terminal._show_cursor
    assert Settings().appearance.show_cursor == 0


def test_pause_is_in_the_context_menus(window: MainWindow) -> None:
    """User, 2026-12-13: instead of the View menu. The key works as before."""
    for menu in (window.terminal.context_menu(), window.command_panel.input.context_menu()):
        pause = next(a for a in menu.actions() if a.text() == "Pause Display")
        assert pause.shortcut().toString() == "Pause"
        pause.trigger()
        assert window.view == "paused" and pause.isChecked()
        pause.trigger()
        assert window.view == "live" and not pause.isChecked()
        menu.deleteLater()


def test_row_and_column(window: MainWindow) -> None:
    label = window._position_label
    terminal = window.terminal
    assert label.text() == "Row –, Col –"
    width = label.width()
    terminal.hovered.emit(3, 14)
    assert label.text() == "Row 3, Col 14"
    window._screen.y, window._screen.x = 4, 6
    window.controller.screen_changed.emit()
    terminal.hovered.emit(0, 0)
    assert label.text() == "Row 3, Col 14", "the last one; the cursor of the device would flicker"
    terminal.hovered.emit(23, 80)
    assert label.sizeHint().width() <= label.maximumWidth(), "the widest one fits"
    assert label.width() == width and label.minimumWidth() == label.maximumWidth()


def test_the_size_can_be_changed_in_the_status_bar(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fill_in(dialog: SizeDialog) -> int:
        assert (dialog.cols.value(), dialog.rows.value()) == (80, 23)
        dialog.cols.setValue(100)
        dialog.rows.setValue(30)
        return 1

    monkeypatch.setattr(SizeDialog, "exec", fill_in)
    window.show()
    qtbot.mouseClick(window._size_label, Qt.MouseButton.LeftButton)
    assert (window._screen.cols, window._screen.rows) == (100, 30)
    stored = load(window.file.path).project.terminal
    assert (stored.cols, stored.rows) == (100, 30)
    assert window._size_label.text() == "100 \N{MULTIPLICATION SIGN} 30"


def test_there_is_no_margin_beside_the_grid(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    qtbot.wait(50)
    terminal = window.terminal
    assert terminal.viewport().width() == terminal.model.cols * terminal._cell_width
    assert terminal._left == 0
    assert terminal.width() == terminal.viewport().width(), "no empty scroll bar either"


def test_hovering_reports_the_cell(qtbot: QtBot) -> None:
    widget = TerminalWidget(Screen(10, 3, 5))
    qtbot.addWidget(widget)
    widget.resize(600, 400)
    widget.show()
    qtbot.waitExposed(widget)
    seen: list[tuple[int, int]] = []
    widget.hovered.connect(lambda row, column: seen.append((row, column)))
    width, height = widget._cell_width, widget._cell_height
    for x, y in ((1, 1), (width * 9 + 2, height * 2 + 2), (width * 10 + 2, 1), (1, height * 3 + 2), (-5, 1)):
        widget._emit_hovered(QPoint(widget._left + x, y))
    assert seen == [(1, 1), (3, 10), (0, 0), (0, 0), (0, 0)]


def test_unsupported_sequences_can_be_looked_up(window: MainWindow) -> None:
    assert "no sequence" in window.unsupported_text()
    Parser(window._screen).feed(b"\x1b[?1049h\x1b[?1049h\x1bY")
    assert "2 x  CSI ?1049h" in window.unsupported_text()
    assert "ESC Y" in window.unsupported_text()


def test_unsupported_sequences_can_be_copied(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied: list[str] = []
    clipboard = SimpleNamespace(setText=copied.append)
    monkeypatch.setattr(dialogs, "QGuiApplication", SimpleNamespace(clipboard=lambda: clipboard))
    dialog = dialogs.TextDialog("Title", "     1 x  ESC 1")
    qtbot.addWidget(dialog)
    dialog.copy_button.click()
    assert copied == ["     1 x  ESC 1"]
    dialog.text.selectAll()
    assert dialog.text.textCursor().selectedText() == "     1 x  ESC 1"
    assert dialog.text.isReadOnly()


def test_the_terminal_asks_for_room_for_all_rows(window: MainWindow) -> None:
    rows, height = window._screen.rows, window.terminal._cell_height
    assert window.terminal.minimumHeight() > height * 3
    window.terminal.resize_screen(80, 5)
    assert window.terminal.minimumHeight() == 5 * height
    assert rows == 23


def test_settings_can_be_restored(qtbot: QtBot) -> None:
    changed = Appearance("Consolas", 20, "#00ff00", "#102030", 0, 9, 0)
    dialog = settings_dialog(qtbot, appearance=changed)
    assert dialog.appearance == changed
    dialog.defaults_button.click()
    assert dialog.appearance == changed, "only the tab that is shown"
    for tab in (2, 3):  # Appearance, General
        dialog.tabs.setCurrentIndex(tab)
        dialog.defaults_button.click()
    assert dialog.appearance == Appearance()


def test_project_settings_can_be_restored(qtbot: QtBot) -> None:
    project = Project("Name", terminal=TerminalConfig(40, 10, 5))
    project.line_ending = "LF"
    project.tcp = TcpConfig("ecu", 7, 1, True)
    dialog = settings_dialog(qtbot, project)
    for tab in range(dialog.tabs.count()):
        dialog.tabs.setCurrentIndex(tab)
        dialog.defaults_button.click()
    dialog.apply_to(project)
    default = Project("Name")
    assert project.name == "Name"
    assert project.line_ending == "CR"
    assert project.terminal == default.terminal
    assert project.tcp == TcpConfig("ecu", 7, 1, True), "TCP is in the connection dialog"


def test_clearing_the_history_asks_first(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    window.command_panel.accepted("version")
    history = window.command_panel.input.history
    monkeypatch.setattr(window, "ask", lambda text: False)
    window.command_panel.strip.clear_requested.emit(False)
    assert history.commands == ["version"]
    monkeypatch.setattr(window, "ask", lambda text: "1 commands" in text)
    window.command_panel.strip.clear_requested.emit(False)
    assert history.commands == []
    assert History(history._path).commands == [], "also in the file"
