"""PcanChannel with a simulated device, and with real adapters if two are connected."""

from __future__ import annotations

import os
import queue
from collections.abc import Iterator

import can
import pytest
from pytestqt.qtbot import QtBot

from termy.can.bus_load import frame_bits
from termy.transport import pcan
from termy.transport.pcan import BusState, BusStats, PcanChannel, PcanDevice, list_channels


def frame(data: bytes = b"\x01", can_id: int = 0x600, error: bool = False) -> can.Message:
    return can.Message(arbitration_id=can_id, data=data, is_extended_id=False, is_error_frame=error)


class FakeDevice:
    ack_time = 0.5
    bitrate = 500_000

    def __init__(self) -> None:
        self.sending_fails = False
        self.incoming: queue.Queue[can.Message | Exception] = queue.Queue()
        self.sent: list[can.Message] = []
        self.code = 0
        self.error_frames: list[bool] = []
        self.closed = False

    def recv(self, timeout: float) -> can.Message | None:
        try:
            item = self.incoming.get(timeout=min(timeout, 0.01))
        except queue.Empty:
            return None
        if isinstance(item, Exception):
            raise item
        return item

    def send(self, msg: can.Message) -> None:
        self.sent.append(msg)

    def status(self) -> int:
        return self.code

    def set_error_frames(self, on: bool) -> None:
        self.error_frames.append(on)

    def close(self) -> None:
        self.closed = True


class Rig:
    """A channel whose device is replaced; every opening creates a new device."""

    def __init__(self, qtbot: QtBot) -> None:
        self.devices: list[FakeDevice] = []
        self.channel = PcanChannel(self._open)
        self.latest = BusStats()
        self.reasons: list[str] = []
        self.channel.stats.connect(self._on_stats)
        self.channel.closed.connect(self.reasons.append)
        self.qtbot = qtbot

    def _open(self, channel: str, bitrate: int, device_id: int | None) -> FakeDevice:
        self.devices.append(FakeDevice())
        return self.devices[-1]

    def _on_stats(self, stats: object) -> None:
        assert isinstance(stats, BusStats)
        self.latest = stats

    def start(self) -> FakeDevice:
        with self.qtbot.waitSignal(self.channel.opened):
            self.channel.open("X", 500_000)
        return self.devices[-1]


