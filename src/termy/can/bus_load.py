"""Bus load of a classic CAN bus, computed from the frames (PCAN-Basic does not report it)."""

from __future__ import annotations

from collections import deque

_CRC_POLY = 0x4599
_SAMPLES = 50  # frames per interval whose exact length is computed; the rest counts with their average


def frame_bits(can_id: int, extended: bool, remote: bool, dlc: int, data: bytes) -> int:
    """Exact length of a classic frame in bits, with stuff bits, delimiters and interframe space."""
    if extended:
        # SOF, 11 ID bits, SRR=1, IDE=1, 18 ID bits, RTR, r1, r0, DLC
        head = (can_id >> 18) << 20 | 0b11 << 18 | (can_id & 0x3FFFF)
        value, length = head << 7 | int(remote) << 6 | dlc, 39
    else:
        # SOF, 11 ID bits, RTR, IDE=0, r0, DLC
        value, length = can_id << 7 | int(remote) << 6 | dlc, 19
    if not remote:
        for byte in data:
            value = value << 8 | byte
        length += 8 * len(data)
    bits = [value >> (length - 1 - i) & 1 for i in range(length)]

    crc = 0
    for bit in bits:
        crc = (crc << 1 ^ (_CRC_POLY if bit ^ (crc >> 14) else 0)) & 0x7FFF
    bits += [crc >> (14 - i) & 1 for i in range(15)]

    stuffed, last, run = 0, None, 0
    for bit in bits:
        run = run + 1 if bit == last else 1
        last = bit
        if run == 5:
            stuffed += 1
            last, run = 1 - bit, 1  # the stuff bit counts for the next run
    # CRC delimiter, ACK slot and delimiter, 7 bits EOF, 3 bits interframe space
    return len(bits) + stuffed + 13


class BusLoad:
    """Collects frames and returns the load of the last second, updated at every `tick`."""

    def __init__(self, bitrate: int, window: int = 4) -> None:
        self._bitrate = bitrate
        self._intervals: deque[tuple[float, float]] = deque(maxlen=window)  # bits, seconds
        self._count = self._sampled = self._sampled_bits = 0

    def add(self, can_id: int, extended: bool, remote: bool, dlc: int, data: bytes) -> None:
        self._count += 1
        if self._sampled < _SAMPLES:
            self._sampled += 1
            self._sampled_bits += frame_bits(can_id, extended, remote, dlc, data)

    def tick(self, seconds: float) -> float:
        """Close an interval of this length. Returns the load from 0 to 1."""
        bits = self._sampled_bits / self._sampled * self._count if self._sampled else 0.0
        self._intervals.append((bits, seconds))
        self._count = self._sampled = self._sampled_bits = 0
        total = sum(s for _, s in self._intervals)
        return min(1.0, sum(b for b, _ in self._intervals) / (total * self._bitrate)) if total else 0.0
