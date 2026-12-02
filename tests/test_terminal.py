"""Parser and screen. Expected screens are written without trailing blanks."""

from __future__ import annotations

from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from termy.term.parser import MAX_STRING, Parser
from termy.term.screen import DEFAULT, RGB, Attrs, Screen


def run(data: bytes, cols: int = 10, rows: int = 4, encoding: str = "utf-8", scrollback: int = 100) -> Screen:
    screen = Screen(cols, rows, scrollback)
    Parser(screen, encoding).feed(data)
    return screen


def rows(screen: Screen) -> list[str]:
    return [t.rstrip() for t in screen.text]


def state(s: Screen) -> tuple[object, ...]:
    """Everything visible or able to influence later output."""
    return (
        s.text,
        [line.attrs for line in s.lines],
        [line.text for line in s.scrollback],
        (s.x, s.y, s.wrap_pending, s.attrs, s.top, s.bottom, s.origin, s.insert, s.newline, s.autowrap),
        (s.cursor_visible, s.reverse_screen, s.charsets, s.shift, s.tabs, s.title, s.unsupported),
        (s._saved.x, s._saved.y, s._saved.attrs),
    )


FOUR = b"1\r\n2\r\n3\r\n4"

SCREENS = [
    # control characters
    ("CR LF", b"a\r\nb", ["a", "b", "", ""]),
    ("LF keeps the column", b"a\nb", ["a", " b", "", ""]),
    ("BS", b"abc\b\bX", ["aXc", "", "", ""]),
    ("BS stops at column 1", b"\b\bX", ["X", "", "", ""]),
    ("TAB", b"a\tb", ["a       b", "", "", ""]),
    ("TAB stops in the last column", b"a\t\t\tb", ["a        b", "", "", ""]),
    ("NUL and DEL are ignored", b"a\x00b\x7fc", ["abc", "", "", ""]),
    ("VT and FF are line feeds", b"a\x0bb\x0cc", ["a", " b", "  c", ""]),
    ("LF scrolls", FOUR + b"\r\n5", ["2", "3", "4", "5"]),
    # wrapping
    ("wrap", b"0123456789X", ["0123456789", "X", "", ""]),
    ("no wrap before the next character", b"0123456789\rX", ["X123456789", "", "", ""]),
    ("no autowrap", b"\x1b[?7l0123456789XYZ", ["012345678Z", "", "", ""]),
    ("BS at a pending wrap", b"0123456789\b\bX", ["0123456X89", "", "", ""]),
    ("wrap scrolls", b"\x1b[4;1H0123456789X", ["", "", "0123456789", "X"]),
    # cursor
    ("CUP", b"\x1b[2;3HX", ["", "  X", "", ""]),
    ("CUP defaults", b"\x1b[2;3H\x1b[HX", ["X", "", "", ""]),
    ("CUP zero means one", b"\x1b[0;0HX", ["X", "", "", ""]),
    ("CUP is clamped", b"\x1b[99999;99999HX", ["", "", "", "         X"]),
    ("HVP", b"\x1b[2;3fX", ["", "  X", "", ""]),
    ("CUU CUD CUF CUB", b"\x1b[3;3H\x1b[2A\x1b[B\x1b[3C\x1b[DX", ["", "    X", "", ""]),
    ("CNL CPL", b"ab\x1b[2EX\x1b[FY", ["ab", "Y", "X", ""]),
    ("CHA VPA", b"\x1b[5GX\x1b[3dY", ["    X", "", "     Y", ""]),
    ("save and restore, ESC", b"\x1b[2;2H\x1b7\x1b[4;4H\x1b8X", ["", " X", "", ""]),
    ("save and restore, CSI", b"\x1b[2;2H\x1b[s\x1b[4;4H\x1b[uX", ["", " X", "", ""]),
    ("only the last save counts", b"\x1b[1;2H\x1b7\x1b[2;5H\x1b7\x1b8\x1b8X", ["", "    X", "", ""]),
    ("restore without save goes home", b"\x1b[3;3H\x1b8X", ["X", "", "", ""]),
    # erasing
    ("ED 0", FOUR + b"\x1b[2;1H\x1b[J", ["1", "", "", ""]),
    ("ED 1", FOUR + b"\x1b[3;1H\x1b[1J", ["", "", "", "4"]),
    ("ED 2 keeps the cursor", FOUR + b"\x1b[2JX", ["", "", "", " X"]),
    ("EL 0", b"abcdef\x1b[3G\x1b[K", ["ab", "", "", ""]),
    ("EL 1", b"abcdef\x1b[3G\x1b[1K", ["   def", "", "", ""]),
    ("EL 2", b"abcdef\x1b[3G\x1b[2K", ["", "", "", ""]),
    ("EL at a pending wrap", b"0123456789\x1b[K", ["012345678", "", "", ""]),
    ("ECH", b"abcdef\x1b[2G\x1b[2X", ["a  def", "", "", ""]),
    # inserting and deleting
    ("ICH", b"abcdef\x1b[2G\x1b[2@", ["a  bcdef", "", "", ""]),
    ("ICH at the edge", b"0123456789\x1b[G\x1b[@", [" 012345678", "", "", ""]),
    ("DCH", b"abcdef\x1b[2G\x1b[2P", ["adef", "", "", ""]),
    ("DCH more than there is", b"abcdef\x1b[2G\x1b[99P", ["a", "", "", ""]),
    ("IL", FOUR + b"\x1b[2;1H\x1b[L", ["1", "", "2", "3"]),
    ("DL", FOUR + b"\x1b[2;1H\x1b[M", ["1", "3", "4", ""]),
    ("DL with a blank row below", b"a\x1b[3;1Hc\x1b[1;1H\x1b[M", ["", "c", "", ""]),
    ("DL more than there is", FOUR + b"\x1b[2;1H\x1b[99M", ["1", "", "", ""]),
    ("IRM", b"abc\x1b[4h\x1b[1GXY", ["XYabc", "", "", ""]),
    # scrolling
    ("SU", FOUR + b"\x1b[2S", ["3", "4", "", ""]),
    ("SD", FOUR + b"\x1b[T", ["", "1", "2", "3"]),
    ("IND and RI", b"a\x1bDb\x1bMc", ["a c", " b", "", ""]),
    ("RI scrolls", FOUR + b"\x1b[H\x1bM", ["", "1", "2", "3"]),
    ("NEL", b"a\x1bEb", ["a", "b", "", ""]),
    ("region", FOUR + b"\x1b[2;3r\x1b[3;1H\nX", ["1", "3", "X", "4"]),
    ("region homes the cursor", b"\x1b[3;3H\x1b[2;3rX", ["X", "", "", ""]),
    ("invalid region is ignored", FOUR + b"\x1b[3;2r\nX", ["2", "3", "4", " X"]),
    ("LF below the region stays there", b"\x1b[1;2r\x1b[4;1H\n\nX", ["", "", "", "X"]),
    ("CUU above the region", b"\x1b[3;4r\x1b[2;1H\x1b[AX", ["X", "", "", ""]),
    ("CUU stops at the region", b"\x1b[2;3r\x1b[4;1H\x1b[9AX", ["", "X", "", ""]),
    ("CUD below the region", b"\x1b[1;2r\x1b[3;1H\x1b[BX", ["", "", "", "X"]),
    ("CUD stops at the region", b"\x1b[2;3r\x1b[1;1H\x1b[9BX", ["", "", "X", ""]),
    ("IL outside the region", FOUR + b"\x1b[1;2r\x1b[4;1H\x1b[L", ["1", "2", "3", "4"]),
    ("origin mode", FOUR + b"\x1b[2;3r\x1b[?6h\x1b[HX\x1b[9;1HY", ["1", "X", "Y", "4"]),
    # character sets, resets
    ("line drawing", b"\x1b(0lqk\x1b(Bq", ["┌─┐q", "", "", ""]),
    ("SO and SI", b"\x1b)0\x0eq\x0fq", ["─q", "", "", ""]),
    ("RIS", FOUR + b"\x1b[2;3r\x1bcX", ["X", "", "", ""]),
    ("DECSTR", b"\x1b[?6h\x1b[2;3r\x1b[!p\x1b[4;1HX", ["", "", "", "X"]),
    ("DECSTR forgets the saved cursor", b"\x1b[3;3H\x1b7\x1b[!p\x1b8X", ["X", "", "", ""]),
    ("DECALN", b"\x1b#8", ["EEEEEEEEEE"] * 4),
    ("tab stops", b"\x1b[3g\x1b[4G\x1bH\r\tX", ["   X", "", "", ""]),
    ("132 columns are refused", b"\x1b[?3hX", ["X", "", "", ""]),
    # sequences that pyte printed, dropped or choked on (ADR-001)
    ("surplus parameters", b"\x1b[;;;;HX\x1b[1;2PY\x1b[1;2;3rZ", ["ZY", "", "", ""]),
    ("private DSR", b"a\x1b[?3;4nb", ["ab", "", "", ""]),
    ("ESC inside CSI", b"\x1b[2\x1b[3;3HX", ["", "", "  X", ""]),
    ("DCS and APC", b"a\x1bPabc\x1b\\b\x1b_xyz\x1b\\c", ["abc", "", "", ""]),
    ("BEL does not end DCS", b"a\x1bPx\x07y\x1b\\b", ["ab", "", "", ""]),
    ("unknown CSI", b"a\x1b[!qb\x1b[=cb\x1b[>4;1mc\x1b[2 qd", ["abbcd", "", "", ""]),
    ("alternate screen is ignored", b"a\x1b[?1049hb", ["ab", "", "", ""]),
    ("CAN aborts", b"a\x1b[2\x18X", ["aX", "", "", ""]),
    ("control character inside CSI", b"ab\x1b[\r2CX", ["abX", "", "", ""]),
    ("OSC with BEL and ST", b"\x1b]0;one\x07a\x1b]2;two\x1b\\b", ["ab", "", "", ""]),
    ("endless CSI", b"a\x1b[" + b"1;" * 500 + b"Hb", ["ab", "", "", ""]),
    # encodings
    ("UTF-8", "aä€".encode(), ["aä€", "", "", ""]),
    ("invalid UTF-8", b"a\xff\xfeb", ["a��b", "", "", ""]),
    ("UTF-8 cut off by a control character", b"a\xc3\r\nb", ["a�", "b", "", ""]),
    ("C1 characters take no cell", "a\x85\x9bb".encode(), ["ab", "", "", ""]),
]


