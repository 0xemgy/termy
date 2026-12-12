"""Commands, completion, history and project file."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from termy.core import history as history_module
from termy.core import project as project_module
from termy.core.commands import Catalog, Command, resolve
from termy.core.completion import suggest
from termy.core.files import home
from termy.core.history import Entry, History
from termy.core.project import CanConfig, Project, ProjectError, ProjectFile, TcpConfig, load, to_data

CATALOG = Catalog(
    [
        Command("motor start", "start"),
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


# Newest last, as the history stores them.
SENT = [
    "dio set led_status 1",
    "dio set led_error 0",
    "dio set fan_enable true",
    "can filter 250000",
    "can filter 500000",
]


def words(typed: str, sent: list[str] = SENT, catalog: Catalog | None = None) -> list[tuple[str, str]]:
    found = suggest(typed, catalog or Catalog(), list(reversed(sent)))
    return [(s.name, s.text) for s in found if s.word]


def test_argument_names_are_learned_from_the_history() -> None:
    assert words("dio set l") == [
        ("led_error", "dio set led_error "),
        ("led_status", "dio set led_status "),
    ], "newest first; only words that start with what is typed"


def test_values_belong_to_their_command_and_field() -> None:
    assert words("dio set led_status ") == [("1", "dio set led_status 1")]
    assert words("dio set led_error ") == [("0", "dio set led_error 0")]
    assert [n for n, _ in words("can filter ")] == ["500000", "250000"]


def test_a_complete_word_offers_what_followed_it() -> None:
    assert [t for _, t in words("can filter")] == ["can filter 500000", "can filter 250000"]


def test_case_is_ignored_but_the_learned_word_is_inserted() -> None:
    assert words("DIO SET LED_S") == [("led_status", "DIO SET led_status ")]


def test_nothing_is_invented() -> None:
    assert words("dio get l") == []
    assert words("dio set x") == []
    assert words("dio set led_status 1 ") == [], "nothing ever followed"
    assert words("dio set l", sent=[]) == []


def test_different_numbers_of_arguments_and_no_trailing_space_at_the_end() -> None:
    sent = ["io read 3", "io read 3 raw", "io reset"]
    assert words("io re", sent) == [("reset", "io reset"), ("read", "io read ")]
    assert words("io read 3", sent) == [("raw", "io read 3 raw")]


def test_repetitions_count_once_and_the_newest_first() -> None:
    sent = ["x mode a", "x mode b", "x mode a"]
    assert [n for n, _ in words("x mode ", sent)] == ["a", "b"]


def test_catalog_commands_teach_words_but_not_placeholders() -> None:
    catalog = Catalog([Command("pump on fast"), Command("pump <speed>")])
    assert words("pump ", [], catalog) == [("on", "pump on ")]


def test_text_after_the_cursor_stays() -> None:
    found = suggest("dio set l 1", Catalog(), list(reversed(SENT)), cursor=len("dio set l"))
    assert [(s.text, s.cursor) for s in found] == [
        ("dio set led_error 1", len("dio set led_error")),
        ("dio set led_status 1", len("dio set led_status")),
    ]


def test_without_a_word_whole_commands_are_suggested_as_before() -> None:
    assert [s.text for s in suggest("set led", Catalog(), list(reversed(SENT)))] == [
        "dio set led_error 0",
        "dio set led_status 1",
    ]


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


def test_every_sent_command_is_stored_but_no_empty_one() -> None:
    history = History()
    for command in ("a", "a", "", "  ", "b", "a"):
        history.add(command)
    assert history.commands == ["a", "a", "b", "a"]


def test_repetitions_are_one_step_of_the_navigation() -> None:
    history = History()
    for command in ("a", "a", "b", "b", "b"):
        history.add(command)
    assert [history.previous("unfin"), history.previous("b"), history.previous("a")] == ["b", "a", None]
    assert [history.next(), history.next(), history.next()] == ["b", "unfin", None]


def test_times_are_stored_and_older_histories_have_none(tmp_path: Path) -> None:
    path = tmp_path / "h.json"
    path.write_text('["old", {"command": "odd", "time": 5}, {"time": "2026-12-02T10:00:00+00:00"}]')
    history = History(path)
    assert history.entries == [Entry("old"), Entry("odd")]
    before = datetime.now().astimezone().replace(microsecond=0)
    history.add("new")
    old, odd, new = History(path).entries
    assert (old, odd, new.command) == (Entry("old"), Entry("odd"), "new")
    assert new.time is not None and before <= new.time <= datetime.now().astimezone()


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
    assert History(path).commands == ["2", "ä", "4"]


@pytest.mark.parametrize("content", ["", "{", "{}", '["a", 5]'])
def test_broken_history_file(tmp_path: Path, content: str) -> None:
    path = tmp_path / "h.json"
    path.write_text(content)
    assert History(path).commands == (["a"] if "a" in content else [])


# ---------------------------------------------------------------------- project

CAN: dict[str, Any] = {
    "channel": "PCAN_USBBUS1",
    "device_id": 1,
    "bitrate": 250000,
    "tx_id": "0x18DA10F1",
    "tx_extended": True,
    "rx_id": "0x7FF",
    "rx_extended": False,
    "framing": "raw",
}
TCP: dict[str, Any] = {
    "host": "ecu",
    "port": 23,
    "timeout_ms": 5000,
    "auto_reconnect": True,
    "x": 1,
}
FULL: dict[str, Any] = {
    "schema": "termy-project",
    "version": 3,
    "id": "p1",
    "name": "Motor ECU",
    "description": "Bench",
    "terminal": {
        "cols": 100,
        "rows": 30,
        "scrollback": 10,
        "encoding": "latin-1",
        "font": "Consolas",
    },
    "transport": "can",
    "tcp": TCP,
    "can": CAN,
    "line_ending": "CR",
    "local_echo": True,
    "snapshots": {"on_clear": False, "idle_ms": 250, "marker": "\\x1b[6n", "x": 1},
    "commands": [
        {"command": "motor start", "alias": "start", "category": "Motor"},
        {"command": "digital_in set <name> <value>"},
    ],
    "future": {"a": [1]},
}


def write(path: Path, data: object) -> Path:
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_everything_survives_loading_and_saving(tmp_path: Path) -> None:
    file = load(write(tmp_path / "a.termy", FULL))
    assert file.problems == []
    assert file.project.tcp.host == "ecu"
    assert file.project.can.tx_id == 0x18DA10F1
    assert [c.command for c in file.project.commands] == ["motor start", "digital_in set <name> <value>"]
    file.save()
    assert json.loads(file.path.read_text(encoding="utf-8")) == FULL
    assert not (tmp_path / "a.termy.bak").exists()


def test_settings_of_older_versions_are_dropped(tmp_path: Path) -> None:
    data = FULL | {
        "terminal": FULL["terminal"] | {"origin_mode": True},
        "tcp": FULL["tcp"] | {"rx_buffer": 1000},
        "snapshots": FULL["snapshots"] | {"in_sidebar": False},
        "commands": [
            c | {"shortcut": "F9", "enabled": False, "shortcut_sends": True} for c in FULL["commands"]
        ],
    }
    file = load(write(tmp_path / "a.termy", data))
    assert file.problems == []
    file.save()
    assert json.loads(file.path.read_text(encoding="utf-8")) == FULL


def test_the_history_knows_the_script(tmp_path: Path) -> None:
    history = History(tmp_path / "h.json")
    history.add("typed")
    history.add("start", "Warm-up")
    assert [(e.command, e.script) for e in History(tmp_path / "h.json").entries] == [
        ("typed", ""),
        ("start", "Warm-up"),
    ]


def test_missing_fields_get_defaults(tmp_path: Path) -> None:
    file = load(write(tmp_path / "bench.termy", {"schema": "termy-project", "version": 3}))
    p = file.project
    assert file.problems == []
    assert (p.name, p.terminal.cols, p.terminal.rows) == ("bench", 80, 23)
    assert (p.transport, p.can.bitrate, p.line_ending, p.local_echo) == ("can", 250_000, "CR", False)


def test_what_a_key_does_is_written_only_when_it_does_not_send(tmp_path: Path) -> None:
    file = ProjectFile(tmp_path / "a.termy", Project("A"))
    file.project.commands = Catalog([Command("sends"), Command("loads", key_sends=False)])
    file.save()
    data = json.loads(file.path.read_text(encoding="utf-8"))
    assert data["commands"] == [{"command": "sends"}, {"command": "loads", "shortcut_sends": False}]
    assert [c.key_sends for c in load(file.path).project.commands] == [True, False]


def test_the_first_twelve_commands_have_a_key() -> None:
    catalog = Catalog(Command(f"c{i}") for i in range(14))
    assert [key for key, _ in catalog.keys] == [f"F{i}" for i in range(1, 13)]


def test_only_the_commands_of_scripts_can_be_cleared(tmp_path: Path) -> None:
    history = History(tmp_path / "h.json")
    history.add("typed")
    history.add("start", "Warm-up")
    history.clear(scripts_only=True)
    assert history.commands == History(tmp_path / "h.json").commands == ["typed"]
    history.clear()
    assert History(tmp_path / "h.json").commands == []


def test_invalid_command_flags_are_named(tmp_path: Path) -> None:
    data = {"schema": "termy-project", "version": 3, "commands": [{"command": "a", "shortcut_sends": "no"}]}
    file = load(write(tmp_path / "a.termy", data))
    assert file.problems == ['commands[0].shortcut_sends: "no" is not valid']
    assert next(iter(file.project.commands)).key_sends


def test_the_can_settings_as_loaded_stay_when_saving(tmp_path: Path) -> None:
    file = ProjectFile(tmp_path / "p.termy", Project("p"))
    assert file.loaded_can == CanConfig()
    file.save()
    loaded = load(file.path)
    loaded.project.can = CanConfig(tx_id=0x123)
    loaded.save()
    assert loaded.loaded_can == CanConfig(), "saving doesn't change it"
    assert load(file.path).loaded_can == CanConfig(tx_id=0x123)


def test_invalid_values_are_named_and_the_original_is_backed_up(tmp_path: Path) -> None:
    bad = {
        "schema": "termy-project",
        "version": 3,
        "terminal": {"cols": "80", "rows": 0, "scrollback": True, "encoding": "klingon"},
        "commands": [{"alias": "x"}, 5, {"command": "a"}, {"command": "a"}],
        "line_ending": "LFCR",
        "tcp": {"port": 70000, "host": ""},
    }
    path = write(tmp_path / "a.termy", bad)
    file = load(path)
    assert sorted(p.split(":")[0] for p in file.problems) == [
        "commands[0].command",
        "commands[1]",
        "commands[3].command",
        "line_ending",
        "tcp.host",
        "tcp.port",
        "terminal.cols",
        "terminal.encoding",
        "terminal.rows",
        "terminal.scrollback",
    ]
    assert file.project.terminal == project_module.TerminalConfig()
    file.save()
    assert json.loads((tmp_path / "a.termy.bak").read_text()) == bad
    assert load(path).problems == []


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
    path = write(tmp_path / "a.termy", {**FULL, "version": 4})
    file = load(path)
    assert file.read_only
    before = path.read_bytes()
    with pytest.raises(ProjectError):
        file.save()
    assert path.read_bytes() == before


# Version 1 had sessions.
OLD: dict[str, Any] = {
    "schema": "termy-project",
    "version": 1,
    "id": "p1",
    "name": "Motor ECU",
    "description": "Bench",
    "terminal": {"cols": 100, "rows": 30, "scrollback": 10, "encoding": "latin-1", "font": "Consolas"},
    "commands": [
        {"command": "motor start", "alias": "start", "category": "Motor"},
        {"command": "version"},
        {"command": "motor halt", "alias": "stop"},
    ],
    "sessions": [
        {"id": "s0", "name": "Other", "commands": [{"command": "lost"}], "line_ending": "LF"},
        {
            "id": "s1",
            "name": "Bench",
            "transport": "can",
            "tcp": TCP,
            "can": CAN,
            "line_ending": "CR",
            "local_echo": True,
            "terminal": {"rows": 40, "theme": "x"},
            "commands": [{"command": "motor stop", "alias": "stop"}, {"command": "version", "alias": "v"}],
        },
    ],
    "default_session": "s1",
    "future": {"a": [1]},
}


def test_the_active_session_of_version_1_becomes_part_of_the_project(tmp_path: Path) -> None:
    path = write(tmp_path / "a.termy", OLD)
    file = load(path)
    assert file.problems == []
    project = file.project
    assert (project.name, project.transport, project.line_ending, project.local_echo) == (
        "Motor ECU",
        "can",
        "CR",
        True,
    )
    assert (project.tcp.host, project.can.bitrate) == ("ecu", 250000)
    assert (project.terminal.cols, project.terminal.rows) == (100, 40)
    assert [(c.command, c.alias) for c in project.commands] == [
        ("motor start", "start"),
        ("motor stop", "stop"),
        ("version", "v"),
    ]
    assert project.id == "s1", "the history is stored under this id"
    file.save()
    assert json.loads((tmp_path / "a.termy.bak").read_text(encoding="utf-8")) == OLD, (
        "other sessions are there"
    )
    new = json.loads(path.read_text(encoding="utf-8"))
    assert new["version"] == 3
    assert "sessions" not in new and "default_session" not in new
    assert new["future"] == {"a": [1]}
    assert load(path).problems == []


@pytest.mark.parametrize(
    "sessions",
    [[], None, "x", [5], [{}], [{"commands": 5, "terminal": 5}], [{"commands": [{"alias": []}, 5]}]],
)
def test_migration_of_odd_files_never_fails(tmp_path: Path, sessions: object) -> None:
    data = {**OLD, "sessions": sessions, "default_session": ["x"]}
    file = load(write(tmp_path / "a.termy", data))
    assert file.project.name == "Motor ECU"
    assert file.project.commands.by_command("motor start")


@pytest.mark.parametrize(
    ("data", "transport", "bitrate"),
    [
        ({}, "tcp", 500_000),
        ({"transport": "can"}, "can", 500_000),
        ({"can": {"tx_id": "0x1"}}, "tcp", 500_000),
        ({"transport": "can", "can": {"bitrate": 125_000}}, "can", 125_000),
    ],
)
def test_old_files_keep_the_old_defaults(
    tmp_path: Path, data: dict[str, Any], transport: str, bitrate: int
) -> None:
    path = write(tmp_path / "a.termy", {"schema": "termy-project", "version": 2, **data})
    file = load(path)
    assert (file.project.transport, file.project.can.bitrate) == (transport, bitrate)
    assert file.project.line_ending == "CRLF"
    file.save()
    again = load(path).project
    assert (again.transport, again.can.bitrate) == (transport, bitrate)


def test_migrations_run_one_after_the_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_module, "VERSION", 4)
    monkeypatch.setitem(project_module.MIGRATIONS, 3, lambda d: {**d, "name": d["name"] + "!"})
    file = load(write(tmp_path / "a.termy", OLD))
    assert (file.project.name, file.project.line_ending) == ("Motor ECU!", "CR")


def test_new_project_can_be_saved_and_loaded(tmp_path: Path) -> None:
    project = Project("New")
    project.commands.add(Command("version"))
    project.tcp = TcpConfig("ecu", 7)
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
    data = {"schema": "termy-project", "version": 3, "can": can}
    file = load(write(tmp_path / "a.termy", data))
    assert sorted(p.split(":")[0].rsplit(".", 1)[1] for p in file.problems) == [
        "bitrate",
        "device_id",
        "rx_extended",
        "rx_id",
        "tx_id",
    ]
    assert file.project.can == project_module.CanConfig()


@pytest.mark.parametrize(("tx_id", "extended"), [(0x800, False), (0x20000000, True), (-1, False)])
def test_invalid_identifiers(tx_id: int, extended: bool) -> None:
    with pytest.raises(ValueError, match="TX identifier"):
        project_module.CanConfig(tx_id=tx_id, tx_extended=extended)


def test_commands_can_be_exported_and_imported(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    catalog = Catalog([Command("motor start", "start", {"Ä": 1}, False), Command("version")])
    project_module.export_commands(catalog, path)
    commands, problems = project_module.import_commands(path)
    assert (commands, problems) == (list(catalog), [])
    from_project, _ = project_module.import_commands(write(tmp_path / "a.termy", FULL))
    assert [c.command for c in from_project] == ["motor start", "digital_in set <name> <value>"]
    for content in ("{", "[]", '{"schema": "other"}'):
        with pytest.raises(ProjectError):
            project_module.import_commands(write(tmp_path / "bad", content))
