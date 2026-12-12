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
HISTORY_ROWS = (4, 20)  # lowest and highest


@dataclass(frozen=True)
class Appearance:
    font_family: str = ""  # empty: termy's choice
    font_size: int = 11
    foreground: str = "#d4d4d4"
    background: str = "#1e1e1e"
    show_cursor: int = 1
    history_rows: int = 4
    connect_at_start: int = 1  # only if the project says to what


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
        if not HISTORY_ROWS[0] <= values["history_rows"] <= HISTORY_ROWS[1]:
            values["history_rows"] = default.history_rows
        for name in ("foreground", "background"):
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


def _int(text: str, fallback: int) -> int:
    try:
        return int(text)
    except ValueError:
        return fallback
