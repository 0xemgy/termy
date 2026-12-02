"""Text selection on the character buffer.

A selection marks positions (absolute line number, column), not content: it survives output of the device,
and copying reads what is there at that moment (ADR-012).
"""

from __future__ import annotations

from enum import Enum, auto

from termy.term.screen import Screen

Position = tuple[int, int]  # absolute line number, column


class Unit(Enum):
    CHARACTER = auto()
    WORD = auto()
    LINE = auto()


class Selection:
    def __init__(self, screen: Screen) -> None:
        self._screen = screen
        self._anchor: Position | None = None
        self._head: Position = (0, 0)
        self._unit = Unit.CHARACTER

    def start(self, position: Position, unit: Unit = Unit.CHARACTER) -> None:
        self._anchor = self._head = position
        self._unit = unit

    def extend(self, position: Position) -> None:
        """Move the end that isn't the anchor, e.g. while dragging."""
        if self._anchor is None:
            self.start(position)
        else:
            self._head = position

    def select_screen(self) -> None:
        s = self._screen
        self.start((s.scrolled, 0), Unit.LINE)
        self._head = (s.end_line - 1, 0)

    def clear(self) -> None:
        self._anchor = None

    @property
    def span(self) -> tuple[Position, Position] | None:
        """First position and the position after the last one, or None. Ends when its lines are gone."""
        s = self._screen
        if self._anchor is None:
            return None
        first, last = sorted((self._anchor, self._head))
        if first[0] < s.first_line or last[0] >= s.end_line:
            self._anchor = None
            return None
        if self._unit is Unit.LINE:
            return (first[0], 0), (last[0], s.cols)
        if self._unit is Unit.WORD:
            return (first[0], self._word(first)[0]), (last[0], self._word(last)[1])
        return None if first == last else (first, last)

    def columns(self, number: int) -> tuple[int, int] | None:
        """Selected columns of a line as a range, or None."""
        span = self.span
        if span is None or not span[0][0] <= number <= span[1][0]:
            return None
        start = span[0][1] if number == span[0][0] else 0
        end = span[1][1] if number == span[1][0] else self._screen.cols
        return (start, end) if start < end else None

    @property
    def text(self) -> str:
        """Plain text. Blanks at the end of a line are dropped, unless the selection ends inside them."""
        span = self.span
        if span is None:
            return ""
        rows: list[str] = []
        for number in range(span[0][0], span[1][0] + 1):
            start, end = self.columns(number) or (0, 0)
            line = self._screen.line_at(number).text
            part = line[start:end]
            rows.append(part.rstrip(" ") if end >= len(line) else part)
        return "\n".join(rows)

    def _word(self, position: Position) -> tuple[int, int]:
        """Range of the word at a position; a blank is a word of its own kind."""
        line = self._screen.line_at(position[0]).text
        x = min(position[1], len(line) - 1)
        blank = line[x] == " "
        start = end = x
        while start > 0 and (line[start - 1] == " ") == blank:
            start -= 1
        while end < len(line) and (line[end] == " ") == blank:
            end += 1
        return start, end
