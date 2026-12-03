"""Settings of the application (not of a project), in an INI file in termy home (ADR-009)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QSettings
from PySide6.QtGui import QColor

from termy.core.files import home

RECENT = 8
RECENT_IDENTIFIERS = 12
CURSORS = ("block", "underline", "bar")
SHOWN = ("off", "hover", "always")  # when row and column, or the times of commands, are shown


@dataclass(frozen=True)
class Appearance:
    font_family: str = ""  # empty: termy's choice
    font_size: int = 11
    foreground: str = "#d4d4d4"
    background: str = "#1e1e1e"
    cursor: str = "block"
    show_cursor: int = 1
    position: str = "hover"
    times: str = "hover"
    history_rows: int = 4
    margin: str = "#3b3b3b"  # around the terminal
    shortcut_sends: int = 0  # a shortcut of a command: 0 loads it into the input, 1 sends it
    connect_at_start: int = 0


class Settings:
    def __init__(self) -> None:
        self._ini = QSettings(str(home() / "termy.ini"), QSettings.Format.IniFormat)

    # ------------------------------------------------------------------ appearance

    @property
    def appearance(self) -> Appearance:
        """Values that make no sense are replaced by their default."""
        default = Appearance()
        values: dict[str, Any] = {}
        for name, fallback in asdict(default).items():
            text = str(self._ini.value(f"appearance/{name}", fallback))
            values[name] = text if isinstance(fallback, str) else _int(text, fallback)
        if not 4 <= values["font_size"] <= 72:
            values["font_size"] = default.font_size
        if not 1 <= values["history_rows"] <= 20:
            values["history_rows"] = default.history_rows
        if values["cursor"] not in CURSORS:
            values["cursor"] = default.cursor
        for name in ("position", "times"):
            if values[name] not in SHOWN:
                values[name] = getattr(default, name)
        for name in ("foreground", "background", "margin"):
            if not QColor(values[name]).isValid():
                values[name] = getattr(default, name)
        return Appearance(**values)

    @appearance.setter
    def appearance(self, appearance: Appearance) -> None:
        for name, value in asdict(appearance).items():
            self._ini.setValue(f"appearance/{name}", value)

    # ------------------------------------------------------------------ recent projects

    @property
    def recent(self) -> list[Path]:
        """Newest first, only those that still exist."""
        value: Any = self._ini.value("recent", [])
        paths = [value] if isinstance(value, str) else list(value or [])
        return [Path(p) for p in paths if Path(p).exists()]

    def add_recent(self, path: Path) -> None:
        path = path.resolve()
        paths = [path, *(p for p in self.recent if p != path)]
        self._ini.setValue("recent", [str(p) for p in paths[:RECENT]])

    # ------------------------------------------------------------------ CAN identifiers

    def identifiers(self, name: str) -> list[str]:
        """Used TX or RX identifiers, newest first, e.g. "0x600" or "0x18DA10F1 ext"."""
        value: Any = self._ini.value(f"identifiers/{name}", [])
        return [value] if isinstance(value, str) else [str(v) for v in value or []]

    def add_identifier(self, name: str, text: str) -> None:
        texts = [text, *(t for t in self.identifiers(name) if t != text)]
        self._ini.setValue(f"identifiers/{name}", texts[:RECENT_IDENTIFIERS])

    # ------------------------------------------------------------------ window

    def window(self) -> tuple[QByteArray, QByteArray]:
        """Geometry and state; empty if there are none."""
        empty = QByteArray()
        geometry, state = self._ini.value("window/geometry", empty), self._ini.value("window/state", empty)
        return (
            geometry if isinstance(geometry, QByteArray) else empty,
            state if isinstance(state, QByteArray) else empty,
        )

    def save_window(self, geometry: QByteArray, state: QByteArray) -> None:
        self._ini.setValue("window/geometry", geometry)
        self._ini.setValue("window/state", state)

    def sidebar(self, name: str) -> tuple[bool, int]:
        """Minimized, and the width to restore it to."""
        minimized = str(self._ini.value(f"window/{name}_minimized", "0")) in ("1", "true")
        width = _int(str(self._ini.value(f"window/{name}_width", 280)), 280)
        return minimized, max(100, min(width, 2000))

    def save_sidebar(self, name: str, minimized: bool, width: int) -> None:
        self._ini.setValue(f"window/{name}_minimized", int(minimized))
        self._ini.setValue(f"window/{name}_width", width)


def _int(text: str, fallback: int) -> int:
    try:
        return int(text)
    except ValueError:
        return fallback
