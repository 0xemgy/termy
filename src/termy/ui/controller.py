"""The place where transport, terminal and recorder meet."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from termy.core.recording import Recorder
from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.term.snapshot import dump_snapshot, dump_state
from termy.transport.base import RxChunk, State, Transport

_TICK_MS = 250
_FLUSH_TICKS = 4
_ENCODING = "utf-8"  # recordings name it, so that older ones with another one can be played


@dataclass
class Traffic:
    """Bytes of the stream since the connection was made."""

    since: float  # monotonic
    sent: int = 0
    received: int = 0


class Controller(QObject):
    screen_changed = Signal()
    state_changed = Signal(object)  # State
    error = Signal(str)
    recording_changed = Signal()  # started, paused, resumed, stopped, and while time passes

    def __init__(self, screen: Screen, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._screen = screen
        self._parser = Parser(screen, _ENCODING)
        self._transport: Transport | None = None
        self.traffic = Traffic(time.monotonic())
        self.recorder: Recorder | None = None
        self._ticks = 0
        self._timer = QTimer(self, interval=_TICK_MS)
        self._timer.timeout.connect(self._tick)

    def new_parser(self) -> None:
        """Forget a sequence that is not complete."""
        self._parser = Parser(self._screen, _ENCODING)
        self.note("parser", encoding=_ENCODING)

    @property
    def state(self) -> State:
        return self._transport.state if self._transport else State.DISCONNECTED

    def connect_to(self, transport: Transport) -> None:
        """Replace the current connection. The screen keeps its content."""
        self.disconnect_from()
        self._transport = transport
        transport.setParent(self)
        transport.received.connect(self._on_received)
        transport.state_changed.connect(self._on_state)
        transport.error.connect(self.error)
        # A sequence cut off by the previous connection must not swallow the new one's data.
        self.new_parser()
        transport.open()

    def disconnect_from(self) -> None:
        if self._transport:
            transport, self._transport = self._transport, None
            transport.close()
            transport.received.disconnect(self._on_received)
            transport.state_changed.disconnect(self._on_state)
            transport.error.disconnect(self.error)
            transport.deleteLater()
            self.state_changed.emit(State.DISCONNECTED)

    def _on_state(self, state: State) -> None:
        if state is State.CONNECTED:
            self.traffic = Traffic(time.monotonic())
        self.state_changed.emit(state)

    def send(self, text: str) -> bool:
        """False: nothing was sent; the reason is emitted by `error`."""
        try:
            data = text.encode(_ENCODING)
        except UnicodeEncodeError as e:
            self.error.emit(f"{e.object[e.start]!r} can't be sent. Nothing was sent.")
            return False
        if self._transport is None:
            self.error.emit("Not connected. Nothing was sent.")
            return False
        if not self._transport.send(data):
            return False
        self.traffic.sent += len(data)
        self._record(lambda r: r.data("tx", data))
        return True

    def _on_received(self, chunk: RxChunk) -> None:
        self.traffic.received += len(chunk.data)
        # Recorded first: an error in the terminal must not lose data.
        can = [[f"0x{f.can_id:X}", f.extended, f.timestamp, f.data.hex()] for f in chunk.frames]
        self._record(lambda r: r.data("rx", chunk.data, chunk.t_ns, **({"can": can} if can else {})))
        self._parser.feed(chunk.data)
        self.screen_changed.emit()

    # ------------------------------------------------------------------ recording

    @property
    def recording_now(self) -> bool:
        return self.recorder is not None and not self.recorder.paused

    def start_recording(self, path: Path, header: dict[str, Any]) -> bool:
        """False: the file can't be written; the reason is emitted by `error`."""
        try:
            self.recorder = Recorder(path, {**header, "encoding": _ENCODING})
        except OSError as e:
            self.error.emit(f"The recording can't be written: {e}")
            return False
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
        if self.recording_now:
            now = datetime.now().astimezone().isoformat(timespec="milliseconds")
            self.note("snap", why="manual", at=now, screen=dump_snapshot(self._screen))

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
        self.note("state", encoding=_ENCODING, **state)

    def _tick(self) -> None:
        self._ticks += 1
        if self._ticks % _FLUSH_TICKS == 0:
            self._record(lambda r: r.flush())
            self.recording_changed.emit()
