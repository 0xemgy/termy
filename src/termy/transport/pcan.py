"""PCAN channels: enumeration, reading, bus status and bus-off reset.

The behaviour of PCAN-Basic and python-can that this module relies on was measured; see docs/pcan.md.

python-can is imported where it is needed, because it takes a large part of the start (docs/performance.md).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol

from PySide6.QtCore import QObject, Signal

from termy.can.bus_load import BusLoad
from termy.transport.nets import open_net as open_registered_net

if TYPE_CHECKING:
    import can

log = logging.getLogger(__name__)

TICK = 0.25  # s between two status updates

_OVERRUN = 0x02 | 0x40  # controller or queue was read too late
_BUS_LIGHT, _BUS_HEAVY, _BUS_OFF, _BUS_PASSIVE = 0x04, 0x08, 0x10, 0x40000
_LOST = 0x1C00 | 0x4000000  # invalid handle or hardware, not initialized
_PASSIVE_LIMIT = 128
_WARNING_LIMIT = 96  # of the TX error counter: only failing to send raises it
_FAILING_TICKS = 2  # in a row with error frames; a high counter alone may be left from earlier
_BATCH = 64  # frames per signal
_ERRORS_KEPT = 2.0  # s after which error counters without a new error frame are no longer shown


@dataclass(frozen=True)
class ChannelInfo:
    channel: str  # e.g. PCAN_USBBUS1
    name: str
    device_id: int
    available: bool  # False: another PCAN-Basic program uses it


def preload() -> None:
    """Import python-can in the background, so that the first connection or its dialog needn't wait for it."""

    def load() -> None:
        import can.interfaces.pcan.pcan  # noqa: F401

    threading.Thread(target=load, name="preload python-can", daemon=True).start()


def bitrates() -> tuple[int, ...]:
    """What PCAN supports, highest first."""
    from can.interfaces.pcan.basic import PCAN_BITRATES

    return tuple(sorted(PCAN_BITRATES, reverse=True))


def list_channels() -> list[ChannelInfo]:
    """The connected PCAN channels; empty without adapter or driver."""
    import can
    from can.interfaces.pcan import basic

    try:
        found: Any = can.detect_available_configs("pcan")
    except Exception:  # python-can raises various types, e.g. for channel types it doesn't know
        log.exception("PCAN channels could not be listed")
        return []
    occupied = basic.PCAN_CHANNEL_OCCUPIED
    return [
        ChannelInfo(c["channel"], c["device_name"], c["device_id"], c["channel_condition"] != occupied)
        for c in found
    ]


def device_id_of(channel: str) -> int | None:
    """The device ID behind a channel name right now. The channel is not opened for that."""
    from can.interfaces.pcan import basic

    try:
        result, value = basic.PCANBasic().GetValue(
            basic.PCAN_CHANNEL_NAMES[channel], basic.PCAN_DEVICE_NUMBER
        )
    except (OSError, KeyError):
        return None
    return int(value) if result == basic.PCAN_ERROR_OK else None


class BusState(Enum):
    OK = "OK"
    LIGHT = "Bus light"
    HEAVY = "Bus heavy"
    PASSIVE = "Error passive"
    OFF = "Bus off"


@dataclass(frozen=True)
class BusStats:
    state: BusState = BusState.OK
    load: float = 0.0  # 0 to 1
    peak: float = 0.0  # highest load since connecting or the last reset
    rx_frames: int = 0
    rx_own: int = 0  # of these, data frames with the identifier given to `open`
    tx_frames: int = 0  # queued; PCAN-Basic doesn't tell whether they were acknowledged
    tx_errors: int | None = None  # error counters of the controller; None: no recent error frame
    rx_errors: int | None = None
    overruns: int = 0  # receive overruns: frames were lost


class Device(Protocol):
    """What PcanChannel needs of an opened channel or net. Replaced in tests."""

    ack_time: float  # s in which a frame has to be acknowledged
    bitrate: int

    @property
    def sending_fails(self) -> bool:
        """The device knows by itself that frames are not acknowledged, without error frames."""
        ...

    def recv(self, timeout: float) -> can.Message | None: ...

    def send(self, msg: can.Message) -> None: ...

    def status(self) -> int: ...

    def set_error_frames(self, on: bool) -> None: ...

    def close(self) -> None: ...


