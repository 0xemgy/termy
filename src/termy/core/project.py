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

SCHEMA = "termy-project"
VERSION = 1
LINE_ENDINGS = {"None": "", "CR": "\r", "LF": "\n", "CRLF": "\r\n"}

# Version -> function that turns the data of this version into the next one.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}

T = TypeVar("T")


class ProjectError(Exception):
    """The file can't be used at all."""


@dataclass(frozen=True)
class TerminalConfig:
    cols: int = 80
    rows: int = 23
    scrollback: int = 2000
    encoding: str = "utf-8"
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
    bitrate: int = 500_000
    tx_id: int = 0x600
    tx_extended: bool = False
    rx_id: int = 0x601
    rx_extended: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, can_id, extended in (
            ("TX", self.tx_id, self.tx_extended),
            ("RX", self.rx_id, self.rx_extended),
        ):
            if not 0 <= can_id <= (0x1FFFFFFF if extended else 0x7FF):
                kind = "extended" if extended else "standard"
                raise ValueError(f"{name} identifier 0x{can_id:X} is not a valid {kind} identifier")


@dataclass
class Session:
    name: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    transport: str = "tcp"
    tcp: TcpConfig = field(default_factory=lambda: TcpConfig("127.0.0.1", 2323))
    can: CanConfig = field(default_factory=CanConfig)
    line_ending: str = "CRLF"
    commands: Catalog = field(default_factory=Catalog)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Project:
    name: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    description: str = ""
    terminal: TerminalConfig = field(default_factory=TerminalConfig)
    commands: Catalog = field(default_factory=Catalog)
    sessions: list[Session] = field(default_factory=lambda: [Session("Default")])
    default_session: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def active_session(self) -> Session:
        return next((s for s in self.sessions if s.id == self.default_session), self.sessions[0])

    @property
    def catalog(self) -> Catalog:
        """Commands of the project and of the active session."""
        return self.commands.overridden_by(self.active_session.commands)


@dataclass
class ProjectFile:
    """A project with its file. `problems` name the fields that were invalid and got their default."""

    path: Path
    project: Project
    problems: list[str] = field(default_factory=list)
    read_only: bool = False
    keep_backup: bool = False  # the file differs from what would be written: save it as .bak first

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


# ---------------------------------------------------------------------- reading


class _Reader:
    """Takes the known fields out of an object; what is left over is unknown and kept."""

    def __init__(self, data: dict[str, Any], path: str, problems: list[str]) -> None:
        self.rest = dict(data)
        self._path = path
        self._problems = problems

    def problem(self, key: str, text: str) -> None:
        self._problems.append(f"{self._path}{key}: {text}")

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
        commands=_catalog(r),
        default_session=r.get("default_session", ""),
    )
    sessions = [_session(s) for s in r.objects("sessions")]
    ids = [s.id for s in sessions]
    if len(set(ids)) != len(ids):
        r.problem("sessions", "two sessions have the same id")
    if project.default_session and project.default_session not in ids:
        r.problem("default_session", "there is no such session")
    project.sessions = sessions or project.sessions
    project.extra = r.rest
    return project


def _terminal(r: _Reader) -> TerminalConfig:
    return TerminalConfig(
        cols=r.get("cols", 80, lambda v: 1 <= v <= 1000),
        rows=r.get("rows", 23, lambda v: 1 <= v <= 1000),
        scrollback=r.get("scrollback", 2000, lambda v: 0 <= v <= 1_000_000),
        encoding=r.get("encoding", "utf-8", _is_encoding),
        extra=r.rest,
    )


def _catalog(r: _Reader) -> Catalog:
    catalog = Catalog()
    for c in r.objects("commands"):
        _add_command(catalog, c)
    return catalog


def _add_command(catalog: Catalog, r: _Reader) -> None:
    fields = [r.get(key, "") for key in ("command", "alias", "description", "category")]
    try:
        catalog.add(Command(*fields, extra=r.rest))
    except ValueError as e:
        r.problem("command", str(e))


def _session(r: _Reader) -> Session:
    session = Session(
        name=r.get("name", "Session"),
        id=r.get("id", str(uuid.uuid4()), _filled),
        transport=r.get("transport", "tcp", _filled),
        line_ending=r.get("line_ending", "CRLF", lambda v: v in LINE_ENDINGS),
        commands=_catalog(r),
    )
    if "tcp" in r.rest:
        session.tcp = _tcp(r.object("tcp"))
    if "can" in r.rest:
        session.can = _can(r.object("can"))
    session.extra = r.rest
    return session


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
        "channel": r.get("channel", ""),
        "device_id": r.get("device_id", -1, lambda v: v >= 0),
        "bitrate": r.get("bitrate", 500_000, lambda v: v > 0),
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
        "commands": [_command_data(c) for c in p.commands],
        "sessions": [_session_data(s) for s in p.sessions],
        **({"default_session": p.default_session} if p.default_session else {}),
        **p.extra,
    }


def _session_data(s: Session) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "transport": s.transport,
        "tcp": _without_extra(s.tcp),
        **({"can": _can_data(s.can)} if s.can != CanConfig() else {}),
        "line_ending": s.line_ending,
        **({"commands": [_command_data(c) for c in s.commands]} if len(s.commands) else {}),
        **s.extra,
    }


def _can_data(c: CanConfig) -> dict[str, Any]:
    data = _without_extra(c) | {"tx_id": f"0x{c.tx_id:X}", "rx_id": f"0x{c.rx_id:X}"}
    if c.device_id is None:
        del data["device_id"]
    return data


def _command_data(c: Command) -> dict[str, Any]:
    fields = {"command": c.command, "alias": c.alias, "description": c.description, "category": c.category}
    return {k: v for k, v in fields.items() if v} | c.extra


def _without_extra(config: TerminalConfig | TcpConfig | CanConfig) -> dict[str, Any]:
    data = dict(vars(config))
    return data | data.pop("extra")
