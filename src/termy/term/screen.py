"""Terminal screen: character grid, cursor, attributes, modes and scrollback.

`Screen` is the handler of `Parser`. Every character occupies exactly one cell; wide and combining characters
get no special treatment. Rows and columns are 0-based here and 1-based in escape sequences.
"""

from __future__ import annotations

import re
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

MAX_PARAMS = 32
MAX_PARAM = 9999
MAX_UNSUPPORTED = 256  # different unsupported sequences that are counted
RGB = 0x1000000  # flag: the colour is 0xRRGGBB, otherwise a palette index 0-255

_C1 = re.compile("[\x80-\x9f]")
_LINE_DRAWING = str.maketrans("`abcdefghijklmnopqrstuvwxyz{|}~", "◆▒␉␌␍␊°±␤␋┘┐┌└┼⎺⎻─⎼⎽├┤┴┬│≤≥π≠£·")


class Attrs(NamedTuple):
    fg: int | None = None  # None: default colour
    bg: int | None = None
    bold: bool = False
    italic: bool = False
    underline: bool = False
    reverse: bool = False


DEFAULT = Attrs()


class Line:
    """One row; `chars` and `attrs` always have as many entries as the screen has columns."""

    __slots__ = ("attrs", "chars")

    def __init__(self, cols: int, attrs: Attrs = DEFAULT) -> None:
        self.chars = [" "] * cols
        self.attrs = [attrs] * cols

    def fill(self, start: int, end: int, attrs: Attrs) -> None:
        count = end - start
        self.chars[start:end] = [" "] * count
        self.attrs[start:end] = [attrs] * count

    def resize(self, cols: int) -> None:
        missing = cols - len(self.chars)
        if missing > 0:
            self.chars += [" "] * missing
            self.attrs += [DEFAULT] * missing
        else:
            del self.chars[cols:]
            del self.attrs[cols:]

    @property
    def text(self) -> str:
        return "".join(self.chars)

    def copy(self) -> Line:
        line = Line(0)
        line.chars, line.attrs = list(self.chars), list(self.attrs)
        return line


@dataclass
class _Saved:
    x: int = 0
    y: int = 0
    attrs: Attrs = DEFAULT
    origin: bool = False
    charsets: tuple[str, str] = ("B", "B")
    shift: int = 0


