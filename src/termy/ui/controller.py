"""The place where transport and terminal meet."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from termy.term.parser import Parser
from termy.term.screen import Screen
from termy.transport.base import RxChunk, State, Transport


class Controller(QObject):
    screen_changed = Signal()
    state_changed = Signal(object)  # State
    error = Signal(str)

    def __init__(self, screen: Screen, encoding: str = "utf-8", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._screen = screen
        self._encoding = encoding
        self._local_echo = False
        self._parser = Parser(screen, encoding)
        self._transport: Transport | None = None

    def configure(self, encoding: str, local_echo: bool) -> None:
        self._encoding = encoding
        self._local_echo = local_echo
        self._parser = Parser(self._screen, encoding)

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
        self._parser = Parser(self._screen, self._encoding)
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
        if self._local_echo:
            self._parser.feed(text.rstrip("\r\n").encode(self._encoding) + b"\r\n")
            self.screen_changed.emit()
        return True

    def _on_received(self, chunk: RxChunk) -> None:
        self._parser.feed(chunk.data)
        self.screen_changed.emit()