@pytest.mark.parametrize(("data", "want"), [c[1:] for c in SCREENS], ids=[c[0] for c in SCREENS])
def test_screen(data: bytes, want: list[str]) -> None:
    assert rows(run(data)) == want


@pytest.mark.parametrize("data", [c[1] for c in SCREENS], ids=[c[0] for c in SCREENS])
def test_byte_by_byte_gives_the_same(data: bytes) -> None:
    screen = Screen(10, 4, 100)
    parser = Parser(screen)
    for i in range(len(data)):
        parser.feed(data[i : i + 1])
    assert state(screen) == state(run(data))


# Random input rarely hits a sequence, so sequences are offered as building blocks.
_FRAGMENT = st.one_of(
    st.sampled_from([c[1] for c in SCREENS]),
    st.binary(max_size=12),
    st.builds(
        lambda p, n, i, f: b"\x1b[" + p + n + i + f,
        st.sampled_from([b"", b"?", b">", b"="]),
        st.from_regex(rb"\A[0-9;:]{0,12}\Z"),
        st.sampled_from([b"", b" ", b"!"]),
        st.integers(0x40, 0x7E).map(lambda b: bytes([b])),
    ),
    st.builds(lambda b: b"\x1b" + b, st.binary(min_size=1, max_size=3)),
    st.sampled_from(["ä€😀".encode(), b"\x1b[38;2;1;2;3m", b"\x1b]0;t", b"0123456789" * 3]),
)


