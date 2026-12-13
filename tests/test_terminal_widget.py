from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent
from pytestqt.qtbot import QtBot

from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.ui import terminal_widget
from termy.ui.terminal_widget import TerminalWidget

LEFT = Qt.MouseButton.LeftButton


class FakeClipboard:
    """The real one belongs to the user and may be locked by another program."""

    text = ""

    def setText(self, text: str) -> None:
        self.text = text

    def setMimeData(self, data: QMimeData) -> None:
        self.text, self.html = data.text(), data.html()


@pytest.fixture(autouse=True)
def clipboard(monkeypatch: pytest.MonkeyPatch) -> FakeClipboard:
    fake = FakeClipboard()
    monkeypatch.setattr(terminal_widget, "QGuiApplication", SimpleNamespace(clipboard=lambda: fake))
    return fake


class Rig:
    def __init__(self, qtbot: QtBot, cols: int = 20, rows: int = 6, scrollback: int = 50) -> None:
        self.qtbot = qtbot
        self.clipboard: Any = terminal_widget.QGuiApplication.clipboard()
        self.model = Screen(cols, rows, scrollback)
        self.parser = Parser(self.model)
        self.widget = TerminalWidget(self.model)
        qtbot.addWidget(self.widget)
        self.widget.resize(900, 500)
        self.widget.show()
        qtbot.waitExposed(self.widget)
        self.width, self.height = self.widget._cell_width, self.widget._cell_height
        self.left = self.widget._left

    def feed(self, data: bytes) -> None:
        self.parser.feed(data)
        self.widget.schedule_update()
        self.qtbot.waitUntil(lambda: not self.widget._frame.isActive())

    def point(self, row: int, col: int, inside: bool = True) -> QPoint:
        return QPoint(
            self.left + col * self.width + (self.width // 2 if inside else 1),
            row * self.height + self.height // 2,
        )

    def drag(self, a: tuple[int, int], b: tuple[int, int]) -> None:
        view = self.widget.viewport()
        self.qtbot.mousePress(view, LEFT, pos=self.point(*a, inside=False))
        self.qtbot.mouseMove(view, self.point(*b, inside=False))
        self.qtbot.mouseRelease(view, LEFT, pos=self.point(*b, inside=False))

    def click(self, row: int, col: int, times: int) -> None:
        view, point = self.widget.viewport(), self.point(row, col)
        for i in range(times):
            if i % 2:
                self.qtbot.mouseDClick(view, LEFT, pos=point)
            else:
                self.qtbot.mousePress(view, LEFT, pos=point)
            self.qtbot.mouseRelease(view, LEFT, pos=point)

    def copied(self) -> str:
        self.clipboard.setText("")
        self.qtbot.keyClick(self.widget, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        return self.clipboard.text

    def cell_background(self, row: int, col: int) -> QColor:
        image = self.widget.viewport().grab().toImage()
        ratio = image.devicePixelRatio()
        # The upper left corner of a cell is free of glyphs.
        x, y = self.left + col * self.width + 1, row * self.height + 1
        return image.pixelColor(int(x * ratio), int(y * ratio))


@pytest.fixture
def rig(qtbot: QtBot) -> Rig:
    return Rig(qtbot)


def test_drag_selects_and_ctrl_c_copies(rig: Rig) -> None:
    rig.feed(b"\x1b[31mred text\x1b[0m\r\nsecond")
    rig.drag((0, 4), (1, 3))
    assert rig.copied() == "text\nsec"


def test_double_and_triple_click(rig: Rig) -> None:
    rig.feed(b"one two three")
    rig.click(0, 5, times=2)
    assert rig.copied() == "two"
    rig.widget._click_time.stop()
    rig.click(0, 5, times=3)
    assert rig.copied() == "one two three"


def test_shift_click_extends(rig: Rig) -> None:
    rig.feed(b"one two three")
    rig.drag((0, 0), (0, 3))
    rig.qtbot.mouseClick(
        rig.widget.viewport(), LEFT, Qt.KeyboardModifier.ShiftModifier, rig.point(0, 7, inside=False)
    )
    assert rig.copied() == "one two"


def test_ctrl_a_selects_the_screen(rig: Rig) -> None:
    rig.feed(b"a\r\nb")
    rig.qtbot.keyClick(rig.widget, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert rig.copied() == "a\nb\n\n\n\n"


def test_copy_without_selection_keeps_the_clipboard(rig: Rig) -> None:
    rig.clipboard.setText("kept")
    rig.widget.copy()
    assert rig.clipboard.text == "kept"


def test_selection_survives_updates_and_focus_is_not_stolen(rig: Rig) -> None:
    rig.feed(b"speed 100")
    rig.drag((0, 6), (0, 9))
    focus = QGuiApplication.focusObject()
    for i in range(20):
        rig.feed(b"\x1b[1;7H%d\x1b[2;1Hother %d" % (200 + i, i))
    assert rig.copied() == "219"
    assert QGuiApplication.focusObject() is focus


def test_context_menu(rig: Rig) -> None:
    rig.feed(b"text")
    actions = {a.text(): a for a in rig.widget.context_menu().actions() if a.text()}
    assert list(actions) == ["Copy", "Copy as HTML", "Select All", "Clear Selection", "Clear Terminal"]
    assert not actions["Clear Selection"].isEnabled()
    assert not actions["Copy"].isEnabled()
    actions["Select All"].trigger()
    actions = {a.text(): a for a in rig.widget.context_menu().actions()}
    assert actions["Copy"].isEnabled()
    actions["Clear Selection"].trigger()
    assert rig.widget.selection.span is None
    actions["Clear Terminal"].trigger()
    assert rig.model.text[0].strip() == ""
    rig.feed(b"text")
    rig.qtbot.keyClick(rig.widget, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
    assert rig.model.text[0].strip() == "", "as the menu says"


def test_clear_selection_blanks_the_selected_text(rig: Rig) -> None:
    """User, 2026-12-13 (D43): like Clear Terminal, but only there. Nothing moves up."""
    for i in range(8):
        rig.feed(b"line %d\r\n" % i)
    erased: list[list[tuple[int, int, int]]] = []
    rig.widget.erased.connect(erased.append)
    first = rig.model.scrolled - 1  # the last line of the scrollback
    cursor = rig.model.x, rig.model.y
    rig.widget.selection.start((first, 2))
    rig.widget.selection.extend((first + 2, 4))
    rig.widget.erase_selection()
    lines = [rig.model.line_at(first + i).text.rstrip() for i in range(4)]
    assert lines == ["li", "", "     4", "line 5"]
    assert erased == [[(0, 0, 20), (1, 0, 4)]], "what is recorded is about the screen"
    assert rig.widget.selection.span is None and (rig.model.x, rig.model.y) == cursor
    rig.feed(b"\x1b[1;1Hagain")
    assert rig.model.text[0].startswith("again"), "the device can write there"


def test_only_the_live_screen_can_be_erased(rig: Rig) -> None:
    rig.feed(b"text")
    rig.widget.set_model(rig.model.copy())
    rig.widget.select_all()
    action = next(a for a in rig.widget.context_menu().actions() if a.text() == "Clear Selection")
    assert not action.isEnabled()
    rig.widget.erase_selection()
    assert rig.widget.model.text[0].strip() == "text"


def test_colours_cursor_and_selection_are_painted(rig: Rig) -> None:
    rig.feed(b"\x1b[44mA\x1b[7mB\x1b[0m\x1b[48;5;196mC\x1b[48;2;1;2;3mD\x1b[0m E\x1b[3;5H")
    assert rig.cell_background(0, 0) == QColor("#2472c8")
    assert rig.cell_background(0, 1) == terminal_widget._FOREGROUND
    assert rig.cell_background(0, 2) == QColor(255, 0, 0)
    assert rig.cell_background(0, 3) == QColor(1, 2, 3)
    assert rig.cell_background(0, 4) == terminal_widget._BACKGROUND
    assert rig.cell_background(2, 4) == terminal_widget._FOREGROUND, "cursor"
    rig.feed(b"\x1b[?25l")
    assert rig.cell_background(2, 4) == terminal_widget._BACKGROUND
    rig.drag((0, 4), (0, 5))
    assert rig.cell_background(0, 4) == terminal_widget._SELECTION_BG


def test_only_changed_rows_are_repainted(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.feed(b"\x1b[4;1H")
    painted: list[int] = []
    paint = TerminalWidget._paint_line

    def spy(self: TerminalWidget, painter: object, number: int, line: object) -> None:
        painted.append(number)
        paint(self, painter, number, line)  # type: ignore[arg-type]

    monkeypatch.setattr(TerminalWidget, "_paint_line", spy)
    rig.qtbot.wait(50)
    painted.clear()
    rig.feed(b"\x1b7\x1b[2;1Hx\x1b8")
    rig.qtbot.waitUntil(lambda: bool(painted))
    assert set(painted) == {1, 3}, "the changed row and the cursor row"


def test_many_chunks_make_one_frame(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    frames: list[int] = []
    monkeypatch.setattr(rig.widget, "_show_changes", lambda: frames.append(1))
    rig.widget._frame.timeout.disconnect()
    rig.widget._frame.timeout.connect(lambda: frames.append(1))
    for _ in range(100):
        rig.widget.schedule_update()
    rig.qtbot.wait(60)
    assert len(frames) == 1


def test_scrolling_back_stays_there_while_data_arrives(rig: Rig) -> None:
    rig.feed(b"\r\n".join(b"line %d" % i for i in range(20)))
    bar = rig.widget.verticalScrollBar()
    assert bar.maximum() == 14
    assert bar.value() == bar.maximum()
    bar.setValue(3)
    rig.feed(b"\r\nmore\r\nand more")
    assert rig.widget._top == 3
    assert bar.maximum() == 16
    bar.setValue(bar.maximum())
    rig.feed(b"\r\nfollowing")
    assert bar.value() == bar.maximum() == 17


def test_view_moves_on_when_its_lines_are_dropped(qtbot: QtBot) -> None:
    rig = Rig(qtbot, scrollback=5)
    rig.feed(b"x\r\n" * 10)
    rig.widget.verticalScrollBar().setValue(0)
    rig.feed(b"x\r\n" * 10)
    assert rig.widget._top == rig.model.first_line


def test_grid_size_does_not_depend_on_the_window(rig: Rig) -> None:
    rig.widget.setMinimumSize(0, 0)
    for size in ((1200, 800), (100, 60), (900, 500)):
        rig.widget.resize(*size)
        rig.qtbot.wait(20)
        assert (rig.model.cols, rig.model.rows) == (20, 6)
    rig.widget.resize(100, 60)
    rig.qtbot.waitUntil(lambda: rig.widget.horizontalScrollBar().maximum() > 0)
    assert rig.widget.verticalScrollBar().maximum() > 0


def test_resize_screen_keeps_content_and_drops_the_selection(rig: Rig) -> None:
    rig.feed(b"hello")
    rig.widget.select_all()
    rig.widget.resize_screen(40, 10)
    assert rig.model.text[0].rstrip() == "hello"
    assert rig.widget.selection.span is None


def test_escape_goes_to_the_input(rig: Rig) -> None:
    with rig.qtbot.waitSignal(rig.widget.focus_input):
        rig.qtbot.keyClick(rig.widget, Qt.Key.Key_Escape)


def test_the_grid_is_centred_in_a_wide_window_and_never_cut_off_on_the_left(rig: Rig) -> None:
    rig.feed(b"hello")
    for width in (900, 1200):
        rig.widget.resize(width, 500)
        rig.qtbot.wait(20)
        view = rig.widget.viewport().width()
        right = view - rig.widget._x(20)
        assert abs(rig.widget._left - right) <= 1
        rig.left = rig.widget._left
        rig.drag((0, 0), (0, 5))
        assert rig.copied() == "hello"
    rig.widget.setMinimumWidth(0)
    rig.widget.resize(100, 500)
    rig.qtbot.waitUntil(lambda: rig.widget.horizontalScrollBar().maximum() > 0)
    assert rig.widget._left == 0


def test_a_window_can_not_be_too_small_for_the_grid(rig: Rig) -> None:
    for cols in (20, 40):
        rig.widget.resize_screen(cols, 6)
        rig.widget.resize(10, 10)
        rig.qtbot.wait(20)
        assert rig.widget.horizontalScrollBar().maximum() == 0
        assert rig.widget._shown_rows == 6
    rig.widget.resize_screen(1000, 6)
    assert rig.widget.minimumWidth() < rig.widget.screen().availableGeometry().width()


def test_copy_as_html_keeps_colours_and_escapes(rig: Rig) -> None:
    rig.feed(b"a<b \x1b[1;31mred\x1b[0m\r\nnext")
    rig.drag((0, 0), (1, 4))
    rig.widget.copy_html()
    assert rig.clipboard.text == "a<b red\nnext"
    html = rig.clipboard.html
    assert "a&lt;b " in html
    red = rig.widget._colors(rig.model.line_at(0).attrs[4])[0].name()
    assert f"color:{red}" in html
    assert 'font-weight:bold">red</span>' in html
    assert "next</span></pre>" in html
    assert html.count("<br>") == 1


def test_copy_as_html_without_selection_keeps_the_clipboard(rig: Rig) -> None:
    rig.clipboard.setText("kept")
    rig.widget.copy_html()
    assert rig.clipboard.text == "kept"
    actions = {a.text(): a for a in rig.widget.context_menu().actions()}
    assert not actions["Copy as HTML"].isEnabled()


def test_the_grid_stands_out_from_the_room_around_it(rig: Rig) -> None:
    image = rig.widget.viewport().grab().toImage()
    assert rig.left > 4
    margin = image.pixelColor(1, 1)
    assert margin != rig.cell_background(1, 0) == terminal_widget._BACKGROUND
    assert image.pixelColor(image.width() // 2, image.height() - 2) == margin, "below"


def test_the_scroll_bar_appears_only_when_it_is_needed(rig: Rig) -> None:
    """User, 2026-12-12: an empty bar beside the grid looked like a mistake."""
    widget = rig.widget

    def move(x: int) -> None:
        where, none = QPointF(x, 20), Qt.MouseButton.NoButton
        widget.mouseMoveEvent(
            QMouseEvent(QEvent.Type.MouseMove, where, where, none, none, Qt.KeyboardModifier.NoModifier)
        )

    edge = widget.viewport().width() - 2
    widget.model.clear()
    move(edge)
    if widget.verticalScrollBar().maximum() == 0:
        assert not widget.overlay.isVisible(), "there is nothing to scroll"
    Parser(widget.model).feed(b"line\r\n" * 200)
    widget._show_changes()
    move(5)
    assert not widget.overlay.isVisible() and widget.verticalScrollBar().maximum() > 0
    size = widget.viewport().size()
    move(edge)
    assert widget.overlay.isVisible() and widget.viewport().size() == size
    assert widget.overlay.geometry().right() == widget.viewport().geometry().right()
    move(5)
    assert not widget.overlay.isVisible()
    widget.verticalScrollBar().setValue(3)  # as the wheel does
    assert widget.overlay.isVisible() and widget.overlay.value() == 3
    widget.overlay.setValue(7)
    assert widget.verticalScrollBar().value() == 7
    widget.overlay.setValue(widget.overlay.maximum())
    assert not widget.overlay.isVisible(), "the newest lines are shown again"
