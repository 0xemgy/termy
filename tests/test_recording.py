"""Recording file, snapshots and replay."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from termy.core.recording import Recorder, RecordingError, load_recording
from termy.term.parser import Parser
from termy.term.replay import Replayer
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot, dump_state, load_snapshot, load_state, snapshot_text
from test_terminal import _FRAGMENT, state

# ---------------------------------------------------------------------- snapshots and states

STREAM = st.lists(_FRAGMENT, max_size=8).map(b"".join)


def visible(screen: Screen) -> tuple[object, ...]:
    """Without the scrollback and the counters, which are not part of a state."""
    s = state(screen)
    return (*s[:2], *s[3:4], (*s[4][:6],) if isinstance(s[4], tuple) else s[4], s[5])


@given(STREAM, STREAM)
def test_a_restored_state_continues_exactly_like_the_original(before: bytes, after: bytes) -> None:
    live = Screen(10, 4)
    parser = Parser(live)
    parser.feed(before)
    saved = json.loads(json.dumps([dump_state(live), parser.dump()]))
    copy = Screen(30, 2)
    copied_parser = Parser(copy)
    load_state(copy, saved[0])
    copied_parser.load(saved[1])
    assert visible(copy) == visible(live)
    parser.feed(after)
    copied_parser.feed(after)
    assert visible(copy) == visible(live)
    assert copied_parser.dump() == parser.dump()


def test_a_snapshot_shows_the_same() -> None:
    live = Screen(10, 4)
    Parser(live).feed("\x1b[31mrot\x1b[0m ä\x1b[2;3H\x1b[44m  \x1b[0m\x1b[?25l\x1b[?5h".encode())
    copy = Screen()
    load_snapshot(copy, json.loads(json.dumps(dump_snapshot(live))))
    assert dump_snapshot(copy) == dump_snapshot(live)
    assert snapshot_text(dump_snapshot(live)) == ["rot ä", "", "", ""]


BAD: list[dict[str, Any]] = [
    {"cols": 0},
    {"cols": 100_000},
    {"rows": 3},
    {"x": 99},
    {"y": -1},
    {"lines": [[["too long for ten columns"]], [], [], []]},
    {"lines": 5},
    {"region": [3, 1]},
    {"region": [0, 9]},
    {"attrs": [1, 2, 3, 4, 5, 6, 7]},
    {"saved": {}},
    {"charsets": ["B"]},
]


@pytest.mark.parametrize("change", BAD)
def test_nonsense_is_refused(change: dict[str, Any]) -> None:
    data = {**dump_state(Screen(10, 4)), **change}
    with pytest.raises((KeyError, TypeError, ValueError)):
        load_state(Screen(10, 4), data)


# ---------------------------------------------------------------------- recorder and file


class Clock:
    now = 1_000_000_000

    def __call__(self) -> int:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += round(seconds * 1e9)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def recorder(tmp_path: Path, clock: Clock) -> Recorder:
    return Recorder(tmp_path / "sub" / "a.termyrec", {"project": {"name": "Bench"}}, clock)


def test_every_byte_order_and_time_survive(recorder: Recorder, clock: Clock) -> None:
    data = bytes(range(256))
    recorder.data("rx", data, can=[["0x601", False, 1.5, "00"]])
    clock.advance(1.5)
    recorder.data("tx", b"motor start\r\n")
    recorder.data("rx", b"late", t_ns=clock.now - 200_000_000)
    recorder.close()
    recording = load_recording(recorder.path)
    assert recording.header["project"] == {"name": "Bench"}
    assert [e["e"] for e in recording.events] == ["rx", "tx", "rx"]
    assert recording.events[0]["d"].encode("latin-1") == data
    assert recording.events[0]["can"] == [["0x601", False, 1.5, "00"]]
    assert [e["t"] for e in recording.events] == [0, 1_500_000_000, 1_500_000_000], "time never goes back"
    assert recording.duration == 1.5


def test_pause_leaves_a_gap_in_data_but_not_in_time(recorder: Recorder, clock: Clock) -> None:
    clock.advance(1)
    recorder.pause()
    recorder.pause()
    assert recorder.paused
    recorder.data("rx", b"not recorded")
    clock.advance(10)
    assert recorder.duration == 1
    recorder.resume()
    clock.advance(2)
    recorder.data("rx", b"x")
    assert recorder.duration == 3
    recorder.close()
    events = load_recording(recorder.path).events
    assert [(e["e"], e["t"]) for e in events] == [
        ("pause", 10**9),
        ("resume", 10**9),
        ("rx", 3 * 10**9),
    ]


def test_an_existing_file_is_never_overwritten(recorder: Recorder) -> None:
    with pytest.raises(FileExistsError):
        Recorder(recorder.path, {})


def test_a_truncated_file_loses_only_its_last_line(recorder: Recorder) -> None:
    for i in range(5):
        recorder.data("rx", b"%d" % i)
    recorder.close()
    whole = recorder.path.read_bytes()
    recorder.path.write_bytes(whole[:-4])
    recording = load_recording(recorder.path)
    assert [e["d"] for e in recording.events] == ["0", "1", "2", "3"]
    assert recording.skipped == 1


def test_bad_lines_are_skipped_and_unknown_events_kept(tmp_path: Path) -> None:
    path = tmp_path / "a.termyrec"
    lines = ['{"schema":"termy-rec","version":1}', "nonsense", '{"t":1}', '{"e":"rx"}', '{"t":true,"e":"x"}']
    path.write_text("\n".join([*lines, '{"t":5,"e":"future"}', '{"t":6,"e":"snap"}', ""]))
    recording = load_recording(path)
    assert [e["e"] for e in recording.events] == ["future", "snap"]
    assert (recording.skipped, recording.snapshots) == (4, [1])


@pytest.mark.parametrize(
    "content", ["", "x", "[]", '{"schema":"other"}', '{"schema":"termy-rec","version":2}']
)
def test_other_files_are_refused(tmp_path: Path, content: str) -> None:
    path = tmp_path / "a.termyrec"
    path.write_text(content)
    with pytest.raises(RecordingError):
        load_recording(path)
    with pytest.raises(RecordingError):
        load_recording(tmp_path / "missing")


# ---------------------------------------------------------------------- replay

OPERATION = st.one_of(
    st.tuples(st.just("rx"), _FRAGMENT),
    st.tuples(st.just("echo"), st.just(b"typed\r\n")),
    st.tuples(st.just("resize"), st.tuples(st.integers(1, 20), st.integers(1, 8))),
    st.tuples(st.just("clear"), st.none()),
    st.tuples(st.just("erase"), st.tuples(st.integers(0, 4), st.integers(5, 30))),
    st.tuples(st.just("parser"), st.sampled_from(["utf-8", "latin-1"])),
)


@given(STREAM, st.lists(OPERATION, max_size=10))
def test_a_replay_ends_on_exactly_the_same_screen(before: bytes, operations: list[tuple[str, Any]]) -> None:
    live = Screen(10, 4)
    parser = Parser(live)
    parser.feed(before)
    events: list[dict[str, Any]] = [
        {"e": "state", "encoding": "utf-8", "screen": dump_state(live), "parser": parser.dump()}
    ]
    for kind, value in operations:
        if kind in ("rx", "echo"):
            events.append({"e": kind, "d": value.decode("latin-1")})
            parser.feed(value)
        elif kind == "resize":
            events.append({"e": kind, "cols": value[0], "rows": value[1]})
            live.resize(*value)
        elif kind == "clear":
            events.append({"e": kind})
            live.clear()
        elif kind == "erase":
            events.append({"e": kind, "rows": [(live.rows - 1, *value)]})
            live.erase(live.end_line - 1, *value)
        else:
            events.append({"e": kind, "encoding": value})
            parser = Parser(live, value)
        events.append({"e": "tx", "d": "ignored"})
    replayed = Screen()
    replayer = Replayer(replayed)
    for event in json.loads(json.dumps(events)):
        replayer.apply(event)
    assert visible(replayed) == visible(live)