@pytest.fixture
def rig(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    monkeypatch.setattr(pcan, "TICK", 0.03)
    rig = Rig(qtbot)
    yield rig
    rig.channel.close()


@pytest.mark.parametrize(
    ("code", "state"),
    [
        (0, BusState.OK),
        (4, BusState.LIGHT),
        (8, BusState.HEAVY),
        (0x10, BusState.OFF),
        (0x40000, BusState.PASSIVE),
    ],
)
def test_state_follows_the_status_code(rig: Rig, code: int, state: BusState) -> None:
    rig.start().code = code
    rig.qtbot.waitUntil(lambda: rig.latest.state is state)


def test_frames_of_the_own_identifier_are_counted_apart(qtbot: QtBot) -> None:
    rig = Rig(qtbot)
    with qtbot.waitSignal(rig.channel.opened):
        rig.channel.open("X", 500_000, None, (0x600, False))
    remote = can.Message(arbitration_id=0x600, is_extended_id=False, is_remote_frame=True)
    extended = can.Message(arbitration_id=0x600, is_extended_id=True, data=b"1")
    for msg in (frame(), frame(can_id=0x601), remote, extended, frame()):
        rig.devices[-1].incoming.put(msg)
    qtbot.waitUntil(lambda: (rig.latest.rx_frames, rig.latest.rx_own) == (5, 2))
    rig.channel.close()


def test_counters_can_be_reset_at_bus_off(qtbot: QtBot) -> None:
    rig = Rig(qtbot)
    device = rig.start()
    device.incoming.put(frame())
    qtbot.waitUntil(lambda: rig.latest.rx_frames == 1)
    device.code = 0x10
    qtbot.waitUntil(lambda: rig.latest.state is BusState.OFF)
    rig.channel.reset_counters()
    assert (rig.latest.rx_frames, rig.latest.state) == (0, BusState.OFF)
    assert len(rig.devices) == 1
    rig.channel.close()


def test_frames_are_counted_and_make_load(rig: Rig) -> None:
    device = rig.start()
    for _ in range(20):
        device.incoming.put(frame(b"12345678"))
    rig.qtbot.waitUntil(lambda: rig.latest.rx_frames == 20)
    assert rig.latest.load > 0
    assert rig.latest.peak >= rig.latest.load


def test_error_frame_gives_the_counters_and_is_muted_until_the_next_tick(rig: Rig) -> None:
    device = rig.start()
    device.code = 8
    for _ in range(50):
        device.incoming.put(frame(bytes([1, 0x19, 5, 130]), 8, error=True))
    rig.qtbot.waitUntil(lambda: rig.latest.state is BusState.PASSIVE)
    assert (rig.latest.rx_errors, rig.latest.tx_errors) == (5, 130)
    assert rig.latest.rx_frames == 0
    assert device.error_frames[:3] == [True, False, True]


def test_old_counters_do_not_determine_the_state(rig: Rig) -> None:
    device = rig.start()
    device.incoming.put(frame(bytes([1, 0x19, 0, 130]), 8, error=True))
    rig.qtbot.waitUntil(lambda: rig.latest.tx_errors == 130)
    rig.qtbot.waitUntil(lambda: rig.latest.state is BusState.OK, timeout=1000)


def test_old_error_counters_disappear(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pcan, "_ERRORS_KEPT", 0.1)
    device = rig.start()
    device.incoming.put(frame(bytes([1, 0, 5, 6]), 8, error=True))
    rig.qtbot.waitUntil(lambda: rig.latest.tx_errors == 6)
    rig.qtbot.waitUntil(lambda: rig.latest.tx_errors is None)


def test_receive_overrun_is_counted_and_reading_continues(rig: Rig) -> None:
    device = rig.start()
    device.incoming.put(can.CanOperationError("read too late"))
    device.incoming.put(frame())
    rig.qtbot.waitUntil(lambda: rig.latest.rx_frames == 1)
    assert rig.latest.overruns == 1


def test_bus_off_stays_until_the_user_resets(rig: Rig) -> None:
    device = rig.start()
    device.code = 0x10
    device.incoming.put(can.CanOperationError("bus off"))
    rig.qtbot.waitUntil(lambda: rig.latest.state is BusState.OFF)
    assert rig.latest.overruns == 0
    assert "bus off" in rig.channel.send(frame())
    assert device.closed, "waiting frames must not be sent when the bus works again"
    rig.qtbot.wait(100)
    assert len(rig.devices) == 1, "must not recover by itself"

    with rig.qtbot.waitSignal(rig.channel.was_reset):
        rig.channel.reset()
    assert len(rig.devices) == 2
    rig.qtbot.waitUntil(lambda: rig.latest.state is BusState.OK)
    assert rig.channel.send(frame()) == ""
    assert len(rig.devices[1].sent) == 1


def test_received_frames_are_passed_on_in_order_and_in_batches(rig: Rig) -> None:
    batches: list[list[can.Message]] = []
    rig.channel.frames.connect(batches.append)
    device = rig.start()
    for i in range(100):
        device.incoming.put(frame(bytes([i])))
    rig.qtbot.waitUntil(lambda: sum(map(len, batches)) == 100)
    assert [m.data[0] for batch in batches for m in batch] == list(range(100))
    assert len(batches) < 100


def test_frames_before_an_error_are_not_lost(rig: Rig) -> None:
    got: list[can.Message] = []
    rig.channel.frames.connect(got.extend)
    device = rig.start()
    device.incoming.put(frame(b"1"))
    device.incoming.put(can.CanOperationError("read too late"))
    device.incoming.put(frame(b"2"))
    device.incoming.put(frame(bytes([1, 0, 0, 5]), 8, error=True))
    device.incoming.put(frame(b"3"))
    rig.qtbot.waitUntil(lambda: len(got) == 3)
    assert [bytes(m.data) for m in got] == [b"1", b"2", b"3"]


def keep_failing(device: FakeDevice, tx_errors: int) -> None:
    for _ in range(3):
        device.incoming.put(frame(bytes([1, 0x19, 0, tx_errors]), 8, error=True))


def test_unacknowledged_frames_are_discarded(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FakeDevice, "ack_time", 0.1)
    device = rig.start()
    device.incoming.put(frame())
    rig.qtbot.waitUntil(lambda: rig.latest.rx_frames == 1)
    with rig.qtbot.waitSignal(rig.channel.discarded, timeout=3000):
        assert rig.channel.send(frame()) == ""
        for _ in range(20):
            keep_failing(device, 128)
            rig.qtbot.wait(10)
    assert device.closed
    assert len(rig.devices) == 2
    assert rig.channel.send(frame()) == "", "the channel can be used at once"
    rig.qtbot.wait(100)
    assert rig.latest.rx_frames == 1, "the numbers go on"


@pytest.mark.parametrize("tx_errors", [0, 50])
def test_receive_errors_do_not_discard(rig: Rig, monkeypatch: pytest.MonkeyPatch, tx_errors: int) -> None:
    monkeypatch.setattr(FakeDevice, "ack_time", 0.05)
    device = rig.start()
    rig.channel.send(frame())
    for _ in range(20):
        keep_failing(device, tx_errors)
        rig.qtbot.wait(10)
    assert len(rig.devices) == 1


def test_a_high_counter_with_a_single_error_does_not_discard(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeDevice, "ack_time", 0.05)
    device = rig.start()
    for _ in range(5):
        rig.channel.send(frame())
        keep_failing(device, 128)
        rig.qtbot.wait(150)
    assert len(rig.devices) == 1


def test_a_failing_bus_without_waiting_frames_is_left_alone(rig: Rig) -> None:
    device = rig.start()
    for _ in range(20):
        keep_failing(device, 128)
        rig.qtbot.wait(10)
    assert len(rig.devices) == 1


def test_lost_adapter_closes_the_channel(rig: Rig) -> None:
    device = rig.start()
    device.code = 0x1400
    rig.qtbot.waitUntil(lambda: bool(rig.reasons))
    assert "adapter is gone" in rig.reasons[0]
    assert device.closed
    assert rig.channel.send(frame()) == "not connected"


def test_failure_to_open_is_reported(qtbot: QtBot) -> None:
    def fail(channel: str, bitrate: int, device_id: int | None) -> FakeDevice:
        raise can.CanInitializationError("no such channel")

    channel = PcanChannel(fail)
    with qtbot.waitSignal(channel.closed) as blocker:
        channel.open("X", 500_000)
    assert blocker.args == ["no such channel"]
    channel.close()


def test_close_is_quiet_and_allows_reopening(rig: Rig) -> None:
    device = rig.start()
    rig.channel.close()
    assert device.closed
    rig.qtbot.waitUntil(lambda: rig.reasons == [""])
    rig.start()
    assert len(rig.devices) == 2


@pytest.mark.parametrize(("found", "text"), [(255, "ID 255"), (None, "no adapter")])
def test_another_adapter_is_never_opened(
    monkeypatch: pytest.MonkeyPatch, found: int | None, text: str
) -> None:
    monkeypatch.setattr(pcan, "device_id_of", lambda channel: found)
    monkeypatch.setattr("can.interfaces.pcan.pcan.PcanBus", lambda **options: pytest.fail("opened"))
    with pytest.raises(ValueError, match=text):
        PcanDevice("PCAN_USBBUS1", 500_000, 1)


def test_reset_and_discard_check_the_adapter_again(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    expected: list[int | None] = []

    def open_device(channel: str, bitrate: int, device_id: int | None) -> FakeDevice:
        expected.append(device_id)
        if len(expected) > 1:
            raise ValueError("PCAN_USBBUS1 is now another adapter")
        return FakeDevice()

    channel = PcanChannel(open_device)
    with qtbot.waitSignal(channel.opened):
        channel.open("PCAN_USBBUS1", 500_000, 1)
    with qtbot.waitSignal(channel.closed) as blocker:
        channel.reset()
    assert expected == [1, 1]
    assert blocker.args is not None
    assert "another adapter" in blocker.args[0]
    channel.close()


def test_the_device_id_of_an_unknown_channel_is_none() -> None:
    assert pcan.device_id_of("PCAN_NOTHING") is None


def test_unknown_bitrate_is_refused() -> None:
    with pytest.raises(ValueError, match="123456"):
        PcanDevice("PCAN_USBBUS1", 123_456)


def test_listing_survives_a_failing_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_: str) -> None:
        raise StopIteration

    monkeypatch.setattr(can, "detect_available_configs", fail)
    assert list_channels() == []


# ---------------------------------------------------------------------- real adapters


@pytest.fixture
def adapters() -> tuple[str, str]:
    free = [c.channel for c in list_channels() if c.available]
    if len(free) < 2:
        pytest.skip("needs two free PCAN adapters on one bus")
    return free[0], free[1]


class Live:
    def __init__(self, qtbot: QtBot, channel: str, bitrate: int) -> None:
        self.channel = PcanChannel()
        self.bitrate = bitrate
        self.latest = BusStats()
        self.channel.stats.connect(self._on_stats)
        with qtbot.waitSignal(self.channel.opened):
            self.channel.open(channel, bitrate)

    def _on_stats(self, stats: object) -> None:
        assert isinstance(stats, BusStats)
        self.latest = stats


def drive_into_bus_off(qtbot: QtBot, adapters: tuple[str, str]) -> tuple[Live, str]:
    """Different bitrates on one bus. Returns the side that went bus-off and the other adapter.

    It is not predictable which side that is, and sometimes it takes several attempts.
    """
    for _ in range(4):
        for bitrate in (1_000_000, 250_000, 125_000):
            sides = Live(qtbot, adapters[0], 500_000), Live(qtbot, adapters[1], bitrate)
            for _ in range(30):
                for side in sides:
                    side.channel.send(frame())
            for _ in range(20):
                qtbot.wait(100)
                for i, side in enumerate(sides):
                    if side.latest.state is BusState.OFF:
                        sides[1 - i].channel.close()
                        return side, adapters[1 - i]
            for side in sides:
                side.channel.close()
    pytest.fail("bus-off was never reached")


@pytest.mark.hardware
@pytest.mark.skipif("TERMY_TEST_BUS_OFF" not in os.environ, reason="can leave an adapter stuck in bus-off")
def test_hw_bus_off_and_user_reset(qtbot: QtBot, adapters: tuple[str, str]) -> None:
    off, other = drive_into_bus_off(qtbot, adapters)
    live = Live(qtbot, other, off.bitrate)  # the cause is gone
    try:
        assert "bus off" in off.channel.send(frame())
        qtbot.wait(1500)
        assert off.latest.state is BusState.OFF, "must not recover by itself"
        assert live.latest.rx_frames == 0, "waiting frames must be discarded"
        with qtbot.waitSignal(off.channel.was_reset, timeout=3000):
            off.channel.reset()
        qtbot.waitUntil(lambda: off.latest.state is BusState.OK, timeout=3000)
        before = live.latest.rx_frames
        assert off.channel.send(frame()) == ""
        qtbot.waitUntil(lambda: live.latest.rx_frames == before + 1, timeout=3000)
    finally:
        off.channel.close()
        live.channel.close()


@pytest.mark.hardware
def test_hw_error_counters_without_receiver(qtbot: QtBot, adapters: tuple[str, str]) -> None:
    a = Live(qtbot, adapters[0], 500_000)
    try:
        a.channel.send(frame())
        qtbot.waitUntil(lambda: a.latest.state is BusState.PASSIVE, timeout=3000)
        assert a.latest.tx_errors is not None
        assert a.latest.tx_errors >= 128
    finally:
        a.channel.close()


@pytest.mark.hardware
def test_hw_full_bus(qtbot: QtBot, adapters: tuple[str, str]) -> None:
    a, b = Live(qtbot, adapters[0], 500_000), Live(qtbot, adapters[1], 500_000)
    try:
        for _ in range(12_000):  # more than the bus carries in 2.5 s
            a.channel.send(frame(b"\x55" * 8))
        qtbot.wait(1500)
        print(f"\nload while saturated: receiver {b.latest.load:.1%}, peak {b.latest.peak:.1%}")
        assert b.latest.peak > 0.9
        assert a.latest.state is BusState.OK
    finally:
        a.channel.close()
        b.channel.close()


@pytest.mark.hardware
@pytest.mark.parametrize("data", [b"\x55" * 8, bytes(8), b"\xff" * 8, b"motor st"])
def test_hw_frame_length_matches_the_bus(adapters: tuple[str, str], data: bytes) -> None:
    """Back-to-back frames: the receiver's hardware time stamps give the real frame length."""
    a, b = PcanDevice(adapters[0], 125_000), PcanDevice(adapters[1], 125_000)
    try:
        for _ in range(300):
            a.send(frame(data))
        times = []
        while len(times) < 300 and (m := b.recv(1.0)) is not None:
            times.append(m.timestamp)
        assert len(times) == 300
        # The mean, because the time stamps have a resolution of only 43 us (5 bits).
        measured = (times[-1] - times[0]) / 299 * 125_000
        want = frame_bits(0x600, False, False, 8, data)
        print(f"\n{data!r}: measured {measured:.1f} bits, computed {want}")
        assert abs(measured - want) < 1
    finally:
        a.close()
        b.close()


@pytest.mark.hardware
def test_hw_unacknowledged_frames_never_arrive_later(qtbot: QtBot, adapters: tuple[str, str]) -> None:
    a = Live(qtbot, adapters[0], 500_000)
    try:
        with qtbot.waitSignal(a.channel.discarded, timeout=5000):
            for _ in range(10):
                assert a.channel.send(frame()) == ""
        b = Live(qtbot, adapters[1], 500_000)
        try:
            qtbot.wait(1000)
            assert b.latest.rx_frames == 0
            assert a.channel.send(frame()) == ""
            qtbot.waitUntil(lambda: b.latest.rx_frames == 1, timeout=3000)
        finally:
            b.channel.close()
    finally:
        a.channel.close()


@pytest.mark.hardware
def test_hw_device_id_check(qtbot: QtBot, adapters: tuple[str, str]) -> None:
    ids = {c.channel: c.device_id for c in list_channels()}
    if ids[adapters[0]] == ids[adapters[1]]:
        pytest.skip("both adapters have the same device ID")
    for channel in adapters:
        assert pcan.device_id_of(channel) == ids[channel]
    channel = PcanChannel()
    with qtbot.waitSignal(channel.closed, timeout=3000) as blocker:
        channel.open(adapters[0], 500_000, ids[adapters[1]])
    assert blocker.args is not None
    assert "Select the adapter again" in blocker.args[0]
    channel.close()
    with qtbot.waitSignal(channel.opened, timeout=3000):
        channel.open(adapters[0], 500_000, ids[adapters[0]])
    assert pcan.device_id_of(adapters[0]) == ids[adapters[0]], "also while it is open"
    with qtbot.waitSignal(channel.was_reset, timeout=3000):
        channel.reset()
    channel.close()
