"""Project file (`.termy`): reading with validation and migration, and writing."""

from __future__ import annotations

import codecs
import json
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from termy.core.commands import Catalog, Command
from termy.core.files import write_atomically
from termy.core.refresh import parse_marker
from termy.core.scripts import Script, Step

SCHEMA = "termy-project"
COMMANDS_SCHEMA = "termy-commands"
VERSION = 3
COMMANDS_VERSION = 1
LINE_ENDINGS = {"None": "", "CR": "\r", "LF": "\n", "CRLF": "\r\n"}

T = TypeVar("T")


class ProjectError(Exception):
    """The file can't be used at all."""


@dataclass(frozen=True)
class TerminalConfig:
    cols: int = 80
    rows: int = 23
    scrollback: int = 2000
    encoding: str = "utf-8"
    origin_mode: bool = False  # False: the device's origin mode (DECOM) is ignored
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TcpConfig:
    host: str
    port: int
    timeout_ms: int = 5000
    auto_reconnect: bool = False
    rx_buffer: int = 65536
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.host.strip():
            raise ValueError("host is missing")
        if not 1 <= self.port <= 65535:
            raise ValueError(f"port {self.port} is not between 1 and 65535")
        if self.timeout_ms < 1 or self.rx_buffer < 1:
            raise ValueError("timeout and receive buffer must be positive")


@dataclass(frozen=True)
class CanConfig:
    channel: str = ""
    device_id: int | None = None  # finds the adapter when the channel numbers have changed
    bitrate: int = 250_000
    tx_id: int = 0x600
    tx_extended: bool = False
    rx_id: int = 0x601
    rx_extended: bool = False
    net: str = ""  # an existing PCAN net; empty: the channel, with the bitrate
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, can_id, extended in (
            ("TX", self.tx_id, self.tx_extended),
            ("RX", self.rx_id, self.rx_extended),
        ):
            if not 0 <= can_id <= (0x1FFFFFFF if extended else 0x7FF):
                kind = "extended" if extended else "standard"
                raise ValueError(f"{name} identifier 0x{can_id:X} is not a valid {kind} identifier")


@dataclass(frozen=True)
class SnapshotConfig:
    """When a recording takes snapshots by itself."""

    on_clear: bool = True
    idle_ms: int = 1000  # 0: not
    marker: str = ""  # with escapes, e.g. ESC as \x1b; empty: none
    in_sidebar: bool = True  # automatic ones are also listed in the snapshot sidebar
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        parse_marker(self.marker)


@dataclass
class Project:
    name: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))  # names the history
    description: str = ""
    terminal: TerminalConfig = field(default_factory=TerminalConfig)
    transport: str = "can"
    tcp: TcpConfig = field(default_factory=lambda: TcpConfig("127.0.0.1", 2323))
    can: CanConfig = field(default_factory=CanConfig)
    line_ending: str = "CR"
    local_echo: bool = False
    snapshots: SnapshotConfig = field(default_factory=SnapshotConfig)
    commands: Catalog = field(default_factory=Catalog)
    scripts: list[Script] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProjectFile:
    """A project with its file. `problems` name the fields that were invalid and got their default."""

    path: Path
    project: Project
    problems: list[str] = field(default_factory=list)
    read_only: bool = False
    keep_backup: bool = False  # the file differs from what would be written: save it as .bak first
    # The CAN settings as the project was loaded or created. Saving doesn't change them (user, 2026-12-03).
    loaded_can: CanConfig | None = None

    def __post_init__(self) -> None:
        if self.loaded_can is None:
            self.loaded_can = self.project.can

    def save(self) -> None:
        if self.read_only:
            raise ProjectError(
                f"{self.path.name} was written by a newer termy or is unreadable; it is not changed"
            )
        try:
            if self.keep_backup and self.path.exists():
                shutil.copy2(self.path, self.path.with_name(self.path.name + ".bak"))
                self.keep_backup = False
            write_atomically(
                self.path, json.dumps(to_data(self.project), ensure_ascii=False, indent=2) + "\n"
            )
        except OSError as e:
            raise ProjectError(f"{self.path} could not be saved: {e}") from e


