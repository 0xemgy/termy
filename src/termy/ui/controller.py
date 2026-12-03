"""The place where transport, terminal and recorder meet."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from termy.core.project import SnapshotConfig
from termy.core.recording import Recorder
from termy.core.refresh import RefreshDetector, parse_marker
from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot, dump_state
from termy.transport.base import RxChunk, State, Transport

_TICK_MS = 250
_FLUSH_TICKS = 4


class Controller(QObject):
    screen_changed = Signal()
    state_changed = Signal(object)  # State
    error = Signal(str)
    recording_changed = Signal()  # started, paused, resumed, stopped, and while time passes
    snapshot_recorded = Signal(str, object)  # why, screen data: a snapshot was written into the recording

    def __init__(self, screen: Screen, encoding: str = "utf-8", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._screen = screen
        self._encoding = encoding
        self._local_echo = False
        self._parser = Parser(screen, encoding)
        self._transport: Transport | None = None
        self.recorder: Recorder | None = None
        self._detector = RefreshDetector()
        self._last_snapshot: dict[str, Any] = {}
        self._ticks = 0
        self._timer = QTimer(self, interval=_TICK_MS)
        self._timer.timeout.connect(self._tick)
        screen.before_clear = self._before_clear

    def configure(self, encoding: str, local_echo: bool) -> None:
        self._encoding = encoding
        self._local_echo = local_echo
        self._new_parser()

    def set_ignore_origin(self, on: bool) -> None:
        if on != self._screen.ignore_origin:
            self._screen.set_ignore_origin(on)
            self._record_state()

    def _new_parser(self) -> None:
        self._parser = Parser(self._screen, self._encoding)
        self.note("parser", encoding=self._encoding)

    @property
    def state(self) -> State:
        return self._transport.state if self._transport else State.DISCONNECTED

    def connect_to(self, transport: Transport) -> None:
        """Replace the current connection. The screen keeps its content."""
        self.disconnect_from()
        self._transport = transport
        transport.setParent(self)
        transport.received.connect(self._on_received)
        transport.state_changed.connect(self.state_changed)
        transport.error.connect(self.error)
        # A sequence cut off by the previous connection must not swallow the new one's data.
        self._new_parser()
        transport.open()

    def disconnect_from(self) -> None:
        if self._transport:
            transport, self._transport = self._transport, None
            transport.close()
            transport.received.disconnect(self._on_received)
            transport.state_changed.disconnect(self.state_changed)
            transport.error.disconnect(self.error)
            transport.deleteLater()
            self.state_changed.emit(State.DISCONNECTED)

    def send(self, text: str) -> bool:
        """False: nothing was sent; the reason is emitted by `error`."""
        try:
            data = text.encode(self._encoding)
        except UnicodeEncodeError as e:
            self.error.emit(f"{e.object[e.start]!r} does not exist in {self._encoding}. Nothing was sent.")
            return False
        if self._transport is None:
            self.error.emit("Not connected. Nothing was sent.")
            return False
        if not self._transport.send(data):
            return False
        self._record(lambda r: r.data("tx", data))
        if self._local_echo:
            echoed = text.rstrip("\r\n").encode(self._encoding) + b"\r\n"
            self._record(lambda r: r.data("echo", echoed))
            self._parser.feed(echoed)
            self.screen_changed.emit()
        return True

    def _on_received(self, chunk: RxChunk) -> None:
        # Recorded first: an error in the terminal must not lose data.
        can = [[f"0x{f.can_id:X}", f.extended, f.timestamp, f.data.hex()] for f in chunk.frames]
        self._record(lambda r: r.data("rx", chunk.data, chunk.t_ns, **({"can": can} if can else {})))
        if self.recording_now:
            for part, marker in self._detector.split(chunk.data, time.monotonic()):
                self._parser.feed(part)
                if marker:
                    self._snapshot("marker")
        else:
            self._parser.feed(chunk.data)
        self.screen_changed.emit()

    # ------------------------------------------------------------------ recording

    @property
    def recording_now(self) -> bool:
        return self.recorder is not None and not self.recorder.paused

    def start_recording(self, path: Path, header: dict[str, Any], snapshots: SnapshotConfig) -> bool:
        """False: the file can't be written; the reason is emitted by `error`."""
        try:
            self.recorder = Recorder(path, {**header, "encoding": self._encoding})
        except OSError as e:
            self.error.emit(f"The recording can't be written: {e}")
            return False
        self._detector = RefreshDetector(
            snapshots.on_clear, snapshots.idle_ms / 1000, parse_marker(snapshots.marker)
        )
        self._last_snapshot = {}
        self._record_state()
        self._timer.start()
        self.recording_changed.emit()
        return True

    def pause_recording(self) -> None:
        self._record(lambda r: r.pause())
        self.recording_changed.emit()

    def resume_recording(self) -> None:
        # The screen has changed meanwhile, so playback needs the whole state again.
        self._record(lambda r: r.resume())
        self._record_state()
        self.recording_changed.emit()

    def stop_recording(self) -> None:
        self._timer.stop()
        recorder, self.recorder = self.recorder, None
        if recorder:
            try:
                recorder.close()
            except OSError as e:
                self.error.emit(f"The end of the recording could not be written: {e}")
        self.recording_changed.emit()

    def take_snapshot(self) -> None:
        """Into the recording, if one is running. The window keeps its own snapshots also without."""
        self._snapshot("manual")

    def note(self, kind: str, **fields: Any) -> None:
        """Record something else that happened, e.g. a local change of the screen."""
        self._record(lambda r: r.event(kind, **fields))

    def _record(self, write: Callable[[Recorder], None]) -> None:
        if self.recorder is None:
            return
        try:
            write(self.recorder)
        except OSError as e:
            self.error.emit(f"The recording has ended, because it can't be written: {e}")
            self.stop_recording()

    def _record_state(self) -> None:
        state = {"screen": dump_state(self._screen), "parser": self._parser.dump()}
        self.note("state", encoding=self._encoding, **state)

    def _snapshot(self, why: str) -> None:
        """Automatic ones only if the screen has changed and is not empty."""
        if not self.recording_now:
            return
        data = dump_snapshot(self._screen)
        if why != "manual" and (data == self._last_snapshot or not any(data["lines"])):
            return
        self._last_snapshot = data
        now = datetime.now().astimezone().isoformat(timespec="milliseconds")
        self.note("snap", why=why, at=now, screen=data)
        self.snapshot_recorded.emit(why, data)

    def _before_clear(self) -> None:
        if self.recording_now and self._detector.before_clear(time.monotonic()):
            self._snapshot("clear")

    def _tick(self) -> None:
        if self.recording_now and self._detector.tick(time.monotonic()):
            self._snapshot("idle")
        self._ticks += 1
        if self._ticks % _FLUSH_TICKS == 0:
            self._record(lambda r: r.flush())
            self.recording_changed.emit()
