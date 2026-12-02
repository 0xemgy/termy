"""When to take a snapshot (ADR-011). None of these prove that the device has finished its output."""

from __future__ import annotations

from collections.abc import Iterator

# A device that clears all the time must not produce snapshots all the time.
MIN_CLEAR_INTERVAL = 0.1


class RefreshDetector:
    """Says when the screen is probably complete. Times are in seconds."""

    def __init__(self, on_clear: bool = True, idle: float = 1.0, marker: bytes = b"") -> None:
        """`idle` 0 and an empty marker switch that detection off."""
        self._on_clear = on_clear
        self._idle = idle
        self._marker = marker
        self._tail = b""  # what may be the start of a marker
        self._last_data: float | None = None  # None: nothing new since the last idle snapshot
        self._last_clear = float("-inf")

    def split(self, data: bytes, now: float) -> Iterator[tuple[bytes, bool]]:
        """The data in parts, each with whether a marker ends there."""
        if data:
            self._last_data = now
        if not self._marker:
            yield data, False
            return
        start = 0
        joined = self._tail + data
        offset = len(self._tail)
        search = 0
        while (found := joined.find(self._marker, search)) >= 0:
            end = found + len(self._marker)
            if end > offset:  # otherwise it was complete before
                yield data[start : end - offset], True
                start = end - offset
            search = end
        if start < len(data):
            yield data[start:], False
        rest = joined[search:]
        self._tail = rest[-(len(self._marker) - 1) :] if len(self._marker) > 1 else b""

    def before_clear(self, now: float) -> bool:
        """The device is about to clear the screen: take a snapshot of it first?"""
        if not self._on_clear or now - self._last_clear < MIN_CLEAR_INTERVAL:
            return False
        self._last_clear = now
        return True

    def tick(self, now: float) -> bool:
        """Has the screen been idle for long enough? True once per pause in the data."""
        if not self._idle or self._last_data is None or now - self._last_data < self._idle:
            return False
        self._last_data = None
        return True


def parse_marker(text: str) -> bytes:
    """Bytes of a marker written with escapes such as `\\x1b[6n`. Raises ValueError."""
    try:
        return text.encode("latin-1").decode("unicode_escape").encode("latin-1")
    except UnicodeError:
        raise ValueError(f"{text!r} is not a valid marker") from None
