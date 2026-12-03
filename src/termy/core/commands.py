"""Commands, aliases and placeholders (ADR-006)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

# "<name>": starts with a letter right after "<", so that "a < b" is not a placeholder.
PLACEHOLDER = re.compile(r"<[A-Za-z_][^<>]*>")


@dataclass(frozen=True)
class Command:
    command: str
    alias: str = ""
    description: str = ""
    category: str = ""
    shortcut: str = ""  # F1 to F12
    extra: dict[str, Any] = field(default_factory=dict)  # unknown fields of the project file
    # Disabled: not sent by the sidebar or the shortcut, not suggested, alias not resolved.
    enabled: bool = True
    shortcut_sends: bool | None = None  # the shortcut sends (True) or loads (False); None: the global setting

    def __post_init__(self) -> None:
        if not self.command.strip():
            raise ValueError("the command is empty")
        if "\r" in self.command or "\n" in self.command:
            raise ValueError("a command is a single line")
        if re.search(r"\s", self.alias):
            raise ValueError(f"the alias {self.alias!r} is not one word")

    @property
    def name(self) -> str:
        """What is shown for the command."""
        return self.alias or self.command

    @property
    def placeholders(self) -> list[str]:
        return PLACEHOLDER.findall(self.command)

    def filled(self, arguments: list[str]) -> str:
        """The command with its placeholders replaced."""
        left = iter(arguments)
        return PLACEHOLDER.sub(lambda _: next(left), self.command)


class Catalog:
    """Commands of a project. A command and an alias can exist only once."""

    def __init__(self, commands: Iterable[Command] = ()) -> None:
        self._commands: list[Command] = []
        for command in commands:
            self.add(command)

    def __iter__(self) -> Iterator[Command]:
        return iter(self._commands)

    def __len__(self) -> int:
        return len(self._commands)

    def add(self, command: Command) -> None:
        if self.by_command(command.command):
            raise ValueError(f"{command.command!r} is already in the catalog")
        if command.alias and self.by_alias(command.alias):
            raise ValueError(f"the alias {command.alias!r} is already in use")
        self._commands.append(command)

    def by_command(self, text: str) -> Command | None:
        return next((c for c in self._commands if c.command == text), None)

    def by_alias(self, alias: str) -> Command | None:
        return next((c for c in self._commands if c.alias == alias), None) if alias else None

    @property
    def enabled(self) -> list[Command]:
        return [c for c in self._commands if c.enabled]


def resolve(line: str, catalog: Catalog) -> str:
    """What is sent for a line. Raises ValueError if a placeholder is not filled in.

    An alias only counts as the whole line, or with exactly as many arguments as its command has placeholders.
    Anything else is sent as typed, so that a device command that starts with an alias is never changed.
    The alias of a disabled command is not resolved.
    """
    result = line
    words = line.split()
    if words and not catalog.by_command(line):
        command = catalog.by_alias(words[0])
        command = command if command and command.enabled else None
        if command and len(words) == 1:
            result = command.command
        elif command and len(words) - 1 == len(command.placeholders):
            result = command.filled(words[1:])
    if missing := PLACEHOLDER.findall(result):
        raise ValueError(f"Fill in {', '.join(missing)}, or send the line as it is with Ctrl+Enter.")
    return result
