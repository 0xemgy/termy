"""Common interface of the transports. They carry bytes and know nothing about the terminal."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import NamedTuple

from PySide6.QtCore import QObject, Signal


class State(Enum):
    DISCONNECTED = auto()
    CONNECTING = auto()
    CONNECTED = auto()


class CanFrame(NamedTuple):
    can_id: int
    extended: bool
    timestamp: float  # s, of the adapter
    data: bytes


@dataclass(frozen=True)
class RxChunk:
    data: bytes
    t_ns: int = field(default_factory=time.monotonic_ns)
    frames: tuple[CanFrame, ...] = ()  # where the data came from, for CAN


class Transport(QObject):
    received = Signal(object)  # RxChunk
    state_changed = Signal(object)  # State
    error = Signal(str)  # readable text

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._state = State.DISCONNECTED

    @property
    def state(self) -> State:
        return self._state

    def open(self) -> None:
        """Returns at once; `state_changed` or `error` follows."""
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def send(self, data: bytes) -> bool:
        """False: nothing was sent; the reason is emitted by `error`."""
        raise NotImplementedError

    def _set_state(self, state: State) -> None:
        if state is not self._state:
            self._state = state
            self.state_changed.emit(state)