class PcanDevice:
    ack_time = 0.5
    sending_fails = False  # error frames tell

    def __init__(self, channel: str, bitrate: int, device_id: int | None = None) -> None:
        """With a device ID, the channel has to belong to that adapter. Nothing is opened otherwise."""
        from can.interfaces.pcan import basic
        from can.interfaces.pcan.pcan import PcanBus

        if device_id is not None and (found := device_id_of(channel)) != device_id:
            actual = "no adapter" if found is None else f"the adapter with ID {found}"
            raise ValueError(
                f"{channel} is now {actual} instead of ID {device_id}. Select the adapter again."
            )
        if bitrate not in basic.PCAN_BITRATES:  # python-can would silently use 500 kbit/s
            raise ValueError(f"{bitrate} bit/s is not supported by PCAN")
        self.bitrate = bitrate
        self._bus = PcanBus(channel=channel, bitrate=bitrate)
        # Status messages would arrive as data frames.
        self._set(basic.PCAN_ALLOW_STATUS_FRAMES, False)

    def _set(self, parameter: object, on: bool) -> None:
        from can.interfaces.pcan import basic

        value = basic.PCAN_PARAMETER_ON if on else basic.PCAN_PARAMETER_OFF
        self._bus.m_objPCANBasic.SetValue(self._bus.m_PcanHandle, parameter, value)

    def recv(self, timeout: float) -> can.Message | None:
        return self._bus.recv(timeout)

    def send(self, msg: can.Message) -> None:
        self._bus.send(msg)

    def status(self) -> int:
        code = self._bus.status()
        return int(getattr(code, "value", code))

    def set_error_frames(self, on: bool) -> None:
        from can.interfaces.pcan import basic

        self._set(basic.PCAN_ALLOW_ERROR_FRAMES, on)

    def close(self) -> None:
        self._bus.shutdown()


