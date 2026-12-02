"""Byte parser: splits a terminal byte stream into text, control characters and escape sequences.

The parser keeps its state between chunks, so a sequence may be split at any byte. Unknown sequences are
consumed completely. It never raises on any input.
"""

from __future__ import annotations

import codecs
import re
from enum import Enum, auto
from typing import Any, Protocol

_TEXT = re.compile(rb"[\x20-\x7e\x80-\xff]+")
# A complete sequence in one chunk. Only an optimisation: it accepts a subset of what the state machine does.
_CSI = re.compile(rb"\x1b\[([<-?]?)([0-9;:]{0,60})([ -/]{0,3})([@-~])")
_CSI_BODY = re.compile(rb"([<-?]?)([0-9;:]*)([ -/]*)")

MAX_CSI = 64  # bytes of a CSI body; longer sequences are consumed and ignored
MAX_OSC = 256  # bytes of an OSC string that are kept
MAX_STRING = 4096  # an unterminated OSC or DCS string ends here, so that it can't swallow everything

_BEL, _CAN, _SUB, _ESC, _DEL = 0x07, 0x18, 0x1A, 0x1B, 0x7F


class Handler(Protocol):
    """Receives what the parser found."""

    def put(self, text: str) -> None: ...

    def control(self, code: int) -> None: ...

    def csi(self, prefix: str, params: str, intermediates: str, final: str) -> None: ...

    def esc(self, intermediates: str, final: str) -> None: ...

    def osc(self, text: str) -> None: ...


class _State(Enum):
    GROUND = auto()
    ESCAPE = auto()
    CSI = auto()
    OSC = auto()
    STRING = auto()  # DCS, SOS, PM, APC: consumed


class Parser:
    def __init__(self, handler: Handler, encoding: str = "utf-8") -> None:
        self._handler = handler
        self._decoder = codecs.getincrementaldecoder(encoding)("replace")
        self._state = _State.GROUND
        self._buffer = bytearray()
        self._length = 0

    def feed(self, data: bytes) -> None:
        i, n = 0, len(data)
        while i < n:
            if self._state is not _State.GROUND:
                if self._step(data[i]):
                    i += 1
                continue
            if m := _TEXT.match(data, i):
                if text := self._decoder.decode(m.group()):
                    self._handler.put(text)
                i = m.end()
                continue
            self._flush_text()
            if m := _CSI.match(data, i):
                prefix, params, intermediates, final = (g.decode("ascii") for g in m.groups())
                self._handler.csi(prefix, params, intermediates, final)
                i = m.end()
                continue
            if data[i] == _ESC:
                self._enter(_State.ESCAPE)
            elif data[i] != _DEL:
                self._handler.control(data[i])
            i += 1

    def dump(self) -> dict[str, Any]:
        """The state in the middle of a sequence or character as plain data."""
        pending, flag = self._decoder.getstate()
        return {
            "state": self._state.name,
            "buffer": self._buffer.hex(),
            "length": self._length,
            "decoder": [pending.hex(), flag],
        }

    def load(self, data: dict[str, Any]) -> None:
        """Raises KeyError, TypeError or ValueError if the data makes no sense."""
        pending, flag = data["decoder"]
        self._decoder.setstate((bytes.fromhex(pending), int(flag)))
        self._state = _State[data["state"]]
        self._buffer = bytearray.fromhex(data["buffer"])
        self._length = int(data["length"])

    def _flush_text(self) -> None:
        """A control character ends an incomplete multi-byte character."""
        if text := self._decoder.decode(b"", final=True):
            self._handler.put(text)

    def _enter(self, state: _State) -> None:
        self._state = state
        self._buffer.clear()
        self._length = 0

    def _step(self, byte: int) -> bool:
        """Process one byte of a sequence. False: the sequence was aborted; process the byte again as text."""
        if byte in (_CAN, _SUB):
            self._enter(_State.GROUND)
            return True
        if self._state in (_State.OSC, _State.STRING):
            return self._step_string(byte)
        if byte == _ESC:
            self._enter(_State.ESCAPE)
        elif byte < 0x20:
            self._handler.control(byte)  # as on a real VT: control characters work inside a sequence
        elif byte >= 0x80:
            self._enter(_State.GROUND)
            return False
        elif byte != _DEL:
            if self._state is _State.ESCAPE:
                self._step_escape(byte)
            else:
                self._step_csi(byte)
        return True

    def _step_escape(self, byte: int) -> None:
        if byte < 0x30:
            if len(self._buffer) < MAX_CSI:
                self._buffer.append(byte)
            return
        intermediates = self._buffer.decode("ascii")
        final = chr(byte)
        following = _State.GROUND
        if not intermediates:
            if final == "[":
                following = _State.CSI
            elif final == "]":
                following = _State.OSC
            elif final in "PX^_":
                following = _State.STRING
        self._enter(following)
        if following is _State.GROUND:
            self._handler.esc(intermediates, final)

    def _step_csi(self, byte: int) -> None:
        if byte < 0x40:
            self._length += 1
            if self._length <= MAX_CSI:
                self._buffer.append(byte)
            return
        m = _CSI_BODY.fullmatch(bytes(self._buffer)) if self._length <= MAX_CSI else None
        self._enter(_State.GROUND)
        if m:
            prefix, params, intermediates = (g.decode("ascii") for g in m.groups())
            self._handler.csi(prefix, params, intermediates, chr(byte))

    def _step_string(self, byte: int) -> bool:
        self._length += 1
        is_osc = self._state is _State.OSC
        if byte == _ESC or (byte == _BEL and is_osc) or self._length > MAX_STRING:
            text = self._buffer.decode("utf-8", "replace")
            # After ESC, the "\\" of the string terminator arrives as an escape sequence without effect.
            self._enter(_State.ESCAPE if byte == _ESC else _State.GROUND)
            if is_osc:
                self._handler.osc(text)
        elif is_osc and byte >= 0x20 and len(self._buffer) < MAX_OSC:
            self._buffer.append(byte)
        return True
