"""Scripts: sequences of commands with a pause after each (ADR-028)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from termy.core.commands import Catalog, resolve

MAX_WAIT_MS = 24 * 3600 * 1000
MAX_REPEAT = 1_000_000


@dataclass(frozen=True)
class Step:
    command: str  # as it would be typed: an alias is replaced when the script starts
    wait_ms: int = 0  # after sending, before the next step
    extra: dict[str, Any] = field(default_factory=dict)  # unknown fields of the project file

    def __post_init__(self) -> None:
        if not self.command.strip():
            raise ValueError("the command is empty")
        if "\r" in self.command or "\n" in self.command:
            raise ValueError("a command is a single line")
        if not 0 <= self.wait_ms <= MAX_WAIT_MS:
            raise ValueError(f"the wait of {self.wait_ms} ms is not between 0 and {MAX_WAIT_MS}")


@dataclass(frozen=True)
class Script:
    name: str
    steps: tuple[Step, ...]
    repeat: int = 1  # 0: until it is stopped
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("the script has no name")
        if not self.steps:
            raise ValueError("the script has no steps")
        if not 0 <= self.repeat <= MAX_REPEAT:
            raise ValueError(f"{self.repeat} repetitions are not between 0 and {MAX_REPEAT}")
        if self.repeat == 0 and not any(s.wait_ms for s in self.steps):
            raise ValueError("a script that repeats until it is stopped needs a wait")

    def lines(self, catalog: Catalog) -> list[str]:
        """What is sent, step by step. Raises ValueError before anything is sent, not in the middle."""
        return [self._line(number, step, catalog) for number, step in enumerate(self.steps, 1)]

    def _line(self, number: int, step: Step, catalog: Catalog) -> str:
        try:
            return resolve(step.command, catalog)
        except ValueError:
            raise ValueError(
                f"Script {self.name!r}, step {number}: {step.command!r} has a placeholder without a value"
            ) from None
