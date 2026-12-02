"""The screen as plain data, and back.

A snapshot is what the user sees. A state also holds what influences later output (modes, scroll region, ...),
so that a replay can continue from it. The scrollback belongs to neither.
"""

from __future__ import annotations

from typing import Any

from termy.term.screen import DEFAULT, Attrs, Line, Screen, _Saved

MAX_SIZE = 1000  # columns or rows

_FLAGS = (
    "origin",
    "insert",
    "newline",
    "autowrap",
    "wrap_pending",
    "reverse_screen",
    "cursor_visible",
    "shift",
)


def dump_snapshot(screen: Screen) -> dict[str, Any]:
    return {
        "cols": screen.cols,
        "rows": screen.rows,
        "x": screen.x,
        "y": screen.y,
        "cursor": screen.cursor_visible,
        "reverse": screen.reverse_screen,
        "lines": [_dump_line(line) for line in screen.lines],
    }


def load_snapshot(screen: Screen, data: dict[str, Any]) -> None:
    """Show a snapshot. Raises KeyError, TypeError or ValueError if the data makes no sense."""
    cols, rows = int(data["cols"]), int(data["rows"])
    if not (1 <= cols <= MAX_SIZE and 1 <= rows <= MAX_SIZE):
        raise ValueError(f"a screen of {cols} x {rows} is not possible")
    lines = [_load_line(runs, cols) for runs in data["lines"]]
    if len(lines) != rows:
        raise ValueError("the number of lines differs from the number of rows")
    x, y = int(data["x"]), int(data["y"])
    if not (0 <= x < cols and 0 <= y < rows):
        raise ValueError("the cursor is outside the screen")
    if (cols, rows) != (screen.cols, screen.rows):
        screen.resize(cols, rows)
    screen.reset()
    screen.lines = lines
    screen.x, screen.y = x, y
    screen.cursor_visible, screen.reverse_screen = bool(data["cursor"]), bool(data["reverse"])


def dump_state(screen: Screen) -> dict[str, Any]:
    s = screen
    saved = s._saved
    return {
        **dump_snapshot(s),
        "flags": {name: getattr(s, name) for name in _FLAGS} | {"ignore_origin": s.ignore_origin},
        "region": [s.top, s.bottom],
        "attrs": list(s.attrs),
        "charsets": list(s.charsets),
        "tabs": sorted(s.tabs),
        "title": s.title,
        "saved": {
            "x": saved.x,
            "y": saved.y,
            "attrs": list(saved.attrs),
            "origin": saved.origin,
            "charsets": list(saved.charsets),
            "shift": saved.shift,
        },
    }


def load_state(screen: Screen, data: dict[str, Any]) -> None:
    """Raises KeyError, TypeError or ValueError if the data makes no sense."""
    top, bottom = data["region"]
    if not 0 <= top <= bottom < int(data["rows"]):
        raise ValueError("the scroll region is outside the screen")
    saved = data["saved"]
    load_snapshot(screen, data)
    s = screen
    for name in _FLAGS:
        setattr(s, name, data["flags"][name])
    s.ignore_origin = bool(data["flags"].get("ignore_origin", False))  # older recordings don't have it
    s.top, s.bottom = top, bottom
    s.attrs = Attrs(*data["attrs"])
    s.charsets = _charsets(data["charsets"])
    s.shift = 1 if s.shift else 0
    s.tabs = {int(t) for t in data["tabs"] if 0 <= int(t) < s.cols}
    s.title = str(data["title"])
    s._saved = _Saved(
        int(saved["x"]),
        max(0, int(saved["y"])),
        Attrs(*saved["attrs"]),
        bool(saved["origin"]),
        _charsets(saved["charsets"]),
        1 if saved["shift"] else 0,
    )


def snapshot_text(data: dict[str, Any]) -> list[str]:
    """The rows as plain text, without blanks at the end."""
    return ["".join(run[0] for run in runs).rstrip(" ") for runs in data["lines"]]


def _charsets(data: Any) -> tuple[str, str]:
    first, second = data
    return str(first), str(second)


def _dump_line(line: Line) -> list[list[Any]]:
    """Runs of [text] or [text, attributes], without untouched blanks at the end."""
    runs: list[list[Any]] = []
    end = len(line.chars)
    while end and line.chars[end - 1] == " " and line.attrs[end - 1] == DEFAULT:
        end -= 1
    start = 0
    while start < end:
        attrs = line.attrs[start]
        stop = start + 1
        while stop < end and line.attrs[stop] == attrs:
            stop += 1
        text = "".join(line.chars[start:stop])
        runs.append([text] if attrs == DEFAULT else [text, list(attrs)])
        start = stop
    return runs


def _load_line(runs: list[list[Any]], cols: int) -> Line:
    line = Line(cols)
    x = 0
    for text, *rest in runs:
        attrs = Attrs(*rest[0]) if rest else DEFAULT
        if x + len(text) > cols:
            raise ValueError("a line is longer than the screen is wide")
        line.chars[x : x + len(text)] = text
        line.attrs[x : x + len(text)] = [attrs] * len(text)
        x += len(text)
    return line
