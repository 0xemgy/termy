"""Snapshots of a project, kept until they are deleted (user, 2026-12-03).

One JSON file per snapshot in a folder per project, named by the time it was taken, e.g.
`snapshots/<project id>/20261203-140311-123456.json`. The screen is kept with its attributes, so it can be
shown again with colours; text and HTML are made from it when copying or saving.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from termy.core.files import write_atomically

log = logging.getLogger(__name__)

SCHEMA = "termy-snapshot"
VERSION = 1
REASONS = {"manual": "manual", "idle": "idle", "clear": "before clear", "marker": "marker"}


@dataclass(frozen=True)
class Snapshot:
    taken: datetime  # local time
    why: str  # manual, idle, clear or marker
    screen: dict[str, Any]  # as `dump_snapshot` makes it
    recorded: bool = False  # also part of a recording
    path: Path | None = None  # where it is stored
    source: str = ""  # taken from a playback: file and time in the recording

    @property
    def automatic(self) -> bool:
        return self.why != "manual"

    @property
    def reason(self) -> str:
        played = ", from recording" if self.source else ""
        return REASONS.get(self.why, self.why) + (", recorded" if self.recorded else "") + played


class SnapshotStore:
    """The snapshots of one project, newest first."""

    def __init__(self, folder: Path | None = None) -> None:
        """Without a folder, nothing is stored (tests, a project that can't be saved)."""
        self.folder = folder
        self.snapshots: list[Snapshot] = self._load()

    def add(self, snapshot: Snapshot) -> Snapshot:
        """Stores it; a file that exists already is never overwritten."""
        if self.folder is not None:
            try:
                path = self._new_path(snapshot.taken)
                data = {
                    "schema": SCHEMA,
                    "version": VERSION,
                    "taken": snapshot.taken.isoformat(timespec="milliseconds"),
                    "why": snapshot.why,
                    "recorded": snapshot.recorded,
                    **({"source": snapshot.source} if snapshot.source else {}),
                    "screen": snapshot.screen,
                }
                write_atomically(path, json.dumps(data, ensure_ascii=False))
                snapshot = replace(snapshot, path=path)
            except OSError as e:
                log.warning("snapshot could not be stored in %s: %s", self.folder, e)
        self.snapshots.insert(0, snapshot)
        return snapshot

    def delete(self, snapshots: list[Snapshot]) -> None:
        for snapshot in snapshots:
            if snapshot in self.snapshots:
                self.snapshots.remove(snapshot)
            if snapshot.path is not None:
                try:
                    snapshot.path.unlink(missing_ok=True)
                except OSError as e:
                    log.warning("snapshot %s could not be deleted: %s", snapshot.path, e)

    def _new_path(self, taken: datetime) -> Path:
        assert self.folder is not None
        stem = f"{taken:%Y%m%d-%H%M%S-%f}"
        path, n = self.folder / f"{stem}.json", 1
        while path.exists():
            path, n = self.folder / f"{stem}-{n}.json", n + 1
        return path

    def _load(self) -> list[Snapshot]:
        if self.folder is None or not self.folder.is_dir():
            return []
        found = (_read(path) for path in sorted(self.folder.glob("*.json"), reverse=True))
        return [s for s in found if s is not None]


def _read(path: Path) -> Snapshot | None:
    """None for a damaged file: it is skipped, not deleted."""
    try:
        return _snapshot(json.loads(path.read_text(encoding="utf-8")), path)
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.warning("snapshot %s could not be read: %s", path, e)
        return None


def _snapshot(data: Any, path: Path) -> Snapshot:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("screen"), dict):
        raise ValueError("not a termy snapshot")
    return Snapshot(
        datetime.fromisoformat(data["taken"]),
        str(data["why"]),
        data["screen"],
        bool(data.get("recorded")),
        path,
        str(data.get("source") or ""),
    )


def file_name(project: str, taken: datetime, suffix: str) -> str:
    """Suggested name when saving: project first, as recordings are named."""
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in project) or "snapshot"
    return f"{safe}_{taken:%Y%m%d-%H%M%S}{suffix}"