def load(path: Path) -> ProjectFile:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ProjectError(f"{path} could not be read: {e}") from e
    except ValueError as e:
        raise ProjectError(f"{path} is not a JSON file: {e}") from e
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ProjectError(f"{path} is not a termy project")
    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ProjectError(f"{path} has no valid version")
    old = version < VERSION
    while version < VERSION:
        data = MIGRATIONS[version](data)
        version += 1
    problems: list[str] = []
    project = _project(_Reader(data, "", problems), path.stem)
    return ProjectFile(
        path, project, problems, read_only=version > VERSION, keep_backup=old or bool(problems)
    )


def export_commands(catalog: Catalog, path: Path) -> None:
    data = {
        "schema": COMMANDS_SCHEMA,
        "version": COMMANDS_VERSION,
        "commands": [_command_data(c) for c in catalog],
    }
    try:
        write_atomically(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except OSError as e:
        raise ProjectError(f"{path} could not be saved: {e}") from e


def import_commands(path: Path) -> tuple[list[Command], list[str]]:
    """Commands of an export or of a whole project, and what was wrong with the others."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path} could not be read: {e}") from e
    if not isinstance(data, dict) or data.get("schema") not in (COMMANDS_SCHEMA, SCHEMA):
        raise ProjectError(f"{path} contains no termy commands")
    problems: list[str] = []
    return list(_catalog(_Reader(data, "", problems))), problems


# ---------------------------------------------------------------------- migration


def _without_sessions(data: dict[str, Any]) -> dict[str, Any]:
    """Version 1 had several sessions per project. The active one becomes part of the project.

    The others are only left in the backup. Nothing is validated here; that follows.
    """
    data = dict(data)
    sessions = data.pop("sessions", [])
    active = data.pop("default_session", "")
    sessions = [s for s in sessions if isinstance(s, dict)] if isinstance(sessions, list) else []
    if not sessions:
        return data
    session = dict(next((s for s in sessions if s.get("id") == active), sessions[0]))
    session.pop("name", None)
    own, common = session.pop("commands", []), data.get("commands", [])
    if isinstance(own, list) and isinstance(common, list):
        used = set().union(*map(_names, own))
        data["commands"] = [c for c in common if not _names(c) & used] + own
    overrides = session.pop("terminal", {})
    if isinstance(overrides, dict) and isinstance(data.get("terminal", {}), dict):
        data["terminal"] = data.get("terminal", {}) | overrides
    # The id of the session is taken over, too: the history is stored under it.
    return data | session


def _names(command: Any) -> set[str]:
    values = [command.get("command"), command.get("alias")] if isinstance(command, dict) else []
    return {v for v in values if isinstance(v, str) and v}


def _with_old_defaults(data: dict[str, Any]) -> dict[str, Any]:
    """The defaults up to version 2 were TCP, 500 kbit/s and CRLF."""
    can = data.get("can", {})
    if isinstance(can, dict):
        data = data | {"can": {"bitrate": 500_000} | can}
    return {"transport": "tcp", "line_ending": "CRLF"} | data


# Version -> function that turns the data of this version into the next one.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {
    1: _without_sessions,
    2: _with_old_defaults,
}


# ---------------------------------------------------------------------- reading


_COMMAND_FIELDS = ("command", "alias", "description", "category", "shortcut")


class _Reader:
    """Takes the known fields out of an object; what is left over is unknown and kept."""

    def __init__(self, data: dict[str, Any], path: str, problems: list[str]) -> None:
        self.rest = dict(data)
        self._path = path
        self._problems = problems

    def problem(self, key: str, text: str) -> None:
        self._problems.append(f"{self._path}{key}: {text}")

    @property
    def problem_count(self) -> int:
        return len(self._problems)

    def get(self, key: str, default: T, valid: Callable[[Any], bool] = lambda _: True) -> T:
        """A value of the default's type."""
        if key not in self.rest:
            return default
        value = self.rest.pop(key)
        # bool is an int in Python, but not in a project file
        if type(value) is not type(default) or not valid(value):
            self.problem(key, f"{json.dumps(value)} is not valid")
            return default
        return value

    def object(self, key: str) -> _Reader:
        return _Reader(self.get(key, {}), f"{self._path}{key}.", self._problems)

    def objects(self, key: str) -> list[_Reader]:
        result = []
        for i, item in enumerate(self.get(key, [])):
            if isinstance(item, dict):
                result.append(_Reader(item, f"{self._path}{key}[{i}].", self._problems))
            else:
                self.problem(f"{key}[{i}]", "is not an object")
        return result


def _project(r: _Reader, default_name: str) -> Project:
    r.rest.pop("schema")
    r.rest.pop("version", None)
    project = Project(
        name=r.get("name", default_name),
        id=r.get("id", str(uuid.uuid4()), _filled),
        description=r.get("description", ""),
        terminal=_terminal(r.object("terminal")),
        transport=r.get("transport", "can", _filled),
        tcp=_tcp(r.object("tcp")),
        can=_can(r.object("can")),
        line_ending=r.get("line_ending", "CR", lambda v: v in LINE_ENDINGS),
        local_echo=r.get("local_echo", False),
        snapshots=_snapshots(r.object("snapshots")),
        commands=_catalog(r),
        scripts=_scripts(r),
    )
    project.extra = r.rest
    return project


def _terminal(r: _Reader) -> TerminalConfig:
    valid: dict[str, Callable[[Any], bool]] = {
        "cols": lambda v: 1 <= v <= 1000,
        "rows": lambda v: 1 <= v <= 1000,
        "scrollback": lambda v: 0 <= v <= 1_000_000,
        "encoding": _is_encoding,
        "origin_mode": lambda v: True,
    }
    default = TerminalConfig()
    values = {key: r.get(key, getattr(default, key), check) for key, check in valid.items()}
    return TerminalConfig(**values, extra=r.rest)


def _catalog(r: _Reader) -> Catalog:
    catalog = Catalog()
    for c in r.objects("commands"):
        _add_command(catalog, c)
    return catalog


def _add_command(catalog: Catalog, r: _Reader) -> None:
    fields = [r.get(key, "") for key in _COMMAND_FIELDS]
    enabled = r.get("enabled", True)
    sends = r.get("shortcut_sends", False) if "shortcut_sends" in r.rest else None
    try:
        catalog.add(Command(*fields, extra=r.rest, enabled=enabled, shortcut_sends=sends))
    except ValueError as e:
        r.problem("command", str(e))


def _scripts(r: _Reader) -> list[Script]:
    """A script with an invalid step is left out as a whole: a part of a sequence could do harm."""
    scripts: list[Script] = []
    for s in r.objects("scripts"):
        before = s.problem_count
        steps = []
        for step in s.objects("steps"):
            command = step.get("command", "")
            wait_ms = step.get("wait_ms", 0)
            try:
                steps.append(Step(command, wait_ms, extra=step.rest))
            except ValueError as e:
                step.problem("command", str(e))
        name, repeat = s.get("name", ""), s.get("repeat", 1)
        if s.problem_count != before:
            continue
        try:
            if any(other.name == name for other in scripts):
                raise ValueError(f"the script {name!r} exists twice")
            scripts.append(Script(name, tuple(steps), repeat, extra=s.rest))
        except ValueError as e:
            s.problem("name", str(e))
    return scripts


def _snapshots(r: _Reader) -> SnapshotConfig:
    return SnapshotConfig(
        on_clear=r.get("on_clear", True),
        idle_ms=r.get("idle_ms", 1000, lambda v: 0 <= v <= 3_600_000),
        marker=r.get("marker", "", _is_marker),
        in_sidebar=r.get("in_sidebar", True),
        extra=r.rest,
    )


def _is_marker(text: str) -> bool:
    try:
        parse_marker(text)
    except ValueError:
        return False
    return True


def _tcp(r: _Reader) -> TcpConfig:
    return TcpConfig(
        host=r.get("host", "127.0.0.1", _filled),
        port=r.get("port", 2323, lambda v: 1 <= v <= 65535),
        timeout_ms=r.get("timeout_ms", 5000, lambda v: v >= 1),
        auto_reconnect=r.get("auto_reconnect", False),
        rx_buffer=r.get("rx_buffer", 65536, lambda v: v >= 1),
        extra=r.rest,
    )


def _can(r: _Reader) -> CanConfig:
    fields: dict[str, Any] = {
        "net": r.get("net", ""),
        "channel": r.get("channel", ""),
        "device_id": r.get("device_id", -1, lambda v: v >= 0),
        "bitrate": r.get("bitrate", 250_000, lambda v: v > 0),
    }
    if fields["device_id"] < 0:
        fields["device_id"] = None
    for name, default in (("tx", "0x600"), ("rx", "0x601")):
        fields[f"{name}_extended"] = extended = r.get(f"{name}_extended", False)
        limit = 0x1FFFFFFF if extended else 0x7FF
        text = r.get(f"{name}_id", default, lambda v, limit=limit: _is_can_id(v, limit))
        fields[f"{name}_id"] = int(text, 16)
    return CanConfig(**fields, extra=r.rest)


def _is_can_id(text: str, limit: int) -> bool:
    try:
        return 0 <= int(text, 16) <= limit
    except ValueError:
        return False


def _filled(value: str) -> bool:
    return bool(value.strip())


def _is_encoding(name: str) -> bool:
    try:
        codecs.getincrementaldecoder(name)
    except (LookupError, ValueError):
        return False
    return True


# ---------------------------------------------------------------------- writing


def to_data(p: Project) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "version": VERSION,
        "id": p.id,
        "name": p.name,
        **({"description": p.description} if p.description else {}),
        "terminal": _without_extra(p.terminal),
        "transport": p.transport,
        "tcp": _without_extra(p.tcp),
        "can": _can_data(p.can),
        "line_ending": p.line_ending,
        **({"local_echo": True} if p.local_echo else {}),
        **({"snapshots": _snapshots_data(p.snapshots)} if p.snapshots != SnapshotConfig() else {}),
        "commands": [_command_data(c) for c in p.commands],
        **({"scripts": [_script_data(s) for s in p.scripts]} if p.scripts else {}),
        **p.extra,
    }


