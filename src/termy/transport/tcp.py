"""TCP client."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QAbstractSocket, QTcpSocket

from termy.transport.base import RxChunk, State, Transport

RECONNECT_MS = 2000
# Bytes per event-loop turn. Receivers work synchronously, so this limits how long the window is blocked.
CHUNK = 4096


@dataclass(frozen=True)
class TcpConfig:
    host: str
    port: int
    timeout_ms: int = 5000
    auto_reconnect: bool = False
    rx_buffer: int = 65536

    def __post_init__(self) -> None:
        if not self.host.strip():
            raise ValueError("host is missing")
        if not 1 <= self.port <= 65535:
            raise ValueError(f"port {self.port} is not between 1 and 65535")
        if self.timeout_ms < 1 or self.rx_buffer < 1:
            raise ValueError("timeout and receive buffer must be positive")


class TcpTransport(Transport):
    """If the receiver is slower than the device, the limited buffer fills and TCP slows the device down."""

    def __init__(self, config: TcpConfig, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self._wanted = False  # between open() and close()
        self._read_pending = False
        self._socket = QTcpSocket(self)
        self._socket.setReadBufferSize(config.rx_buffer)
        self._socket.connected.connect(self._on_connected)
        self._socket.disconnected.connect(self._on_disconnected)
        self._socket.errorOccurred.connect(self._on_error)
        self._socket.readyRead.connect(self._schedule_read)
        self._timeout = QTimer(self, singleShot=True, interval=config.timeout_ms)
        self._timeout.timeout.connect(self._on_timeout)
        self._reconnect = QTimer(self, singleShot=True, interval=RECONNECT_MS)
        self._reconnect.timeout.connect(self._connect)

    @property
    def _name(self) -> str:
        return f"{self.config.host}:{self.config.port}"

    def open(self) -> None:
        if not self._wanted:
            self._wanted = True
            self._connect()

    def close(self) -> None:
        self._wanted = False
        self._timeout.stop()
        self._reconnect.stop()
        if self._socket.state() is QAbstractSocket.SocketState.ConnectedState:
            self._socket.disconnectFromHost()  # sends what is still waiting
        else:
            self._socket.abort()
        self._set_state(State.DISCONNECTED)

    def send(self, data: bytes) -> bool:
        if self._state is not State.CONNECTED:
            self.error.emit("Not connected. Nothing was sent.")
            return False
        if self._socket.write(data) != len(data):
            self.error.emit(f"Sending failed: {self._socket.errorString()}")
            return False
        return True

    def _connect(self) -> None:
        self._socket.abort()
        self._set_state(State.CONNECTING)
        self._timeout.start()
        self._socket.connectToHost(self.config.host, self.config.port)

    def _on_connected(self) -> None:
        self._timeout.stop()
        self._socket.setSocketOption(QAbstractSocket.SocketOption.LowDelayOption, 1)
        self._socket.setSocketOption(QAbstractSocket.SocketOption.KeepAliveOption, 1)
        self._set_state(State.CONNECTED)

    def _on_timeout(self) -> None:
        self._socket.abort()
        self._failed(f"{self._name}: no answer within {self.config.timeout_ms / 1000:g} s")

    def _on_error(self, error: QAbstractSocket.SocketError) -> None:
        if error is QAbstractSocket.SocketError.RemoteHostClosedError:
            return  # `disconnected` follows
        text = self._socket.errorString()
        if self._state is State.CONNECTING:
            self._failed(f"{self._name}: {text}")
        else:
            self.error.emit(f"{self._name}: {text}")

    def _on_disconnected(self) -> None:
        while self._socket.bytesAvailable():  # sent by the device before it closed the connection
            self._read()
        if self._wanted and self._state is State.CONNECTED:
            self._failed(f"{self._name}: connection lost")

    def _failed(self, text: str) -> None:
        self._timeout.stop()
        self.error.emit(text)
        if self._wanted and self.config.auto_reconnect:
            self._set_state(State.CONNECTING)
            self._reconnect.start()
        else:
            self._wanted = False
            self._set_state(State.DISCONNECTED)

    def _schedule_read(self) -> None:
        if not self._read_pending:
            self._read_pending = True
            QTimer.singleShot(0, self, self._continue_reading)

    def _continue_reading(self) -> None:
        self._read_pending = False
        self._read()
        if self._socket.bytesAvailable():
            self._schedule_read()

    def _read(self) -> None:
        data = bytes(self._socket.read(CHUNK).data())
        if data:
            self.received.emit(RxChunk(data))
