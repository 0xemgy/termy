"""Command history of a project."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from termy.core.files import write_atomically

log = logging.getLogger(__name__)

LIMIT = 1000


@dataclass(frozen=True)
class Entry:
    command: str
    time: datetime | None = None  # local; None in histories of older versions
    script: str = ""  # name of the script that sent it


class History:
    def __init__(self, path: Path | None = None) -> None:
        """With a path, the history is loaded from there and saved after every command."""
        self._path = path
        self.entries: list[Entry] = self._load()
        self._position = len(self.entries)  # the end: the unfinished input
        self._unfinished = ""

    def add(self, command: str, script: str = "", save: bool = True) -> None:
        """`save` False: the caller calls `save` later, for many commands at once."""
        if command.strip():
            self.entries.append(Entry(command, datetime.now().astimezone(), script))
            del self.entries[:-LIMIT]
            if save:
                self.save()
        self.leave()

    def clear(self, scripts_only: bool = False) -> None:
        self.entries[:] = [e for e in self.entries if scripts_only and not e.script]
        self.save()
        self.leave()

    @property
    def commands(self) -> list[str]:
        """Oldest first, with repetitions."""
        return [e.command for e in self.entries]

    # ------------------------------------------------------------------ navigation
    # A command that was sent several times in a row is one step.

    def previous(self, current: str) -> str | None:
        """The command before the shown one, or None at the oldest."""
        commands = self.commands
        position = self._position - 1
        if self._position < len(commands):
            while position >= 0 and commands[position] == commands[self._position]:
                position -= 1
        if position < 0:
            return None
        if self._position == len(commands):
            self._unfinished = current
        self._position = position
        return commands[position]

    def next(self) -> str | None:
        """The command after the shown one; after the newest the unfinished input; None there."""
        commands = self.commands
        if self._position == len(commands):
            return None
        shown = commands[self._position]
        while self._position < len(commands) and commands[self._position] == shown:
            self._position += 1
        return self._unfinished if self._position == len(commands) else commands[self._position]

    def leave(self) -> None:
        """The input was edited or sent: navigation starts at the end again."""
        self._position = len(self.entries)

    def search(self, query: str) -> list[str]:
        """Commands that contain the query, newest first, each once."""
        query = query.lower()
        return [e for e in dict.fromkeys(reversed(self.commands)) if query in e.lower()]

    # ------------------------------------------------------------------ file

    def _load(self) -> list[Entry]:
        if self._path is None or not self._path.exists():
            return []
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("history %s could not be read: %s", self._path, e)
            return []
        items = [_entry(item) for item in data] if isinstance(data, list) else []
        return [e for e in items if e is not None][-LIMIT:]

    def save(self) -> None:
        if self._path is None:
            return
        try:
            data = [_data(e) for e in self.entries]
            write_atomically(self._path, json.dumps(data, ensure_ascii=False, indent=0))
        except OSError as e:
            log.warning("history %s could not be saved: %s", self._path, e)


def _entry(item: Any) -> Entry | None:
    """Older versions stored only the text of the command."""
    if isinstance(item, str):
        return Entry(item)
    if not isinstance(item, dict) or not isinstance(item.get("command"), str):
        return None
    try:
        return Entry(item["command"], datetime.fromisoformat(item["time"]), str(item.get("script", "")))
    except (KeyError, TypeError, ValueError):
        return Entry(item["command"])


def _data(entry: Entry) -> str | dict[str, str]:
    if entry.time is None:
        return entry.command
    data = {"time": entry.time.isoformat(timespec="seconds"), "command": entry.command}
    return data | {"script": entry.script} if entry.script else data
