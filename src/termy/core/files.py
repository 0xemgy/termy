from __future__ import annotations

import os
from pathlib import Path


def home() -> Path:
    """Folder for settings, history and the default project: TERMY_HOME or the platform's default."""
    if path := os.environ.get("TERMY_HOME"):
        return Path(path)
    if path := os.environ.get("LOCALAPPDATA"):
        return Path(path) / "termy"
    return Path.home() / ".local" / "share" / "termy"


def write_atomically(path: Path, text: str) -> None:
    """The file has either its old or its new content, also after a crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, path)
