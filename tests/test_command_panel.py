from __future__ import annotations

from datetime import datetime

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from termy.core.commands import Catalog, Command
from termy.core.history import Entry, History
from termy.ui.command_panel import CLICK_HELP, CommandPanel, HistoryStrip

Key = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
CATALOG = Catalog(
    [
        Command("motor start", "start", "Start the motor"),
        Command("get status", "status"),
        Command("motor stop", "stop"),
        Command("version"),
        Command("digital_in set <name> <value>", "di"),
    ]
)


class Rig:
    def __init__(self, qtbot: QtBot, history: list[str]) -> None:
        self.qtbot = qtbot
        self.panel = CommandPanel(history_rows=3)
        self.history = History()
        for entry in history:
            self.history.add(entry)
        self.panel.set_project(lambda: CATALOG, self.history)
        self.sent: list[str] = []
        self.added: list[str] = []
        self.from_history: list[str] = []  # sent at once by a click
        self.online = True
        self.panel.submitted.connect(self._on_submitted)
        self.panel.add_requested.connect(self.added.append)
        self.panel.send_requested.connect(self.from_history.append)
        qtbot.addWidget(self.panel)
        self.panel.show()
        qtbot.waitExposed(self.panel)
        self.input = self.panel.input
        self.input.setFocus()

    def _on_submitted(self, command: str) -> None:
        if self.online:
            self.sent.append(command)
            self.panel.accepted(command)

    def type(self, text: str) -> None:
        self.qtbot.keyClicks(self.input, text)

    def press(self, key: Qt.Key, modifier: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> str:
        self.qtbot.keyClick(self.input, key, modifier)
        return self.input.text()

    @property
    def popup(self) -> list[str]:
        p = self.input.popup
        return [p.item(i).text() for i in range(p.count())] if p.isVisible() else []


@pytest.fixture
def rig(qtbot: QtBot) -> Rig:
    return Rig(qtbot, ["one", "two", "three", "four"])


# ---------------------------------------------------------------------- sending


def test_enter_sends_and_clears(rig: Rig) -> None:
    rig.type("version")
    assert rig.press(Key.Key_Return) == ""
    assert rig.sent == ["version"]
    assert rig.history.commands[-1] == "version"


def test_alias_is_sent_as_its_command_and_stored_like_that(rig: Rig) -> None:
    rig.type("start")
    rig.press(Key.Key_Return)
    rig.type("di enable 1")
    rig.press(Key.Key_Return)
    assert rig.sent == ["motor start", "digital_in set enable 1"]
    assert rig.history.commands[-2:] == rig.sent


def test_ctrl_enter_sends_verbatim(rig: Rig) -> None:
    rig.type("start")
    rig.press(Key.Key_Return, CTRL)
    rig.type("a <b>")
    rig.press(Key.Key_Return, CTRL)
    assert rig.sent == ["start", "a <b>"]


def test_unfilled_placeholder_is_not_sent_and_selected(rig: Rig) -> None:
    rig.type("digital_in set <name> 1")
    rig.press(Key.Key_Return)
    assert rig.sent == []
    assert "<name>" in rig.panel.feedback.text()
    assert rig.input.selectedText() == "<name>"


def test_unsent_command_stays(rig: Rig) -> None:
    rig.online = False
    rig.type("version")
    assert rig.press(Key.Key_Return) == "version"
    assert "version" not in rig.history.commands


def test_empty_line_can_be_sent_but_is_not_stored(rig: Rig) -> None:
    rig.press(Key.Key_Return)
    assert rig.sent == [""]
    assert rig.history.commands[-1] == "four"


# ---------------------------------------------------------------------- completion


def test_the_example_of_the_spec_with_the_keyboard_alone(rig: Rig) -> None:
    rig.type("sta")
    assert rig.press(Key.Key_Tab) == "motor start"
    assert [line.split()[0] for line in rig.popup] == ["start", "status"]
    assert rig.press(Key.Key_Tab) == "get status"
    assert rig.press(Key.Key_Tab) == "motor start"
    assert rig.press(Key.Key_Backtab) == "get status"
    assert rig.sent == []
    assert rig.press(Key.Key_Return) == "get status"
    assert rig.sent == [], "the first Enter takes the suggestion"
    assert rig.popup == []
    rig.press(Key.Key_Return)
    assert rig.sent == ["get status"]


def test_up_and_down_choose_in_the_open_list(rig: Rig) -> None:
    rig.type("st")
    texts = [rig.press(Key.Key_Tab)]
    assert len(rig.popup) == 3
    texts += [rig.press(Key.Key_Down), rig.press(Key.Key_Down), rig.press(Key.Key_Up)]
    assert texts == ["motor start", "get status", "motor stop", "get status"]
    assert rig.input.popup.currentRow() == 1
    assert len(rig.popup) == 3, "the list stays open"
    rig.press(Key.Key_Return)
    rig.press(Key.Key_Return)
    assert rig.sent == ["get status"]
    assert rig.press(Key.Key_Up) == "get status", "without the list, it is the history"


def test_single_match_is_inserted_without_popup(rig: Rig) -> None:
    rig.type("vers")
    assert rig.press(Key.Key_Tab) == "version"
    assert rig.popup == []


def test_escape_restores_the_typed_text(rig: Rig) -> None:
    rig.type("st")
    rig.press(Key.Key_Tab)
    assert rig.press(Key.Key_Escape) == "st"
    assert rig.popup == []


def test_typing_closes_the_popup_and_goes_on(rig: Rig) -> None:
    rig.type("st")
    rig.press(Key.Key_Tab)
    rig.type(" now")
    assert rig.input.text() == "motor start now"
    assert rig.popup == []


def test_tab_without_match_changes_nothing_and_keeps_the_focus(rig: Rig) -> None:
    rig.type("zzz")
    assert rig.press(Key.Key_Tab) == "zzz"
    assert QApplication.focusWidget() is rig.input


def test_placeholders_are_visited_with_tab(rig: Rig) -> None:
    rig.type("digi")
    rig.press(Key.Key_Tab)
    assert rig.input.selectedText() == "<name>"
    rig.type("enable")
    rig.press(Key.Key_Tab)
    assert rig.input.selectedText() == "<value>"
    rig.type("1")
    rig.press(Key.Key_Return)
    assert rig.sent == ["digital_in set enable 1"]


LEARNED = ["dio set led_status 1", "dio set led_error 0", "dio set fan_enable true", "can filter 250000"]


def test_words_and_values_are_learned_from_the_history(qtbot: QtBot) -> None:
    rig = Rig(qtbot, LEARNED)
    rig.type("dio set l")
    assert rig.press(Key.Key_Tab) == "dio set led_error "
    assert [line.strip() for line in rig.popup] == ["led_error", "led_status"]
    assert rig.press(Key.Key_Tab) == "dio set led_status "
    assert rig.press(Key.Key_Return) == "dio set led_status "
    assert rig.sent == [] and rig.popup == []
    assert rig.press(Key.Key_Tab) == "dio set led_status 1", "one value: taken at once"
    assert rig.input.cursorPosition() == len("dio set led_status 1")


def test_word_completion_keeps_the_rest_of_the_line_and_escape_the_cursor(qtbot: QtBot) -> None:
    rig = Rig(qtbot, LEARNED)
    rig.type("dio set l 1")
    rig.input.setCursorPosition(len("dio set l"))
    assert rig.press(Key.Key_Tab) == "dio set led_error 1"
    assert rig.input.cursorPosition() == len("dio set led_error")
    assert rig.press(Key.Key_Escape) == "dio set l 1"
    assert rig.input.cursorPosition() == len("dio set l")


def test_a_click_on_the_list_leaves_the_focus_in_the_input(rig: Rig) -> None:
    """Simulated clicks never move the focus, real ones do without this flag."""
    assert rig.input.popup.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus


def test_clicking_a_suggestion_does_not_send(rig: Rig) -> None:
    rig.type("st")
    rig.press(Key.Key_Tab)
    popup = rig.input.popup
    rig.qtbot.mouseClick(
        popup.viewport(), Qt.MouseButton.LeftButton, pos=popup.visualItemRect(popup.item(2)).center()
    )
    assert rig.input.text() == "motor stop"
    assert rig.sent == []


# ---------------------------------------------------------------------- history


def test_up_and_down_with_unfinished_input(rig: Rig) -> None:
    rig.type("unfin")
    assert [rig.press(Key.Key_Up), rig.press(Key.Key_Up)] == ["four", "three"]
    assert [rig.press(Key.Key_Down), rig.press(Key.Key_Down), rig.press(Key.Key_Down)] == [
        "four",
        "unfin",
        "unfin",
    ]


def test_editing_a_loaded_command_starts_navigation_over(rig: Rig) -> None:
    rig.press(Key.Key_Up)
    rig.press(Key.Key_Up)
    rig.type("!")
    assert rig.press(Key.Key_Up) == "four"
    assert rig.press(Key.Key_Down) == "three!"


def test_search(rig: Rig) -> None:
    rig.press(Key.Key_R, CTRL)
    assert rig.popup == ["four", "three", "two", "one"]
    rig.type("o")
    assert rig.popup == ["four", "two", "one"]
    rig.press(Key.Key_R, CTRL)
    assert rig.press(Key.Key_Return) == "two"
    assert rig.sent == [], "the first Enter only takes the command over"
    rig.press(Key.Key_Return)
    assert rig.sent == ["two"]


def test_search_is_cancelled_by_escape(rig: Rig) -> None:
    rig.type("th")
    rig.press(Key.Key_R, CTRL)
    assert rig.popup == ["three"]
    rig.type("zz")
    assert rig.popup == []
    assert rig.press(Key.Key_Escape) == "th"


def test_search_without_result_keeps_the_text_on_enter(rig: Rig) -> None:
    rig.press(Key.Key_R, CTRL)
    rig.type("zz")
    assert rig.press(Key.Key_Return) == "zz"
    assert rig.sent == []


def line_center(strip: HistoryStrip, index: int) -> QPoint:
    """The middle of an entry of the history, as it is scrolled now; below the last one for a higher index."""
    block = strip.document().findBlockByNumber(min(index, strip.document().blockCount() - 1))
    area = strip.blockBoundingGeometry(block).translated(strip.contentOffset())
    below = max(0, index - strip.document().blockCount() + 1) * area.height()
    return QPoint(12, round(area.center().y() + below))


def click(rig: Rig, index: int, button: Qt.MouseButton = Qt.MouseButton.LeftButton) -> None:
    strip = rig.panel.strip
    rig.qtbot.mouseClick(strip.viewport(), button, pos=line_center(strip, index))


def test_strip_scrolls_through_all_commands(rig: Rig) -> None:
    strip = rig.panel.strip
    assert strip.shown == ["one", "two", "three", "four"]
    bar = strip.verticalScrollBar()
    assert bar.maximum() > 0
    assert bar.value() == bar.maximum(), "the newest are visible"
    bar.setValue(0)
    rig.type("five")
    rig.press(Key.Key_Return)
    assert bar.value() == bar.maximum(), "after sending, the newest is visible again"


def test_a_left_click_sends_and_a_right_click_puts_into_the_input(rig: Rig) -> None:
    rig.type("typed")
    click(rig, 2)
    assert rig.from_history == ["three"]
    assert rig.input.text() == "typed", "sending keeps what is typed"
    click(rig, 1, Qt.MouseButton.RightButton)
    assert rig.input.text() == "two"
    assert rig.from_history == ["three"]
    assert QApplication.focusWidget() is rig.input


def test_a_double_click_sends_once(rig: Rig) -> None:
    strip = rig.panel.strip
    point = line_center(strip, 3)
    rig.qtbot.mouseClick(strip.viewport(), Qt.MouseButton.LeftButton, pos=point)
    rig.qtbot.mouseDClick(strip.viewport(), Qt.MouseButton.LeftButton, pos=point)
    rig.qtbot.mouseRelease(strip.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert rig.from_history == ["four"]


def test_a_click_below_the_entries_does_nothing(qtbot: QtBot) -> None:
    rig = Rig(qtbot, ["only"])
    rig.type("typed")
    click(rig, 2)
    click(rig, 2, Qt.MouseButton.RightButton)
    assert rig.input.text() == "typed"
    assert rig.from_history == []


def test_history_can_be_selected_and_copied(rig: Rig) -> None:
    strip, view = rig.panel.strip, rig.panel.strip.viewport()
    rig.type("typed")
    a, b = line_center(strip, 1), line_center(strip, 2)
    rig.qtbot.mousePress(view, Qt.MouseButton.LeftButton, pos=QPoint(2, a.y()))
    rig.qtbot.mouseMove(view, QPoint(300, b.y()))
    rig.qtbot.mouseRelease(view, Qt.MouseButton.LeftButton, pos=QPoint(300, b.y()))
    assert strip.textCursor().selectedText().split("\u2029") == ["two", "three"]
    assert rig.input.text() == "typed", "selecting loads nothing"
    assert rig.from_history == [], "and sends nothing"  # Ctrl+C is Qt's own copy of the selection


def test_there_is_no_context_menu(rig: Rig) -> None:
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, line_center(rig.panel.strip, 1))
    rig.panel.strip.contextMenuEvent(event)
    assert event.isAccepted()
    assert QApplication.activePopupWidget() is None


def test_a_repeated_command_is_shown_each_time(rig: Rig) -> None:
    for _ in range(2):
        rig.type("version")
        rig.press(Key.Key_Return)
    assert rig.panel.strip.shown == ["one", "two", "three", "four", "version", "version"]


def test_times_under_the_mouse_always_or_never(rig: Rig) -> None:
    strip = rig.panel.strip
    sent = datetime(2026, 12, 1, 14, 3, 11).astimezone()
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=5)
    strip.show_entries([Entry("unknown"), Entry("same", sent), Entry("same", today)])
    tips = [strip.tip_at(line_center(strip, row)) for row in range(3)]
    assert tips == [
        CLICK_HELP,
        f"Sent 2026-12-01 14:03:11\n{CLICK_HELP}",
        f"Sent {today:%Y-%m-%d} 00:00:05\n{CLICK_HELP}",
    ]
    assert not strip._times.isVisible()
    strip.set_times("always")
    assert strip._times.isVisible()
    assert [text for _, text in strip.time_rows()] == ["", "2026-12-01", "00:00:05"]
    assert [area.center().y() for area, _ in strip.time_rows()] == pytest.approx(
        [line_center(strip, row).y() for row in range(3)], abs=3
    )
    strip.selectAll()
    assert strip.textCursor().selectedText() == "unknown\u2029same\u2029same", "times are not copied"
    click(rig, 1)
    assert rig.from_history == ["same"]
    strip.set_times("off")
    assert not strip._times.isVisible()
    assert strip.tip_at(line_center(strip, 1)) == CLICK_HELP


