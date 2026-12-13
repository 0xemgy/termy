from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QMenu
from pytestqt.qtbot import QtBot

from termy.core.commands import Catalog, Command
from termy.core.history import Entry, History
from termy.ui import command_panel
from termy.ui.command_panel import CLICK_HELP, CommandPanel, HistoryStrip

Key = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
CATALOG = Catalog(
    [
        Command("motor start", "start"),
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
    assert "<name>" in rig.panel.strip.notes[-1]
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


def test_the_menu_is_beside_the_commands(rig: Rig) -> None:
    """On a command, the right click puts it into the input (user, 2026-12-12)."""
    strip = rig.panel.strip

    def right_click(point: QPoint) -> QMenu | None:
        strip.contextMenuEvent(
            QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, strip.mapToGlobal(point))
        )
        popup = QApplication.activePopupWidget()
        return popup if isinstance(popup, QMenu) else None

    on_command = line_center(strip, 1)
    assert right_click(on_command) is None
    menu = right_click(QPoint(strip.viewport().width() - 5, on_command.y()))
    assert menu is not None
    asked: list[bool] = []
    strip.clear_requested.connect(asked.append)
    action, scripts = menu.actions()
    assert not scripts.isEnabled(), "there are none"
    assert action.isEnabled() and "Clear" in action.text()
    action.trigger()
    menu.close()
    assert asked == [False]
    rig.panel.show_error("lost")
    rig.panel.clear_history()
    assert strip.shown == [] and rig.history.commands == []
    assert not strip.menu().actions()[0].isEnabled()


def test_only_the_text_of_a_command_is_clicked_and_highlighted(rig: Rig) -> None:
    strip = rig.panel.strip
    on_text = line_center(strip, 2)
    beside = QPoint(strip.viewport().width() - 5, on_text.y())

    def move(point: QPoint) -> None:
        """Not the real pointer: the user may be moving it."""
        none = Qt.MouseButton.NoButton
        where = QPointF(point)
        strip.mouseMoveEvent(
            QMouseEvent(QEvent.Type.MouseMove, where, where, none, none, Qt.KeyboardModifier.NoModifier)
        )

    move(on_text)
    [mark] = strip.extraSelections()
    assert mark.cursor.selectedText() == "three"  # type: ignore[attr-defined]
    move(beside)
    assert not strip.extraSelections()
    rig.qtbot.mouseClick(strip.viewport(), Qt.MouseButton.LeftButton, pos=beside)
    assert rig.from_history == []


def test_the_highlight_follows_what_a_click_would_send(rig: Rig) -> None:
    """After a new command, another one is under the mouse, although that didn't move."""
    strip = rig.panel.strip
    strip._mouse = line_center(strip, 3)
    rig.panel.remember("five")
    [mark] = strip.extraSelections()
    assert mark.cursor.selectedText() == strip.entry_at(strip._mouse) == "five"  # type: ignore[attr-defined]


def test_a_repeated_command_is_shown_each_time(rig: Rig) -> None:
    for _ in range(2):
        rig.type("version")
        rig.press(Key.Key_Return)
    assert rig.panel.strip.shown == ["one", "two", "three", "four", "version", "version"]


def test_times_are_right_of_the_commands(rig: Rig) -> None:
    strip = rig.panel.strip
    sent = datetime(2026, 12, 1, 14, 3, 11).astimezone()
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=5)
    strip.show_entries([Entry("unknown"), Entry("same", sent), Entry("same", today, "Warm-up")])
    tips = [strip.tip_at(line_center(strip, row)) for row in range(3)]
    assert tips == [
        CLICK_HELP,
        f"Sent 2026-12-01 14:03:11\n{CLICK_HELP}",
        f"Sent {today:%Y-%m-%d} 00:00:05 by the script Warm-up\n{CLICK_HELP}",
    ]
    marks = [strip.mark_tip_at(area.center()) for area, _ in strip.time_rows()]
    assert marks == ["", "", "► Sent by the script Warm-up"]
    assert strip.menu().actions()[1].isEnabled()
    assert strip._times.isVisible()
    assert strip._times.geometry().left() > strip.viewport().geometry().right()
    assert [text for _, text in strip.time_rows()] == ["", "12-01 14:03:11", "► 00:00:05"]
    assert [area.center().y() for area, _ in strip.time_rows()] == pytest.approx(
        [line_center(strip, row).y() for row in range(3)], abs=3
    )
    strip.selectAll()
    assert strip.textCursor().selectedText() == "unknown\u2029same\u2029same", "times are not copied"
    click(rig, 1)
    assert rig.from_history == ["same"]


