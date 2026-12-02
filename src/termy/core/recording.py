"""Recording file (`.termyrec`): JSON Lines, a header and then one event per line (ADR-010)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = "termy-rec"
VERSION = 1


class RecordingError(Exception):
    """The file can't be used at all."""


class Recorder:
    """Writes events as they happen. All methods that write raise OSError."""

    def __init__(
        self, path: Path, header: dict[str, Any], clock: Callable[[], int] = time.monotonic_ns
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._clock = clock
        self._start = clock()
        self._paused_at: int | None = None
        self._paused = 0  # ns in all pauses so far
        self._file = path.open("x", encoding="utf-8", newline="\n")  # never overwrites
        started = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self._write({"schema": SCHEMA, "version": VERSION, "started": started, **header})

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    @property
    def duration(self) -> float:
        """Recorded seconds, without pauses."""
        end = self._clock() if self._paused_at is None else self._paused_at
        return (end - self._start - self._paused) / 1e9

    def event(self, kind: str, t_ns: int | None = None, **fields: Any) -> None:
        """Nothing is written during a pause."""
        if self._paused_at is None:
            t = (self._clock() if t_ns is None else t_ns) - self._start - self._paused
            self._write({"t": max(0, t), "e": kind, **fields})

    def data(self, kind: str, data: bytes, t_ns: int | None = None, **fields: Any) -> None:
        """An event with bytes: each byte becomes the character with the same number."""
        self.event(kind, t_ns, d=data.decode("latin-1"), **fields)

    def pause(self) -> None:
        if self._paused_at is None:
            self.event("pause")
            self._paused_at = self._clock()

    def resume(self) -> None:
        if self._paused_at is not None:
            self._paused += self._clock() - self._paused_at
            self._paused_at = None
            self.event("resume")

    def flush(self) -> None:
        self._file.flush()

    def close(self) -> None:
        self._file.close()

    def _write(self, data: dict[str, Any]) -> None:
        self._file.write(json.dumps(data, ensure_ascii=True, separators=(",", ":")) + "\n")


@dataclass
class Recording:
    header: dict[str, Any]
    events: list[dict[str, Any]]
    skipped: int = 0  # lines that could not be read
    snapshots: list[int] = field(default_factory=list)  # positions in `events`

    @property
    def duration(self) -> float:
        return self.events[-1]["t"] / 1e9 if self.events else 0.0


def load_recording(path: Path) -> Recording:
    """An incomplete last line, as after a crash, is left out. Unknown events are kept."""
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError) as e:
        raise RecordingError(f"{path} could not be read: {e}") from e
    header = _parse(lines[0])
    if header is None or header.get("schema") != SCHEMA:
        raise RecordingError(f"{path} is not a termy recording")
    version = header.get("version")
    if not isinstance(version, int) or not 1 <= version <= VERSION:
        raise RecordingError(f"{path} was written by a newer termy")
    recording = Recording(header, [])
    last = 0
    for line in lines[1:]:
        if not line:
            continue
        event = _parse(line)
        if event is None or not isinstance(event.get("e"), str) or type(event.get("t")) is not int:
            recording.skipped += 1
            continue
        event["t"] = last = max(last, event["t"])  # time never goes back
        if event["e"] == "snap":
            recording.snapshots.append(len(recording.events))
        recording.events.append(event)
    return recording


def _parse(line: str) -> dict[str, Any] | None:
    try:
        data = json.loads(line)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