def test_the_history_can_not_be_edited(rig: Rig) -> None:
    rig.panel.strip.setFocus()
    rig.qtbot.keyClicks(rig.panel.strip, "x")
    assert rig.panel.strip.shown == ["one", "two", "three", "four"]


def test_the_send_button_does_the_same_as_enter(rig: Rig) -> None:
    rig.type("start")
    rig.qtbot.mouseClick(rig.panel.send_button, Qt.MouseButton.LeftButton)
    assert rig.sent == ["motor start"]
    assert QApplication.focusWidget() is rig.input


# ---------------------------------------------------------------------- editing


@pytest.mark.parametrize(
    ("key", "want"),
    [(Key.Key_U, "two  three"), (Key.Key_K, "one "), (Key.Key_W, "two  three")],
)
def test_shell_editing_can_be_undone(rig: Rig, key: Qt.Key, want: str) -> None:
    rig.type("one two  three")
    rig.input.setCursorPosition(4)
    assert rig.press(key, CTRL) == want
    assert rig.press(Key.Key_Z, CTRL) == "one two  three"


def test_ctrl_w_stops_at_the_previous_word(rig: Rig) -> None:
    rig.type("one two  ")
    assert rig.press(Key.Key_W, CTRL) == "one "


def test_ctrl_e_goes_to_the_end(rig: Rig) -> None:
    rig.type("abc")
    rig.press(Key.Key_Home)
    rig.press(Key.Key_E, CTRL)
    rig.type("d")
    assert rig.input.text() == "abcd"


def test_native_select_all_and_redo(rig: Rig) -> None:
    rig.type("abc")
    rig.press(Key.Key_A, CTRL)
    assert rig.input.selectedText() == "abc"
    rig.press(Key.Key_Backspace)
    assert rig.press(Key.Key_Z, CTRL) == "abc"
    assert rig.press(Key.Key_Y, CTRL) == ""


def test_loading_from_the_history_can_be_undone(rig: Rig) -> None:
    rig.type("typed")
    rig.press(Key.Key_Up)
    assert rig.press(Key.Key_Z, CTRL) == "typed"


# ---------------------------------------------------------------------- quick add


def test_quick_add(rig: Rig) -> None:
    rig.press(Key.Key_D, CTRL)
    rig.type("new command")
    rig.press(Key.Key_D, CTRL)
    assert rig.added == ["four", "new command"]
    assert rig.sent == []