def test_commands_get_their_date_after_midnight(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    strip = rig.panel.strip
    now = datetime.now().astimezone()
    strip.show_entries([Entry("late", now)])
    width = strip._times.width()
    tomorrow = now.date() + timedelta(days=1)
    monkeypatch.setattr(command_panel, "date", SimpleNamespace(today=lambda: tomorrow))
    [(area, text)] = strip.time_rows()
    assert text == f"{now:%m-%d %H:%M:%S}"
    assert strip.fontMetrics().horizontalAdvance("► " + text) <= area.width() < width


def test_commands_of_another_year_have_only_the_date(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """User, 2026-12-13 (D39). The column doesn't get wider; the tooltip has the time."""
    strip = rig.panel.strip
    last, first = (datetime(*at).astimezone() for at in ((2026, 12, 31, 23, 59, 58), (2027, 1, 1, 8, 15, 40)))
    strip.show_entries([Entry("old", last), Entry("new", first)])
    monkeypatch.setattr(command_panel, "date", SimpleNamespace(today=lambda: date(2027, 1, 2)))
    (area, old), (_, new) = strip.time_rows()
    assert (old, new) == ("2026-12-31", "01-01 08:15:40")
    assert strip.fontMetrics().horizontalAdvance("► " + old) <= area.width()
    assert "2026-12-31 23:59:58" in strip.tip_at(line_center(strip, 0))


def test_errors_are_rows_below_the_last_command(rig: Rig) -> None:
    """User, 2026-12-12 (D30): as in a shell, and nothing is covered."""
    strip = rig.panel.strip
    rig.panel.show_error("Not acknowledged")
    rig.panel.remember("five")
    assert strip.shown[-3:] == ["four", "▲ Not acknowledged", "five"]
    color = strip.document().findBlockByNumber(4).begin().fragment().charFormat().foreground().color()
    assert color == command_panel._NOTE_COLOR
    assert rig.history.commands[-2:] == ["four", "five"], "not part of the history"
    assert [bool(text) for _, text in strip.time_rows()][-3:] == [True, False, True], "it has no time"
    heights = {area.height() for area, _ in strip.time_rows()}
    assert len(heights) == 1, "the symbol doesn't make the row higher"
    click(rig, 4)
    click(rig, 4, Qt.MouseButton.RightButton)
    assert rig.from_history == [] and rig.panel.input.text() == "", "an error can't be sent"
    assert strip.tip_at(line_center(strip, 4)) == ""


def test_a_repeated_error_is_shown_once_and_a_long_one_wraps(rig: Rig) -> None:
    strip = rig.panel.strip
    rig.panel.resize(700, rig.panel.height())
    for _ in range(3):
        rig.panel.show_error("lost")
    assert strip.shown[-2:] == ["four", "▲ lost"]
    long = "word " * 60 + "end"
    rig.panel.show_error(long)
    rows = strip.shown[strip.shown.index("▲ lost") + 1 :]
    assert len(rows) > 1 and " ".join(" ".join(rows).split()) == f"▲ {long}"
    assert strip.horizontalScrollBar().maximum() == 0, "all of it can be read"
    rig.panel.set_project(lambda: CATALOG, rig.history)
    assert strip.notes == [], "about another project"


def test_an_error_does_not_interrupt_reading_older_commands(rig: Rig) -> None:
    for i in range(20):
        rig.panel.remember(f"command {i}")
    bar = rig.panel.strip.verticalScrollBar()
    bar.setValue(3)
    rig.panel.show_error("lost")
    assert bar.value() == 3


def test_the_column_of_the_times_belongs_to_the_history(rig: Rig) -> None:
    """Scrolling and the menu work there as well (user, 2026-12-12)."""
    for i in range(20):
        rig.panel.remember(f"command {i}")
    strip = rig.panel.strip
    times, bar = strip._times, strip.verticalScrollBar()
    bar_left = bar.mapTo(strip, QPoint(0, 0)).x()
    assert bar.isVisible() and times.geometry().right() < bar_left, "the bar is not covered"
    middle = times.rect().center()
    where = QPointF(times.mapToGlobal(middle))
    none, plain = Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
    phase = Qt.ScrollPhase.NoScrollPhase
    for widget in (strip.viewport(), times):
        bar.setValue(bar.maximum())
        event = QWheelEvent(QPointF(middle), where, QPoint(), QPoint(0, 120), none, plain, phase, False)
        QApplication.sendEvent(widget, event)
        assert bar.value() < bar.maximum()
    reason = QContextMenuEvent.Reason.Mouse
    QApplication.sendEvent(times, QContextMenuEvent(reason, middle, where.toPoint()))
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    menu.close()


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