def _can_data(c: CanConfig) -> dict[str, Any]:
    data = _without_extra(c) | {"tx_id": f"0x{c.tx_id:X}", "rx_id": f"0x{c.rx_id:X}"}
    if not c.net:  # so that older versions see nothing new
        del data["net"]
    if c.device_id is None:
        del data["device_id"]
    return data


def _script_data(s: Script) -> dict[str, Any]:
    steps = [{"command": t.command, "wait_ms": t.wait_ms} | t.extra for t in s.steps]
    return {"name": s.name, "repeat": s.repeat, "steps": steps} | s.extra


def _command_data(c: Command) -> dict[str, Any]:
    fields = {k: getattr(c, k) for k in _COMMAND_FIELDS}
    # Written only when they differ from the default, so that older versions see nothing new.
    flags = {
        **({"enabled": False} if not c.enabled else {}),
        **({"shortcut_sends": c.shortcut_sends} if c.shortcut_sends is not None else {}),
    }
    return {k: v for k, v in fields.items() if v} | flags | c.extra


def _without_extra(config: TerminalConfig | TcpConfig | CanConfig | SnapshotConfig) -> dict[str, Any]:
    data = dict(vars(config))
    return data | data.pop("extra")


def _snapshots_data(config: SnapshotConfig) -> dict[str, Any]:
    """`in_sidebar` only when it is off, so files stay as older termy wrote them."""
    data = _without_extra(config)
    if config.in_sidebar:
        del data["in_sidebar"]
    return data
