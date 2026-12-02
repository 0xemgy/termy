"""CAN stream codec, and the CAN transport on two real adapters."""

from __future__ import annotations

import can
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pytestqt.qtbot import QtBot

from termy.can.stream import CanStreamCodec
from termy.core.project import CanConfig
from termy.transport.base import RxChunk, State
from termy.transport.can import CanTransport
from termy.transport.pcan import PcanChannel, list_channels


def codec(tx: int = 0x600, tx_ext: bool = False, rx: int = 0x601, rx_ext: bool = False) -> CanStreamCodec:
    return CanStreamCodec(tx, tx_ext, rx, rx_ext)


def rx(data: bytes, can_id: int = 0x601, **options: bool) -> can.Message:
    options.setdefault("is_extended_id", False)
    return can.Message(arbitration_id=can_id, data=data, **options)


def test_frames_have_the_real_length() -> None:
    assert [bytes(m.data) for m in codec().encode(b"motor start")] == [b"motor st", b"art"]
    assert [m.dlc for m in codec().encode(b"ab")] == [2]
    assert [m.dlc for m in codec().encode(b"12345678")] == [8]
    assert codec().encode(b"") == []


@pytest.mark.parametrize(("can_id", "extended"), [(0x7FF, False), (0x600, True), (0x1FFFFFFF, True)])
def test_identifier_type(can_id: int, extended: bool) -> None:
    frame = codec(tx=can_id, tx_ext=extended).encode(b"x")[0]
    assert (frame.arbitration_id, frame.is_extended_id) == (can_id, extended)


def test_only_frames_of_the_stream_count() -> None:
    c = codec()
    assert c.decode(rx(b"ab")) == b"ab"
    assert c.decode(rx(b"")) == b""
    assert c.decode(rx(b"ab", 0x600)) == b""
    assert c.decode(rx(b"ab", is_extended_id=True)) == b"", "same number, other type"
    assert (
        c.decode(can.Message(arbitration_id=0x601, is_extended_id=False, is_remote_frame=True, dlc=4)) == b""
    )
    assert c.decode(rx(b"abcd", is_error_frame=True)) == b""


@given(st.binary(max_size=200))
def test_what_is_encoded_comes_out_unchanged(data: bytes) -> None:
    sender, receiver = codec(tx=0x123, tx_ext=True), codec(rx=0x123, rx_ext=True)
    assert b"".join(map(receiver.decode, sender.encode(data))) == data


# ---------------------------------------------------------------------- real adapters


class End:
    """One side of a connection."""

    def __init__(self, qtbot: QtBot, config: CanConfig) -> None:
        self.channel = PcanChannel()
        self.transport = CanTransport(config, self.channel)
        self.data = b""
        self.errors: list[str] = []
        self.transport.received.connect(self._on_received)
        self.transport.error.connect(self.errors.append)
        self.transport.open()
        qtbot.waitUntil(lambda: self.transport.state is State.CONNECTED)

    def _on_received(self, chunk: RxChunk) -> None:
        self.data += chunk.data


@pytest.mark.hardware
@pytest.mark.parametrize(("ids", "ext"), [((0x600, 0x601), False), ((0x18DA10F1, 0x18DAF110), True)])
def test_hw_both_directions(qtbot: QtBot, ids: tuple[int, int], ext: bool) -> None:
    free = [c.channel for c in list_channels() if c.available]
    if len(free) < 2:
        pytest.skip("needs two free PCAN adapters on one bus")
    a = End(qtbot, CanConfig(free[0], tx_id=ids[0], tx_extended=ext, rx_id=ids[1], rx_extended=ext))
    b = End(qtbot, CanConfig(free[1], tx_id=ids[1], tx_extended=ext, rx_id=ids[0], rx_extended=ext))
    try:
        there, back = b"motor start\r\n", bytes(i * 7 % 251 for i in range(20_000))
        assert a.transport.send(there)
        assert b.transport.send(back)
        qtbot.waitUntil(lambda: len(b.data) == len(there) and len(a.data) == len(back), timeout=15_000)
        assert (b.data, a.data) == (there, back)
        assert a.errors == b.errors == []
    finally:
        a.transport.close()
        b.transport.close()
