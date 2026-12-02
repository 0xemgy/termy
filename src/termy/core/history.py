"""Command history of a project."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from termy.core.files import write_atomically

log = logging.getLogger(__name__)

LIMIT = 1000


class History:
    def __init__(self, path: Path | None = None) -> None:
        """With a path, the history is loaded from there and saved after every command."""
        self._path = path
        self.entries: list[str] = self._load()
        self._position = len(self.entries)  # the end: the unfinished input
        self._unfinished = ""

    def add(self, command: str) -> None:
        if command.strip() and (not self.entries or self.entries[-1] != command):
            self.entries.append(command)
            del self.entries[:-LIMIT]
            self._save()
        self.leave()

    # ------------------------------------------------------------------ navigation

    def previous(self, current: str) -> str | None:
        """The command before the shown one, or None at the oldest."""
        if self._position == 0:
            return None
        if self._position == len(self.entries):
            self._unfinished = current
        self._position -= 1
        return self.entries[self._position]

    def next(self) -> str | None:
        """The command after the shown one; after the newest the unfinished input; None there."""
        if self._position == len(self.entries):
            return None
        self._position += 1
        if self._position == len(self.entries):
            return self._unfinished
        return self.entries[self._position]

    def leave(self) -> None:
        """The input was edited or sent: navigation starts at the end again."""
        self._position = len(self.entries)

    def search(self, query: str) -> list[str]:
        """Commands that contain the query, newest first, each once."""
        query = query.lower()
        return [e for e in dict.fromkeys(reversed(self.entries)) if query in e.lower()]

    # ------------------------------------------------------------------ file

    def _load(self) -> list[str]:
        if self._path is None or not self._path.exists():
            return []
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("history %s could not be read: %s", self._path, e)
            return []
        return [e for e in data if isinstance(e, str)][-LIMIT:] if isinstance(data, list) else []

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            write_atomically(self._path, json.dumps(self.entries, ensure_ascii=False, indent=0))
        except OSError as e:
            log.warning("history %s could not be saved: %s", self._path, e)