@given(st.lists(_FRAGMENT, max_size=12).map(b"".join), st.lists(st.integers(0, 200), max_size=8))
def test_chunking_never_matters_and_nothing_raises(data: bytes, cuts: list[int]) -> None:
    whole = run(data)
    screen = Screen(10, 4, 100)
    parser = Parser(screen)
    edges = [0, *sorted(min(c, len(data)) for c in cuts), len(data)]
    for a, b in pairwise(edges):
        parser.feed(data[a:b])
    assert state(screen) == state(whole)
    check_invariants(screen)


@given(
    st.lists(_FRAGMENT, max_size=6).map(b"".join),
    st.integers(1, 30),
    st.integers(1, 12),
    st.lists(_FRAGMENT, max_size=6).map(b"".join),
)
def test_resize_at_any_time(before: bytes, cols: int, n_rows: int, after: bytes) -> None:
    screen = Screen(10, 4, 100)
    parser = Parser(screen)
    parser.feed(before)
    screen.resize(cols, n_rows)
    check_invariants(screen)
    parser.feed(after)
    check_invariants(screen)


def check_invariants(s: Screen) -> None:
    assert len(s.lines) == s.rows
    assert all(len(line.chars) == len(line.attrs) == s.cols for line in s.lines)
    assert 0 <= s.x < s.cols
    assert 0 <= s.y < s.rows
    assert 0 <= s.top <= s.bottom < s.rows
    assert s.dirty <= set(range(s.rows))
    assert len({id(line) for line in s.lines}) == s.rows


