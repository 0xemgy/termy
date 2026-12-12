"""The terminal's byte stream over a PCAN channel."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject

from termy.can.stream import CanStreamCodec
from termy.core.project import CanConfig
from termy.transport.base import CanFrame, RxChunk, State, Transport
from termy.transport.pcan import PcanChannel

if TYPE_CHECKING:
    import can


class CanTransport(Transport):
    """Uses the channel of the application, which also feeds the status bar."""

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
        c = self.config
        self._channel.open(c.channel, c.bitrate, c.device_id, (c.rx_id, c.rx_extended), c.net)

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
                self.error.emit(f"{self.config.net or self.config.channel}: {reason}")
            self._set_state(State.DISCONNECTED)

    def _on_frames(self, frames: list[can.Message]) -> None:
        parts = [(frame, data) for frame in frames if (data := self._codec.decode(frame))]
        if parts:
            meta = tuple(CanFrame(f.arbitration_id, f.is_extended_id, f.timestamp, d) for f, d in parts)
            self.received.emit(RxChunk(b"".join(d for _, d in parts), frames=meta))

    def _on_discarded(self) -> None:
        rest = "The rest was discarded."
        if self.config.net:
            rest += " If another program uses this net, the command can still be sent when a device appears."
        self.error.emit(f"Not acknowledged, probably not received. {rest}")