class PcanChannel(QObject):
    """One PCAN channel or net. A thread reads it until `close`.

    Error frames carry the error counters, but an unacknowledged frame causes thousands per second. After
    the first one they are switched off until the next tick.

    Frames that nobody acknowledges would be sent much later, as soon as a device appears. They are discarded
    by reopening the channel. For the same reason, the channel is closed at bus-off until the user resets: the
    controller recovers by itself and would send what is waiting (docs/pcan.md). On a net that another program
    uses as well, reopening discards nothing.
    """

    opened = Signal()
    closed = Signal(str)  # reason; empty if closed by `close`
    stats = Signal(object)  # BusStats, every TICK
    frames = Signal(object)  # list of received can.Message, without error frames
    discarded = Signal()  # frames that nobody acknowledged
    was_reset = Signal()

    def __init__(
        self,
        open_device: Callable[[str, int, int | None], Device] = PcanDevice,
        parent: QObject | None = None,
        open_net: Callable[[str], Device] = open_registered_net,
    ) -> None:
        super().__init__(parent)
        self._open_device = open_device
        self._open_net = open_net
        self._lock = threading.Lock()  # protects _device, _stats and _load
        self._device: Device | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._reset = threading.Event()
        self._stats = BusStats()
        self._sent_at: float | None = None  # oldest frame that may not be acknowledged

    def open(
        self,
        channel: str,
        bitrate: int,
        device_id: int | None = None,
        own: tuple[int, bool] | None = None,
        net: str = "",
    ) -> None:
        """Returns at once; `opened` or `closed` follows.

        Channel names change when adapters are unplugged. With a device ID, the channel is never opened, or
        reopened after a reset or a discard, on another adapter. `own` is an identifier and whether it is
        extended; its frames are counted in `BusStats.rx_own`. With `net`, that net is used instead of the
        channel, with its own bitrate.
        """
        if self._thread and self._thread.is_alive():
            raise RuntimeError("the channel is already open")
        self._own = own
        self._stop.clear()
        self._reset.clear()
        self._thread = threading.Thread(
            target=self._run,
            args=(channel, bitrate, device_id, net),
            name=f"pcan {net or channel}",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        """Wait until the channel is released."""
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None

    def reset(self) -> None:
        """Leave bus-off by reopening the channel; CAN_Reset is not enough. Discards frames not yet sent."""
        self._reset.set()

    def reset_counters(self) -> None:
        """Frames, overruns and peak load start again at zero. The bus is not touched."""
        with self._lock:
            self._stats = replace(self._stats, rx_frames=0, rx_own=0, tx_frames=0, overruns=0, peak=0.0)
            stats = self._stats
        self.stats.emit(stats)  # at bus-off, no tick would do it

    def send(self, msg: can.Message) -> str:
        """Queue a frame. Returns an error text, or "" if it was queued (not: received by anyone)."""
        import can

        with self._lock:
            if self._device is None:
                return (
                    "bus off, reset the bus first" if self._stats.state is BusState.OFF else "not connected"
                )
            try:
                self._device.send(msg)
            except can.CanError as e:
                return str(e)
            self._stats = replace(self._stats, tx_frames=self._stats.tx_frames + 1)
            self._add_load(msg)
            if self._sent_at is None:
                self._sent_at = time.monotonic()
            return ""

    # ------------------------------------------------------------------ reader thread

    def _run(self, channel: str, bitrate: int, device_id: int | None, net: str) -> None:
        import can

        self._address = channel, bitrate, device_id
        self._net = net
        reason = ""
        try:
            self._connect()
            self.opened.emit()
            while not self._stop.is_set():
                if self._reset.is_set():
                    self._disconnect()
                    self._reset.clear()
                    self._connect()
                    self.was_reset.emit()
                if self._device is None:  # bus-off: wait for the user
                    self._stop.wait(TICK)
                    continue
                self._read()
                if time.monotonic() >= self._next_tick:
                    self._tick()
        except (can.CanError, OSError, ValueError) as e:
            reason = str(e)
            log.warning("%s: %s", net or channel, e)
        finally:
            self._disconnect()
            with self._lock:
                self._stats = BusStats()
            self.closed.emit(reason)

    def _connect(self) -> None:
        self._open()
        with self._lock:
            self._stats = BusStats()

    def _open(self) -> None:
        device = self._open_net(self._net) if self._net else self._open_device(*self._address)
        with self._lock:
            self._load = BusLoad(device.bitrate)
            self._device = device
            self._sent_at = None
        device.set_error_frames(True)
        self._errors_on = True
        self._last_error = 0.0
        self._error_ticks = 0
        self._last_tick = time.monotonic()
        self._next_tick = self._last_tick + TICK

    def _disconnect(self) -> None:
        with self._lock:
            device, self._device = self._device, None
        if device:
            device.close()

    def _read(self) -> None:
        import can

        device = self._device
        assert device is not None
        frames: list[can.Message] = []
        try:
            while len(frames) < _BATCH and (msg := device.recv(0 if frames else 0.05)) is not None:
                if msg.is_error_frame:
                    self._on_error_frame(device, msg)
                    break
                frames.append(msg)
        except can.CanError:
            # The same exception for overrun and bus-off; the status tells them apart.
            with self._lock:
                if not device.status() & _BUS_OFF:
                    self._stats = replace(self._stats, overruns=self._stats.overruns + 1)
            self._stop.wait(0.02)  # bus-off can raise again and again
        if frames:
            with self._lock:
                own = sum(
                    (f.arbitration_id, f.is_extended_id) == self._own and not f.is_remote_frame
                    for f in frames
                )
                s = self._stats
                self._stats = replace(s, rx_frames=s.rx_frames + len(frames), rx_own=s.rx_own + own)
                for msg in frames:
                    self._add_load(msg)
            self.frames.emit(frames)

    def _on_error_frame(self, device: Device, msg: can.Message) -> None:
        self._last_error = time.monotonic()
        if len(msg.data) >= 4:
            with self._lock:
                self._stats = replace(self._stats, rx_errors=msg.data[2], tx_errors=msg.data[3])
        if self._errors_on:
            self._errors_on = False
            device.set_error_frames(False)

    def _add_load(self, msg: can.Message) -> None:
        self._load.add(
            msg.arbitration_id, msg.is_extended_id, msg.is_remote_frame, msg.dlc, bytes(msg.data or b"")
        )

    def _tick(self) -> None:
        device = self._device
        assert device is not None
        now = time.monotonic()
        # Error frames are switched off after the first one, so one per tick is all there can be.
        self._error_ticks = 0 if self._errors_on else self._error_ticks + 1
        code = device.status()
        if code & _LOST:
            raise OSError(f"the adapter is gone (PCAN status 0x{code:X})")
        with self._lock:
            load = self._load.tick(now - self._last_tick)
            if now - self._last_error > _ERRORS_KEPT:
                self._stats = replace(self._stats, rx_errors=None, tx_errors=None)
            s = self._stats
            # An overrun can also show up as a status flag without an exception.
            self._stats = replace(
                s,
                state=_state(code, s, errors_now=self._error_ticks > 0),
                load=load,
                peak=max(s.peak, load),
                overruns=s.overruns + bool(code & _OVERRUN),
            )
            if self._stats.state is BusState.OFF:
                self._stats = replace(self._stats, load=0.0)
            stats = self._stats
        self._last_tick, self._next_tick = now, now + TICK
        if stats.state is BusState.OFF:
            self._disconnect()
        elif self._unacknowledged(device, now, stats):
            self._disconnect()
            self._open()
            self.discarded.emit()
        elif not self._errors_on:
            self._errors_on = True
            device.set_error_frames(True)
        self.stats.emit(stats)

    def _unacknowledged(self, device: Device, now: float, stats: BusStats) -> bool:
        """Frames have been waiting for too long, and the controller still fails to send them."""
        counted = (stats.tx_errors or 0) >= _WARNING_LIMIT and self._error_ticks >= _FAILING_TICKS
        failing = counted or device.sending_fails
        with self._lock:
            if self._sent_at is None or now - self._sent_at < device.ack_time:
                return False
            self._sent_at = None
        return failing


def _state(code: int, stats: BusStats, errors_now: bool) -> BusState:
    if code & _BUS_OFF:
        return BusState.OFF
    # The PCAN-USB reports "heavy" even when the counters say error passive.
    # Without new errors the counters shown are old, and the bus may have recovered.
    counter = max(stats.tx_errors or 0, stats.rx_errors or 0) if errors_now else 0
    if code & _BUS_PASSIVE or counter >= _PASSIVE_LIMIT:
        return BusState.PASSIVE
    if code & _BUS_HEAVY:
        return BusState.HEAVY
    return BusState.LIGHT if code & _BUS_LIGHT else BusState.OK
