"""The terminal's byte stream over a PCAN channel."""

from __future__ import annotations

import can
from PySide6.QtCore import QObject

from termy.can.stream import CanStreamCodec
from termy.core.project import CanConfig
from termy.transport.base import RxChunk, State, Transport
from termy.transport.pcan import PcanChannel


class CanTransport(Transport):
    """Uses the channel of the application, which also feeds the bus panel."""

    def __init__(self, config: CanConfig, channel: PcanChannel, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self._channel = channel
        self._codec = CanStreamCodec(config.tx_id, config.tx_extended, config.rx_id, config.rx_extended)
        channel.opened.connect(self._on_opened)
        channel.closed.connect(self._on_closed)
        channel.frames.connect(self._on_frames)
        channel.discarded.connect(self._on_discarded)

    def open(self) -> None:
        self._set_state(State.CONNECTING)
        self._channel.open(self.config.channel, self.config.bitrate, self.config.device_id)

    def close(self) -> None:
        self._channel.close()
        self._set_state(State.DISCONNECTED)

    def send(self, data: bytes) -> bool:
        if self._state is not State.CONNECTED:
            self.error.emit("Not connected. Nothing was sent.")
            return False
        frames = self._codec.encode(data)
        for i, frame in enumerate(frames):
            if problem := self._channel.send(frame):
                sent = f"Only {i} of {len(frames)} frames were sent" if i else "Nothing was sent"
                self.error.emit(f"{sent}: {problem}")
                return False
        return True

    def _on_opened(self) -> None:
        self._set_state(State.CONNECTED)

    def _on_closed(self, reason: str) -> None:
        self._channel.close()  # a thread that ended by itself still has to be joined
        if self._state is not State.DISCONNECTED:
            if reason:
                self.error.emit(f"{self.config.channel}: {reason}")
            self._set_state(State.DISCONNECTED)

    def _on_frames(self, frames: list[can.Message]) -> None:
        if data := b"".join(map(self._codec.decode, frames)):
            self.received.emit(RxChunk(data))

    def _on_discarded(self) -> None:
        self.error.emit(
            "No device acknowledged the last command. It was probably not received. "
            "What was still waiting was discarded."
        )