# ---------------------------------------------------------------------- attributes


@pytest.mark.parametrize(
    ("sgr", "want"),
    [
        (b"1;4;7;31;42", Attrs(fg=1, bg=2, bold=True, underline=True, reverse=True)),
        (b"93;104", Attrs(fg=11, bg=12)),
        (b"1;31;0", DEFAULT),
        (b"1;31;", DEFAULT),
        (b"", DEFAULT),
        (b"1;3;4;7;22;23;24;27", DEFAULT),
        (b"31;42;39;49", DEFAULT),
        (b"38;5;208", Attrs(fg=208)),
        (b"48;5;208;1", Attrs(bg=208, bold=True)),
        (b"38;2;1;2;3;4", Attrs(fg=RGB | 0x010203, underline=True)),
        (b"38:5:1", Attrs(fg=1)),
        (b"38:2:1:2:3", Attrs(fg=RGB | 0x010203)),
        (b"38:2::1:2:3", Attrs(fg=RGB | 0x010203)),
        (b"4:3", Attrs(underline=True)),
        (b"38", DEFAULT),
        (b"38;5", DEFAULT),
        (b"38;5;999", DEFAULT),
        (b"38;2;300;1;1", DEFAULT),
        (b"31;99999999999", Attrs(fg=1)),
    ],
)
def test_sgr(sgr: bytes, want: Attrs) -> None:
    screen = run(b"\x1b[" + sgr + b"mX")
    assert screen.lines[0].attrs[0] == want
    assert screen.lines[0].attrs[1] == DEFAULT


def test_erased_cells_take_the_background_only() -> None:
    screen = run(b"\x1b[1;31;44m\x1b[2J")
    assert screen.lines[3].attrs == [Attrs(bg=4)] * 10


# ---------------------------------------------------------------------- modes, replies, limits


def test_cursor_visibility_title_and_reverse_screen() -> None:
    screen = run(b"\x1b[?25l\x1b]0;Motor \xc3\xa4\x07\x1b[?5h")
    assert not screen.cursor_visible
    assert screen.title == "Motor ä"
    assert screen.reverse_screen


def test_bell_is_reported() -> None:
    rings: list[int] = []
    screen = Screen(10, 4)
    screen.bell = lambda: rings.append(1)
    Parser(screen).feed(b"\x07a\x07")
    assert len(rings) == 2


def test_device_queries_are_answered_only_on_request() -> None:
    screen = Screen(10, 4)
    parser = Parser(screen)
    parser.feed(b"\x1b[6n")
    sent: list[bytes] = []
    screen.reply = sent.append
    parser.feed(b"\x1b[2;3H\x1b[6n\x1b[5n\x1b[c\x1b[?6h\x1b[6n")
    assert sent == [b"\x1b[2;3R", b"\x1b[0n", b"\x1b[?6c", b"\x1b[1;1R"]


