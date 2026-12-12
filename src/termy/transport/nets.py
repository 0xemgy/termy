"""PCAN nets are optional: their code is a file in a folder that is given at the start (ADR-026).

termy neither contains nor installs it. Without it, only PCAN-Basic is used. The file
`termy_nets.py` has to define
- `list_nets()`: a list of objects with the fields of `NetInfo`,
- `NetDevice(name)`: an opened net, as `Device` in transport/pcan.py describes it.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from termy.transport.pcan import Device

log = logging.getLogger(__name__)

OPTION = "--pcan-nets"
MODULE = "termy_nets"
_implementation: Any = None  # the loaded module


@dataclass(frozen=True)
class NetInfo:
    name: str
    bitrate: int  # bit/s
    internal: bool  # between programs on this PC, without an adapter
    available: bool  # False: the adapter of the net is not connected


def enable(folder: Path) -> str:
    """Load the file from this folder. Returns what is wrong, or ""."""
    global _implementation
    folder = folder.expanduser().resolve()
    file = folder / f"{MODULE}.py"
    spec = importlib.util.spec_from_file_location(MODULE, file)
    if not file.is_file() or spec is None or spec.loader is None:
        return f"PCAN nets are not available: there is no {file.name} in {folder}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE] = module
    sys.path.append(str(folder))  # for what it imports; last, so that nothing there hides another module
    try:
        spec.loader.exec_module(module)
    except Exception as e:  # foreign code: whatever is wrong there, termy has to start
        log.exception("%s could not be loaded", file)
        sys.path.remove(str(folder))
        del sys.modules[MODULE]
        return f"PCAN nets are not available: {file} could not be loaded: {e}"
    _implementation = module
    return ""


def enabled() -> bool:
    return _implementation is not None


def list_nets() -> list[NetInfo]:
    """The existing nets; empty if nets are not enabled."""
    return _implementation.list_nets() if enabled() else []


def open_net(name: str) -> Device:
    if not enabled():
        raise ValueError(f"PCAN nets need the option {OPTION} at the start of termy")
    return _implementation.NetDevice(name)
