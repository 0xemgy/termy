from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket
from pytestqt.qtbot import QtBot

from termy.core.project import TcpConfig
from termy.transport import tcp
from termy.transport.base import State
from termy.transport.tcp import TcpTransport


class Device:
    """A TCP server on this PC."""

    def __init__(self, qtbot: QtBot) -> None:
        self.qtbot = qtbot
        self.server = QTcpServer()
        self.listen()
        self.sockets: list[QTcpSocket] = []
        self.server.newConnection.connect(lambda: self.sockets.append(self.server.nextPendingConnection()))

    def listen(self, port: int = 0) -> None:
        assert self.server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), port)
        self.port = self.server.serverPort()

    @property
    def socket(self) -> QTcpSocket:
        return self.sockets[-1]


class Client:
    def __init__(self, qtbot: QtBot, config: TcpConfig) -> None:
        self.qtbot = qtbot
        self.transport = TcpTransport(config)
        self.data = b""
        self.chunks = 0
        self.errors: list[str] = []
        self.states: list[State] = []
        self.transport.received.connect(self._on_received)
        self.transport.error.connect(self.errors.append)
        self.transport.state_changed.connect(self.states.append)

    def _on_received(self, chunk: object) -> None:
        assert isinstance(chunk, tcp.RxChunk)
        self.data += chunk.data
        self.chunks += 1

    def wait_for(self, state: State) -> None:
        self.qtbot.waitUntil(lambda: self.transport.state is state)


@pytest.fixture
def device(qtbot: QtBot) -> Iterator[Device]:
    device = Device(qtbot)
    yield device
    device.server.close()


def connect(qtbot: QtBot, device: Device, **options: int | bool) -> Client:
    client = Client(qtbot, TcpConfig("127.0.0.1", device.port, **options))  # type: ignore[arg-type]
    client.transport.open()
    client.wait_for(State.CONNECTED)
    qtbot.waitUntil(lambda: bool(device.sockets))
    return client


def test_states_and_closing(qtbot: QtBot, device: Device) -> None:
    client = connect(qtbot, device)
    client.transport.close()
    assert client.states == [State.CONNECTING, State.CONNECTED, State.DISCONNECTED]
    assert client.errors == []
    qtbot.waitUntil(lambda: device.socket.state() is QTcpSocket.SocketState.UnconnectedState)


def test_fragments_and_joined_packets_give_the_same_stream(qtbot: QtBot, device: Device) -> None:
    client = connect(qtbot, device)
    want = bytes(range(256)) * 3
    for i in range(0, len(want), 7):
        device.socket.write(want[i : i + 7])
        if i % 70 == 0:
            device.socket.flush()
            qtbot.wait(2)
    qtbot.waitUntil(lambda: len(client.data) == len(want))
    assert client.data == want


def test_more_than_the_buffer_arrives_completely_and_in_portions(
    qtbot: QtBot, device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tcp, "RX_BUFFER", 10_000)
    client = connect(qtbot, device)
    want = bytes(i * 7 % 251 for i in range(300_000))
    device.socket.write(want)
    qtbot.waitUntil(lambda: len(client.data) == len(want), timeout=10_000)
    assert client.data == want
    assert client.chunks >= len(want) / tcp.CHUNK


def test_sending(qtbot: QtBot, device: Device) -> None:
    client = connect(qtbot, device)
    assert client.transport.send(b"motor start\r\n")
    assert client.transport.send(b"\x00\xff")
    qtbot.waitUntil(lambda: device.socket.bytesAvailable() == 15)
    assert device.socket.readAll().data() == b"motor start\r\n\x00\xff"


def test_sending_while_disconnected_is_refused_loudly(qtbot: QtBot, device: Device) -> None:
    client = Client(qtbot, TcpConfig("127.0.0.1", device.port))
    assert not client.transport.send(b"x")
    assert client.errors == ["Not connected. Nothing was sent."]


def test_data_sent_just_before_the_device_closes_is_not_lost(qtbot: QtBot, device: Device) -> None:
    client = connect(qtbot, device)
    device.socket.write(b"x" * 50_000)
    device.socket.disconnectFromHost()
    client.wait_for(State.DISCONNECTED)
    assert len(client.data) == 50_000
    assert "connection lost" in client.errors[0]


def test_refused_connection(qtbot: QtBot, device: Device) -> None:
    device.server.close()
    client = Client(qtbot, TcpConfig("127.0.0.1", device.port))
    client.transport.open()
    qtbot.waitUntil(lambda: bool(client.errors), timeout=5000)
    assert client.transport.state is State.DISCONNECTED
    assert str(device.port) in client.errors[0]


def test_timeout(qtbot: QtBot) -> None:
    # 192.0.2.0/24 is reserved for documentation and never answers.
    client = Client(qtbot, TcpConfig("192.0.2.1", 9, timeout_ms=100))
    client.transport.open()
    qtbot.waitUntil(lambda: bool(client.errors), timeout=5000)
    assert client.transport.state is State.DISCONNECTED


def test_reconnects_if_wanted(qtbot: QtBot, device: Device, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tcp, "RECONNECT_MS", 50)
    client = connect(qtbot, device, auto_reconnect=True)
    device.socket.abort()
    qtbot.waitUntil(lambda: len(device.sockets) == 2, timeout=5000)
    client.wait_for(State.CONNECTED)
    client.transport.close()
    qtbot.wait(200)
    assert len(device.sockets) == 2
    assert client.transport.state is State.DISCONNECTED


def test_can_be_opened_again(qtbot: QtBot, device: Device) -> None:
    client = connect(qtbot, device)
    client.transport.close()
    client.transport.open()
    client.wait_for(State.CONNECTED)
    qtbot.waitUntil(lambda: len(device.sockets) == 2)
    device.socket.write(b"again")
    qtbot.waitUntil(lambda: client.data == b"again")


@pytest.mark.parametrize(("host", "port"), [("", 1), ("  ", 1), ("a", 0), ("a", 65536)])
def test_invalid_configuration(host: str, port: int) -> None:
    with pytest.raises(ValueError):
        TcpConfig(host, port)
