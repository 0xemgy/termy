"""Applies the events of a recording to a screen, through the same parser as live data."""

from __future__ import annotations

from typing import Any

from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.term.snapshot import load_state


class Replayer:
    def __init__(self, screen: Screen) -> None:
        self._screen = screen
        self._parser = Parser(screen)

    def apply(self, event: dict[str, Any]) -> None:
        """Other events do nothing. Raises LookupError, TypeError or ValueError for bad ones."""
        kind = event["e"]
        if kind in ("rx", "echo"):
            self._parser.feed(event["d"].encode("latin-1"))
        elif kind == "state":
            self._parser = Parser(self._screen, event["encoding"])
            load_state(self._screen, event["screen"])
            self._parser.load(event["parser"])
        elif kind == "parser":
            self._parser = Parser(self._screen, event["encoding"])
        elif kind == "resize":
            self._screen.resize(event["cols"], event["rows"])
        elif kind == "clear":
            self._screen.clear()
        elif kind == "erase":
            for row, start, end in event["rows"]:
                self._screen.erase(self._screen.scrolled + row, start, end)
