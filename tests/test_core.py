"""Commands, completion, history and project file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from termy.core import history as history_module
from termy.core import project as project_module
from termy.core.commands import Catalog, Command, resolve
from termy.core.completion import suggest
from termy.core.files import home
from termy.core.history import History
from termy.core.project import Project, ProjectError, ProjectFile, Session, TcpConfig, load, to_data

CATALOG = Catalog(
    [
        Command("motor start", "start", "Start the motor"),
        Command("get status", "status"),
        Command("motor stop", "stop"),
        Command("version"),
        Command("digital_in set <name> <value>", "di"),
        Command("page <page number>", "p"),
    ]
)

# ---------------------------------------------------------------------- commands


@pytest.mark.parametrize(
    ("line", "want"),
    [
        ("start", "motor start"),
        ("version", "version"),
        ("di enable 1", "digital_in set enable 1"),
        ("p 3", "page 3"),
        # a device command that only begins with an alias stays as it is
        ("start bootloader", "start bootloader"),
        ("di enable", "di enable"),
        ("di a b c", "di a b c"),
        ("Start", "Start"),
        ("anything else", "anything else"),
        ("  spaces  stay ", "  spaces  stay "),
        ("a < b > c", "a < b > c"),
        ("", ""),
    ],
)
def test_resolving(line: str, want: str) -> None:
    assert resolve(line, CATALOG) == want


@pytest.mark.parametrize("line", ["di", "digital_in set <name> 1", "page <page number>"])
def test_unfilled_placeholders_are_refused(line: str) -> None:
    with pytest.raises(ValueError, match="Fill in <"):
        resolve(line, CATALOG)


def test_a_real_command_wins_over_an_alias_of_the_same_name() -> None:
    catalog = Catalog([Command("motor start", "start"), Command("start")])
    assert resolve("start", catalog) == "start"


def test_arguments_are_inserted_literally() -> None:
    assert resolve(r"di \1 \g<0", Catalog([Command("set <a> <b>", "di")])) == r"set \1 \g<0"


def test_display_name() -> None:
    assert Command("motor start", "start").name == "start"
    assert Command("version").name == "version"


@pytest.mark.parametrize(
    ("command", "alias"), [("", ""), ("  ", ""), ("a\nb", ""), ("a\r", ""), ("a", "two words")]
)
def test_invalid_commands(command: str, alias: str) -> None:
    with pytest.raises(ValueError):
        Command(command, alias)


def test_duplicates_are_refused() -> None:
    catalog = Catalog([Command("a", "x")])
    for command in (Command("a"), Command("b", "x")):
        with pytest.raises(ValueError):
            catalog.add(command)
    assert len(catalog) == 1


def test_session_commands_override() -> None:
    project = Catalog([Command("a", "x"), Command("b", "y"), Command("c")])
    session = Catalog([Command("other", "x"), Command("c", "z")])
    merged = project.overridden_by(session)
    assert [(c.command, c.alias) for c in merged] == [("b", "y"), ("other", "x"), ("c", "z")]


# ---------------------------------------------------------------------- completion


def names(typed: str, history: list[str] | None = None) -> list[str]:
    return [s.name for s in suggest(typed, CATALOG, history or [])]


def test_suggestions_match_aliases_and_commands() -> None:
    assert names("sta") == ["start", "status"]
    assert names("st") == ["start", "status", "stop"]
    assert names("motor") == ["start", "stop"]
    assert names("STAT") == ["status"]
    assert names("zzz") == []
    assert names("") == []


def test_better_matches_come_first() -> None:
    catalog = Catalog([Command("xstay"), Command("get status"), Command("start")])
    assert [s.text for s in suggest("sta", catalog)] == ["start", "get status", "xstay"]


def test_a_suggestion_inserts_the_actual_command() -> None:
    assert suggest("start", CATALOG)[0].text == "motor start"


def test_history_follows_the_catalog_without_repetitions() -> None:
    assert names("st", ["start bootloader", "motor start", "start bootloader"]) == [
        "start",
        "status",
        "stop",
        "start bootloader",
    ]


def test_what_is_typed_already_is_not_suggested() -> None:
    assert names("version") == []


# ---------------------------------------------------------------------- history


def test_navigation_restores_the_unfinished_input() -> None:
    history = History()
    for command in ("a", "b"):
        history.add(command)
    assert [history.previous("unfin"), history.previous("b"), history.previous("a")] == ["b", "a", None]
    assert [history.next(), history.next(), history.next()] == ["b", "unfin", None]


def test_navigation_starts_over_after_sending_or_editing() -> None:
    history = History()
    history.add("a")
    history.add("b")
    history.previous("")
    history.previous("")
    history.leave()
    assert history.previous("x") == "b"
    history.add("c")
    assert history.previous("") == "c"


def test_empty_and_repeated_commands_are_not_stored() -> None:
    history = History()
    for command in ("a", "a", "", "  ", "b", "a"):
        history.add(command)
    assert history.entries == ["a", "b", "a"]


def test_search_is_newest_first_without_repetitions() -> None:
    history = History()
    for command in ("motor start", "version", "motor stop", "motor start"):
        history.add(command)
    assert history.search("MOTOR") == ["motor start", "motor stop"]
    assert history.search("") == ["motor start", "motor stop", "version"]


def test_history_is_persistent_and_limited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history_module, "LIMIT", 3)
    path = tmp_path / "new" / "h.json"
    history = History(path)
    for command in ("1", "2", "ä", "4"):
        history.add(command)
    assert History(path).entries == ["2", "ä", "4"]


@pytest.mark.parametrize("content", ["", "{", "{}", '["a", 5]'])
def test_broken_history_file(tmp_path: Path, content: str) -> None:
    path = tmp_path / "h.json"
    path.write_text(content)
    assert History(path).entries == (["a"] if "a" in content else [])


# ---------------------------------------------------------------------- project

FULL: dict[str, Any] = {
    "schema": "termy-project",
    "version": 1,
    "id": "p1",
    "name": "Motor ECU",
    "description": "Bench",
    "terminal": {"cols": 100, "rows": 30, "scrollback": 10, "encoding": "latin-1", "font": "Consolas"},
    "commands": [
        {"command": "motor start", "alias": "start", "category": "Motor", "shortcut": "F9"},
        {"command": "digital_in set <name> <value>"},
    ],
    "sessions": [
        {
            "id": "s1",
            "name": "Bench",
            "transport": "can",
            "tcp": {
                "host": "ecu",
                "port": 23,
                "timeout_ms": 5000,
                "auto_reconnect": True,
                "rx_buffer": 65536,
                "x": 1,
            },
            "line_ending": "CR",
            "commands": [{"command": "only here"}],
            "can": {
                "channel": "PCAN_USBBUS1",
                "device_id": 1,
                "bitrate": 250000,
                "tx_id": "0x18DA10F1",
                "tx_extended": True,
                "rx_id": "0x7FF",
                "rx_extended": False,
                "framing": "raw",
            },
        }
    ],
    "default_session": "s1",
    "future": {"a": [1]},
}


def write(path: Path, data: object) -> Path:
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_everything_survives_loading_and_saving(tmp_path: Path) -> None:
    file = load(write(tmp_path / "a.termy", FULL))
    assert file.problems == []
    assert file.project.active_session.tcp.host == "ecu"
    assert file.project.active_session.can.tx_id == 0x18DA10F1
    assert [c.command for c in file.project.catalog] == [
        "motor start",
        "digital_in set <name> <value>",
        "only here",
    ]
    file.save()
    assert json.loads(file.path.read_text(encoding="utf-8")) == FULL
    assert not (tmp_path / "a.termy.bak").exists()


def test_missing_fields_get_defaults(tmp_path: Path) -> None:
    file = load(write(tmp_path / "bench.termy", {"schema": "termy-project", "version": 1}))
    p = file.project
    assert file.problems == []
    assert (p.name, p.terminal.cols, p.terminal.rows) == ("bench", 80, 23)
    assert p.active_session.line_ending == "CRLF"


def test_invalid_values_are_named_and_the_original_is_backed_up(tmp_path: Path) -> None:
    bad = {
        "schema": "termy-project",
        "version": 1,
        "terminal": {"cols": "80", "rows": 0, "scrollback": True, "encoding": "klingon"},
        "commands": [{"alias": "x"}, 5, {"command": "a"}, {"command": "a"}],
        "sessions": [{"id": "s", "line_ending": "LFCR", "tcp": {"port": 70000, "host": ""}}, {"id": "s"}],
        "default_session": "nope",
    }
    path = write(tmp_path / "a.termy", bad)
    file = load(path)
    assert [p.split(":")[0] for p in file.problems] == [
        "terminal.cols",
        "terminal.rows",
        "terminal.scrollback",
        "terminal.encoding",
        "commands[1]",
        "commands[0].command",
        "commands[3].command",
        "sessions[0].line_ending",
        "sessions[0].tcp.host",
        "sessions[0].tcp.port",
        "sessions",
        "default_session",
    ]
    assert file.project.terminal == project_module.TerminalConfig()
    file.save()
    assert json.loads((tmp_path / "a.termy.bak").read_text()) == bad
    assert load(path).problems == [
        "sessions: two sessions have the same id",
        "default_session: there is no such session",
    ]


@pytest.mark.parametrize(
    "content",
    ["", "{", "[]", "{}", '{"schema": "other", "version": 1}', '{"schema": "termy-project", "version": "1"}'],
)
def test_unusable_files(tmp_path: Path, content: str) -> None:
    with pytest.raises(ProjectError):
        load(write(tmp_path / "a.termy", content))


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ProjectError):
        load(tmp_path / "none.termy")


def test_newer_version_is_read_only(tmp_path: Path) -> None:
    path = write(tmp_path / "a.termy", {**FULL, "version": 2})
    file = load(path)
    assert file.read_only
    before = path.read_bytes()
    with pytest.raises(ProjectError):
        file.save()
    assert path.read_bytes() == before


def test_migration_with_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_module, "VERSION", 3)
    monkeypatch.setitem(project_module.MIGRATIONS, 1, lambda d: {**d, "name": d["name"] + "!"})
    monkeypatch.setitem(project_module.MIGRATIONS, 2, lambda d: {**d, "name": d["name"] + "?"})
    path = write(tmp_path / "a.termy", FULL)
    file = load(path)
    assert file.project.name == "Motor ECU!?"
    file.save()
    assert json.loads((tmp_path / "a.termy.bak").read_text(encoding="utf-8")) == FULL
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 3


def test_new_project_can_be_saved_and_loaded(tmp_path: Path) -> None:
    project = Project("New")
    project.commands.add(Command("version"))
    project.sessions = [Session("One", tcp=TcpConfig("ecu", 7))]
    file = ProjectFile(tmp_path / "sub" / "new.termy", project)
    file.save()
    assert to_data(load(file.path).project) == to_data(project)


def test_saving_errors_are_reported(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("")
    with pytest.raises(ProjectError, match="could not be saved"):
        ProjectFile(tmp_path / "file" / "a.termy", Project("x")).save()


def test_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERMY_HOME", "somewhere")
    assert home() == Path("somewhere")
    monkeypatch.delenv("TERMY_HOME")
    monkeypatch.setenv("LOCALAPPDATA", "local")
    assert home() == Path("local") / "termy"


def test_invalid_can_settings_are_named(tmp_path: Path) -> None:
    can = {"tx_id": "0x800", "rx_id": "xyz", "bitrate": 0, "device_id": -5, "rx_extended": 1}
    data = {"schema": "termy-project", "version": 1, "sessions": [{"id": "s", "can": can}]}
    file = load(write(tmp_path / "a.termy", data))
    assert sorted(p.split(":")[0].rsplit(".", 1)[1] for p in file.problems) == [
        "bitrate",
        "device_id",
        "rx_extended",
        "rx_id",
        "tx_id",
    ]
    assert file.project.active_session.can == project_module.CanConfig()


@pytest.mark.parametrize(("tx_id", "extended"), [(0x800, False), (0x20000000, True), (-1, False)])
def test_invalid_identifiers(tx_id: int, extended: bool) -> None:
    with pytest.raises(ValueError, match="TX identifier"):
        project_module.CanConfig(tx_id=tx_id, tx_extended=extended)