class Screen:
    def __init__(self, cols: int = 80, rows: int = 23, scrollback: int = 2000) -> None:
        if cols < 1 or rows < 1:
            raise ValueError("a screen needs at least one column and one row")
        self.cols, self.rows = cols, rows
        self.scrollback: deque[Line] = deque(maxlen=scrollback)
        self.scrolled = 0  # lines ever moved to the scrollback: the absolute number of the first screen row
        self.dirty: set[int] = set()  # rows changed since the widget last cleared it
        self.unsupported: Counter[str] = Counter()
        self.reply: Callable[[bytes], None] | None = None  # answers to device queries; None: not answered
        self.bell: Callable[[], None] | None = None
        self.before_clear: Callable[[], None] | None = None  # the device is about to empty the screen
        self.ignore_origin = False  # change it with `set_ignore_origin`
        self.reset()

    def reset(self) -> None:
        """Back to the power-on state. The scrollback is kept."""
        self.lines = [Line(self.cols) for _ in range(self.rows)]
        self.title = ""
        self.tabs = set(range(8, self.cols, 8))
        self.insert = self.newline = self.reverse_screen = False
        self.x = self.y = 0
        self._soft_reset()
        self._touch(0, self.rows)

    def copy(self) -> Screen:
        """What is shown, for a display that must stay as it is: grid, cursor and scrollback.

        Modes the device set are not part of it, nor the callbacks: nothing is ever fed into the copy.
        """
        other = Screen(self.cols, self.rows, self.scrollback.maxlen or 0)
        other.lines = [line.copy() for line in self.lines]
        other.scrollback.extend(line.copy() for line in self.scrollback)
        other.scrolled = self.scrolled
        other.x, other.y = self.x, self.y
        other.cursor_visible, other.reverse_screen, other.title = (
            self.cursor_visible,
            self.reverse_screen,
            self.title,
        )
        return other

    def set_ignore_origin(self, on: bool) -> None:
        """Positions always count from the first row, whatever the device says about origin mode."""
        self.ignore_origin = on
        if on:
            self.origin = self._saved.origin = False

    def _hard_reset(self) -> None:
        """RIS, sent by the device."""
        if self.before_clear:
            self.before_clear()
        self.reset()

    def _soft_reset(self) -> None:
        self.attrs = DEFAULT
        self._saved = _Saved()
        self.top, self.bottom = 0, self.rows - 1  # scroll region, inclusive
        self.origin = self.insert = False
        self.autowrap = self.cursor_visible = True
        self.charsets, self.shift = ("B", "B"), 0
        self.wrap_pending = False  # the last column was just written; the next character wraps

    # ------------------------------------------------------------------ queries

    @property
    def text(self) -> list[str]:
        return [line.text for line in self.lines]

    @property
    def first_line(self) -> int:
        """Absolute number of the oldest line that still exists."""
        return self.scrolled - len(self.scrollback)

    @property
    def end_line(self) -> int:
        """Absolute number after the last screen row."""
        return self.scrolled + self.rows

    def line_at(self, number: int) -> Line:
        """Line by absolute number, which stays the same when the line scrolls into the scrollback."""
        if number >= self.scrolled:
            return self.lines[number - self.scrolled]
        return self.scrollback[number - self.first_line]

    # ------------------------------------------------------------------ commands of the user

    def clear(self) -> None:
        """Empty the screen and the scrollback. Modes and attributes of the device stay."""
        self.lines = [Line(self.cols) for _ in range(self.rows)]
        self.scrollback.clear()
        self.x = self.y = 0
        self.wrap_pending = False
        self._touch(0, self.rows)

    def set_scrollback(self, size: int) -> None:
        """Keeps the newest lines."""
        if size != self.scrollback.maxlen:
            self.scrollback = deque(self.scrollback, maxlen=size)

    def _to_scrollback(self, lines: list[Line]) -> None:
        self.scrollback.extend(lines)
        self.scrolled += len(lines)

    # ------------------------------------------------------------------ resize

    def resize(self, cols: int, rows: int) -> None:
        """Keep the content. Rows are dropped below the cursor first, then at the top."""
        if cols < 1 or rows < 1:
            raise ValueError("a screen needs at least one column and one row")
        overflow = max(0, self.y - (rows - 1))
        self._to_scrollback(self.lines[:overflow])
        self.lines = self.lines[overflow : overflow + rows]
        for line in self.lines:
            line.resize(cols)
        self.lines += [Line(cols) for _ in range(rows - len(self.lines))]
        self.tabs = {t for t in self.tabs if t < cols} | set(range((self.cols + 7) // 8 * 8, cols, 8)) - {0}
        self.cols, self.rows = cols, rows
        self.top, self.bottom = 0, rows - 1
        self.x, self.y = min(self.x, cols - 1), self.y - overflow
        self.wrap_pending = False
        self.dirty = set(range(rows))

    # ------------------------------------------------------------------ parser events

    def put(self, text: str) -> None:
        if not text.isascii():
            text = _C1.sub("", text)
        if self.charsets[self.shift] == "0":
            text = text.translate(_LINE_DRAWING)
        while text:
            if self.wrap_pending:
                self.wrap_pending = False
                self.x = 0
                self.index()
            space = self.cols - self.x
            run, text = text[:space], text[space:]
            if text and not self.autowrap:
                run, text = run[:-1] + text[-1], ""  # everything else is overwritten in the last column
            count = len(run)
            if self.insert:
                self._insert_chars(count)
            line = self.lines[self.y]
            line.chars[self.x : self.x + count] = run
            line.attrs[self.x : self.x + count] = [self.attrs] * count
            self.dirty.add(self.y)
            self.x += count
            if self.x >= self.cols:
                self.x = self.cols - 1
                self.wrap_pending = self.autowrap

    def control(self, code: int) -> None:
        if code == 0x08:
            self._move_x(self.x - 1)
        elif code == 0x09:
            self._move_x(min((t for t in self.tabs if t > self.x), default=self.cols - 1))
        elif code in (0x0A, 0x0B, 0x0C):
            self.index()
            if self.newline:
                self._move_x(0)
        elif code == 0x0D:
            self._move_x(0)
        elif code == 0x0E:
            self.shift = 1
        elif code == 0x0F:
            self.shift = 0
        elif code == 0x07 and self.bell:
            self.bell()

    def esc(self, intermediates: str, final: str) -> None:
        if intermediates in ("(", ")"):
            first, second = self.charsets
            self.charsets = (final, second) if intermediates == "(" else (first, final)
            return
        action = _ESC.get(intermediates + final)
        if action:
            action(self)
        else:
            self._count_unsupported("ESC " + intermediates + final)

    def csi(self, prefix: str, params: str, intermediates: str, final: str) -> None:
        if prefix == "" and intermediates == "" and final == "m":
            self._sgr(params)
        elif prefix == "?" and intermediates == "" and final in "hl":
            for mode in _numbers(params):
                self._private_mode(mode, final == "h")
        elif prefix == "" and (action := _CSI.get(intermediates + final)):
            action(self, _numbers(params))
        else:
            self._count_unsupported(f"CSI {prefix}{params}{intermediates}{final}")

    def osc(self, text: str) -> None:
        number, _, value = text.partition(";")
        if number in ("0", "2"):
            self.title = value
        else:
            self._count_unsupported("OSC " + number)

    def _count_unsupported(self, sequence: str) -> None:
        if sequence in self.unsupported or len(self.unsupported) < MAX_UNSUPPORTED:
            self.unsupported[sequence] += 1

    # ------------------------------------------------------------------ cursor

    def _move_x(self, x: int) -> None:
        self.x = max(0, min(x, self.cols - 1))
        self.wrap_pending = False

    def _move_to(self, y: int, x: int) -> None:
        """Absolute position; relative to the scroll region in origin mode."""
        if self.origin:
            self.y = max(self.top, min(self.top + y, self.bottom))
        else:
            self.y = max(0, min(y, self.rows - 1))
        self._move_x(x)

    def _up(self, count: int) -> None:
        limit = self.top if self.y >= self.top else 0
        self.y = max(limit, self.y - count)
        self.wrap_pending = False

    def _down(self, count: int) -> None:
        limit = self.bottom if self.y <= self.bottom else self.rows - 1
        self.y = min(limit, self.y + count)
        self.wrap_pending = False

    def index(self) -> None:
        self.wrap_pending = False
        if self.y == self.bottom:
            self._scroll_up(1)
        elif self.y < self.rows - 1:
            self.y += 1

    def _reverse_index(self) -> None:
        self.wrap_pending = False
        if self.y == self.top:
            self._shift_lines(self.top, -1)
        elif self.y > 0:
            self.y -= 1

    def _next_line(self) -> None:
        self.index()
        self._move_x(0)

    def _save(self) -> None:
        self._saved = _Saved(self.x, self.y, self.attrs, self.origin, self.charsets, self.shift)

    def _restore(self) -> None:
        s = self._saved
        self.attrs, self.origin, self.charsets, self.shift = s.attrs, s.origin, s.charsets, s.shift
        self.y = min(s.y, self.rows - 1)
        if self.origin:
            self.y = max(self.top, min(self.y, self.bottom))
        self._move_x(s.x)

    # ------------------------------------------------------------------ editing

    def _touch(self, start: int, end: int) -> None:
        self.dirty.update(range(start, end))

    @property
    def _blank(self) -> Attrs:
        return Attrs(bg=self.attrs.bg)

    def _shift_lines(self, top: int, count: int) -> None:
        """Move the lines from `top` to the end of the region up (count > 0) or down (count < 0)."""
        size = self.bottom + 1 - top
        n = min(abs(count), size)
        blanks = [Line(self.cols, self._blank) for _ in range(n)]
        region = self.lines[top : self.bottom + 1]
        self.lines[top : self.bottom + 1] = region[n:] + blanks if count > 0 else blanks + region[: size - n]
        self._touch(top, self.bottom + 1)

    def _scroll_up(self, count: int) -> None:
        if self.top == 0:
            self._to_scrollback(self.lines[: min(count, self.bottom + 1)])
        self._shift_lines(self.top, count)

    def _edit_lines(self, count: int) -> None:
        """IL (count < 0) and DL (count > 0): only inside the scroll region."""
        if self.top <= self.y <= self.bottom:
            self._shift_lines(self.y, count)
            self._move_x(0)

    def _insert_chars(self, count: int) -> None:
        line, n = self.lines[self.y], min(count, self.cols - self.x)
        line.chars[self.x :] = [" "] * n + line.chars[self.x : self.cols - n]
        line.attrs[self.x :] = [self._blank] * n + line.attrs[self.x : self.cols - n]
        self.wrap_pending = False
        self.dirty.add(self.y)

    def _delete_chars(self, count: int) -> None:
        line, n = self.lines[self.y], min(count, self.cols - self.x)
        line.chars[self.x :] = line.chars[self.x + n :] + [" "] * n
        line.attrs[self.x :] = line.attrs[self.x + n :] + [self._blank] * n
        self.wrap_pending = False
        self.dirty.add(self.y)

    def _erase_chars(self, count: int) -> None:
        self.lines[self.y].fill(self.x, min(self.x + count, self.cols), self._blank)
        self.wrap_pending = False
        self.dirty.add(self.y)

    def _erase_line(self, how: int) -> None:
        if how in (0, 1, 2):
            start = self.x if how == 0 else 0
            end = self.x + 1 if how == 1 else self.cols
            self.lines[self.y].fill(start, end, self._blank)
            self.wrap_pending = False
            self.dirty.add(self.y)

    def _erase_display(self, how: int) -> None:
        if how == 3:
            self.scrollback.clear()
            return
        if how not in (0, 1, 2):
            return
        if self.before_clear and (how == 2 or (how == 0 and self.x == self.y == 0)):
            self.before_clear()
        rows = {0: range(self.y + 1, self.rows), 1: range(self.y), 2: range(self.rows)}[how]
        for y in rows:
            self.lines[y].fill(0, self.cols, self._blank)
        self.dirty.update(rows)
        self.wrap_pending = False
        if how < 2:
            self._erase_line(how)

    def _align(self) -> None:
        for line in self.lines:
            line.fill(0, self.cols, DEFAULT)
            line.chars = ["E"] * self.cols
        self._touch(0, self.rows)

    # ------------------------------------------------------------------ modes and attributes

    def _set_region(self, params: list[int]) -> None:
        top = _param(params, 0) - 1
        bottom = min(_param(params, 1, self.rows), self.rows) - 1
        if top < bottom:
            self.top, self.bottom = top, bottom
            self._move_to(0, 0)

    def _ansi_mode(self, params: list[int], on: bool) -> None:
        for mode in params:
            if mode == 4:
                self.insert = on
            elif mode == 20:
                self.newline = on
            else:
                self._count_unsupported(f"CSI {mode}{'h' if on else 'l'}")

    def _private_mode(self, mode: int, on: bool) -> None:
        if mode == 5:
            self.reverse_screen = on
            self._touch(0, self.rows)
        elif mode == 6 and not self.ignore_origin:
            self.origin = on
            self._move_to(0, 0)
        elif mode == 7:
            self.autowrap = on
            self.wrap_pending = False
        elif mode == 25:
            self.cursor_visible = on
        else:  # including mode 3 (132 columns): the size is the user's decision
            self._count_unsupported(f"CSI ?{mode}{'h' if on else 'l'}")

    def _clear_tabs(self, how: int) -> None:
        if how == 0:
            self.tabs.discard(self.x)
        elif how == 3:
            self.tabs.clear()

    def _report_status(self, params: list[int]) -> None:
        kind = params[0]
        if kind == 5:
            self._reply("\x1b[0n")
        elif kind == 6:
            row = self.y - self.top if self.origin else self.y
            self._reply(f"\x1b[{row + 1};{self.x + 1}R")

    def _reply(self, text: str) -> None:
        if self.reply:
            self.reply(text.encode("ascii"))

    def _sgr(self, params: str) -> None:
        values = [_subparams(p) for p in params.split(";")[:MAX_PARAMS]]
        i = 0
        while i < len(values):
            sub = values[i]
            code = sub[0]
            i += 1
            if code in (38, 48):
                if len(sub) > 1:  # 38:5:n, 38:2:r:g:b or 38:2::r:g:b
                    color = _color([sub[1], *sub[-3:]] if sub[1] == 2 else sub[1:])
                else:
                    rest = [v[0] for v in values[i : i + 4]]
                    color = _color(rest)
                    i += {5: 2, 2: 4}.get(rest[0] if rest else 0, 1)
                if color is not None:
                    self.attrs = self.attrs._replace(**{"fg" if code == 38 else "bg": color})
            elif code == 0:
                self.attrs = DEFAULT
            elif 30 <= code <= 37:
                self.attrs = self.attrs._replace(fg=code - 30)
            elif 40 <= code <= 47:
                self.attrs = self.attrs._replace(bg=code - 40)
            elif 90 <= code <= 97:
                self.attrs = self.attrs._replace(fg=code - 90 + 8)
            elif 100 <= code <= 107:
                self.attrs = self.attrs._replace(bg=code - 100 + 8)
            elif code == 4 and len(sub) > 1:  # 4:0 is off, 4:3 (curly) and the like are plain underlines
                self.attrs = self.attrs._replace(underline=sub[1] != 0)
            elif code in _SGR:
                self.attrs = self.attrs._replace(**_SGR[code])
            else:
                self._count_unsupported(f"SGR {code}")


def _number(text: str) -> int:
    return min(int(text[:8]), MAX_PARAM) if text else 0


def _subparams(text: str) -> list[int]:
    return [_number(t) for t in text.split(":")]


def _numbers(params: str) -> list[int]:
    """Parameters of a sequence, at least one. Missing ones are 0; of `a:b` only a counts."""
    return [_number(p.partition(":")[0]) for p in params.split(";")[:MAX_PARAMS]]


def _param(params: list[int], i: int, default: int = 1) -> int:
    """A count or position, where 0 and missing mean the default."""
    return (params[i] if i < len(params) else 0) or default


def _color(values: list[int]) -> int | None:
    if len(values) >= 2 and values[0] == 5 and values[1] <= 255:
        return values[1]
    if len(values) >= 4 and values[0] == 2 and max(values[1:4]) <= 255:
        return RGB | values[1] << 16 | values[2] << 8 | values[3]
    return None


_SGR: dict[int, dict[str, bool | None]] = {
    1: {"bold": True},
    3: {"italic": True},
    4: {"underline": True},
    7: {"reverse": True},
    22: {"bold": False},
    23: {"italic": False},
    24: {"underline": False},
    27: {"reverse": False},
    39: {"fg": None},
    49: {"bg": None},
}

_ESC: dict[str, Callable[[Screen], None]] = {
    "7": Screen._save,
    "8": Screen._restore,
    "D": Screen.index,
    "E": Screen._next_line,
    "H": lambda s: s.tabs.add(s.x),
    "M": Screen._reverse_index,
    "c": Screen._hard_reset,
    "#8": Screen._align,
    "\\": lambda s: None,  # end of a string
    "=": lambda s: None,  # keypad modes: the terminal has no keyboard
    ">": lambda s: None,
}

_CSI: dict[str, Callable[[Screen, list[int]], None]] = {
    "@": lambda s, p: s._insert_chars(_param(p, 0)),
    "A": lambda s, p: s._up(_param(p, 0)),
    "B": lambda s, p: s._down(_param(p, 0)),
    "C": lambda s, p: s._move_x(s.x + _param(p, 0)),
    "D": lambda s, p: s._move_x(s.x - _param(p, 0)),
    "E": lambda s, p: (s._down(_param(p, 0)), s._move_x(0))[0],
    "F": lambda s, p: (s._up(_param(p, 0)), s._move_x(0))[0],
    "G": lambda s, p: s._move_x(_param(p, 0) - 1),
    "H": lambda s, p: s._move_to(_param(p, 0) - 1, _param(p, 1) - 1),
    "J": lambda s, p: s._erase_display(p[0]),
    "K": lambda s, p: s._erase_line(p[0]),
    "L": lambda s, p: s._edit_lines(-_param(p, 0)),
    "M": lambda s, p: s._edit_lines(_param(p, 0)),
    "P": lambda s, p: s._delete_chars(_param(p, 0)),
    "S": lambda s, p: s._scroll_up(_param(p, 0)),
    "T": lambda s, p: s._shift_lines(s.top, -_param(p, 0)),
    "X": lambda s, p: s._erase_chars(_param(p, 0)),
    "`": lambda s, p: s._move_x(_param(p, 0) - 1),
    "a": lambda s, p: s._move_x(s.x + _param(p, 0)),
    "c": lambda s, p: s._reply("\x1b[?6c") if p[0] == 0 else None,
    "d": lambda s, p: s._move_to(_param(p, 0) - 1, s.x),
    "e": lambda s, p: s._down(_param(p, 0)),
    "f": lambda s, p: s._move_to(_param(p, 0) - 1, _param(p, 1) - 1),
    "g": lambda s, p: s._clear_tabs(p[0]),
    "h": lambda s, p: s._ansi_mode(p, True),
    "l": lambda s, p: s._ansi_mode(p, False),
    "n": Screen._report_status,
    "r": Screen._set_region,
    "s": lambda s, p: s._save(),
    "u": lambda s, p: s._restore(),
    "!p": lambda s, p: s._soft_reset(),
}
