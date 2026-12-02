from __future__ import annotations

import pytest

from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.term.selection import Selection, Unit


class Rig:
    def __init__(self, data: bytes = b"", cols: int = 10, rows: int = 4, scrollback: int = 5) -> None:
        self.screen = Screen(cols, rows, scrollback)
        self.parser = Parser(self.screen)
        self.selection = Selection(self.screen)
        self.feed(data)

    def feed(self, data: bytes) -> None:
        self.parser.feed(data)

    def select(self, a: tuple[int, int], b: tuple[int, int], unit: Unit = Unit.CHARACTER) -> str:
        self.selection.start(a, unit)
        self.selection.extend(b)
        return self.selection.text


TEXT = b"one two\r\n  three\r\n\r\nfour"


@pytest.mark.parametrize(
    ("a", "b", "want"),
    [
        ((0, 0), (0, 3), "one"),
        ((0, 3), (0, 0), "one"),
        ((0, 4), (1, 4), "two\n  th"),
        ((0, 0), (3, 10), "one two\n  three\n\nfour"),
        ((0, 2), (0, 5), "e t"),
        ((1, 0), (1, 2), "  "),
        ((0, 0), (0, 9), "one two  "),
        ((0, 1), (0, 1), ""),
    ],
)
def test_characters(a: tuple[int, int], b: tuple[int, int], want: str) -> None:
    assert Rig(TEXT).select(a, b) == want


def test_nothing_selected() -> None:
    rig = Rig(TEXT)
    assert rig.selection.text == ""
    assert rig.selection.span is None
    assert rig.selection.columns(0) is None


def test_words() -> None:
    rig = Rig(TEXT)
    assert rig.select((0, 5), (0, 5), Unit.WORD) == "two"
    assert rig.select((1, 4), (0, 1), Unit.WORD) == "one two\n  three"
    assert rig.select((0, 3), (0, 3), Unit.WORD) == " "


def test_lines_and_screen() -> None:
    rig = Rig(TEXT)
    assert rig.select((1, 4), (1, 4), Unit.LINE) == "  three"
    rig.selection.select_screen()
    assert rig.selection.text == "one two\n  three\n\nfour"


def test_colours_and_cursor_positioning_leave_no_trace() -> None:
    rig = Rig(b"\x1b[31mred\x1b[0m\x1b[2;3H\x1b[1;7mX\x1b[1;5Hend")
    rig.selection.select_screen()
    assert rig.selection.text == "red end\n  X\n\n"


def test_survives_updates_and_copies_what_is_there_now() -> None:
    rig = Rig(b"speed 100")
    rig.select((0, 6), (0, 9))
    rig.feed(b"\x1b[1;7H250")
    assert rig.selection.text == "250"
    rig.feed(b"\x1b[2J\x1b[1;7H300")
    assert rig.selection.text == "300"


def test_follows_lines_into_the_scrollback_and_ends_when_they_are_gone() -> None:
    rig = Rig(b"first\r\n2\r\n3\r\n4")
    assert rig.select((0, 0), (0, 5)) == "first"
    rig.feed(b"\r\n5\r\n6\r\n7\r\n8\r\n9")
    assert rig.selection.text == "first"
    rig.feed(b"\r\n10")
    assert rig.selection.text == ""


def test_columns_for_painting() -> None:
    rig = Rig(TEXT)
    rig.select((0, 4), (2, 3))
    assert [rig.selection.columns(n) for n in range(4)] == [(4, 10), (0, 10), (0, 3), None]


def test_clear_empties_everything_but_keeps_line_numbers() -> None:
    rig = Rig(b"1\r\n2\r\n3\r\n4\r\n5\r\n6")
    rig.screen.clear()
    assert rig.screen.text == [" " * 10] * 4
    assert (rig.screen.first_line, rig.screen.scrolled) == (2, 2)
    rig.select((0, 0), (0, 1))
    assert rig.selection.text == ""


def test_line_numbers() -> None:
    rig = Rig(b"\r\n".join(b"%d" % i for i in range(20)))
    s = rig.screen
    assert (s.first_line, s.scrolled, s.end_line) == (11, 16, 20)
    assert [s.line_at(n).text.strip() for n in range(11, 20)] == [str(n) for n in range(11, 20)]