def test_unsupported_sequences_are_counted_up_to_a_limit() -> None:
    screen = run(b"\x1b[?1049h\x1b[?1049h\x1b[5q")
    assert screen.unsupported == {"CSI ?1049h": 2, "CSI 5q": 1}
    many = run(b"".join(b"\x1b[%dq" % i for i in range(1000)))
    assert len(many.unsupported) == 256


def test_unterminated_string_ends_after_a_limit() -> None:
    assert rows(run(b"\x1bP" + b"x" * (MAX_STRING + 1) + b"ok"))[0] == "ok"


@pytest.mark.parametrize(("encoding", "byte"), [("latin-1", b"\xb5"), ("cp437", b"\xe6")])
def test_single_byte_encodings(encoding: str, byte: bytes) -> None:
    assert rows(run(byte, encoding=encoding))[0] == "µ"


# ---------------------------------------------------------------------- scrollback, resize, dirty rows


def test_scrollback() -> None:
    screen = run(b"1\r\n2\r\n3\r\n4\r\n5\r\n6")
    assert [line.text.rstrip() for line in screen.scrollback] == ["1", "2"]
    assert len(run(b"x\r\n" * 50, scrollback=7).scrollback) == 7
    assert not run(b"\x1b[2;4r" + b"x\r\n" * 50).scrollback, "a region below row 1 must not scroll into it"
    assert not run(b"x\r\n" * 50 + b"\x1b[3J").scrollback


def test_default_size() -> None:
    screen = Screen()
    assert (screen.cols, screen.rows) == (80, 23)


def test_shrinking_drops_blank_rows_below_the_cursor_first() -> None:
    screen = run(b"1\r\n2")
    screen.resize(10, 2)
    assert rows(screen) == ["1", "2"]
    assert not screen.scrollback


def test_shrinking_keeps_the_cursor_row() -> None:
    screen = run(FOUR)
    screen.resize(10, 2)
    assert rows(screen) == ["3", "4"]
    assert screen.y == 1
    assert [line.text.rstrip() for line in screen.scrollback] == ["1", "2"]


def test_growing_keeps_the_content_and_adds_tab_stops() -> None:
    screen = run(FOUR)
    screen.resize(20, 6)
    assert rows(screen) == ["1", "2", "3", "4", "", ""]
    Parser(screen).feed(b"\r\t\tX")
    assert rows(screen)[3] == "4" + " " * 15 + "X"


def test_dirty_rows_are_exact() -> None:
    screen = run(FOUR)
    for data, want in [
        (b"\x1b[2;2HZ", {1}),
        (b"\x1b[3;1H", set()),
        (b"\x1b[K", {2}),
        (b"\x1b[2;3r\x1b[3;1H\n", {1, 2}),
        (b"\x1b[r\x1b[2J", {0, 1, 2, 3}),
    ]:
        screen.dirty.clear()
        Parser(screen).feed(data)
        assert screen.dirty == want, data


# ---------------------------------------------------------------------- origin mode


def test_a_device_that_sets_origin_mode_but_addresses_the_whole_screen() -> None:
    """As seen on a real device: the first row appeared in the first row of the scroll region."""
    init = b"\x1b[5;6r\x1b[?6h\x1b7"
    update = b"\x1b8\x1b7\x1b[1;3Htime\x1b[3;1Hvalue"
    followed, ignored = Screen(10, 6), Screen(10, 6)
    ignored.set_ignore_origin(True)
    for screen in (followed, ignored):
        Parser(screen).feed(init + update + update)
    assert [row.rstrip() for row in followed.text] == ["", "", "", "", "  time", "value"]
    assert [row.rstrip() for row in ignored.text] == ["  time", "", "value", "", "", ""]


def test_ignoring_origin_mode_takes_effect_at_once_and_also_after_restoring_the_cursor() -> None:
    screen = Screen(10, 6)
    parser = Parser(screen)
    parser.feed(b"\x1b[5;6r\x1b[?6h\x1b7")
    screen.set_ignore_origin(True)
    parser.feed(b"\x1b[1;1Ha\x1b8\x1b[2;1Hb")
    assert [row.rstrip() for row in screen.text[:2]] == ["a", "b"]
    screen.set_ignore_origin(False)
    parser.feed(b"\x1b[?6h\x1b[1;1Hc")
    assert screen.text[4].rstrip() == "c"
