"""Raw framing: the payload bytes of the frames are the stream (ADR-004)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import can

MAX_PAYLOAD = 8  # classic CAN


class CanStreamCodec:
    def __init__(self, tx_id: int, tx_extended: bool, rx_id: int, rx_extended: bool) -> None:
        self._tx = (tx_id, tx_extended)
        self._rx = (rx_id, rx_extended)

    def encode(self, data: bytes) -> list[can.Message]:
        """Frames of up to 8 bytes, without padding."""
        import can  # not at the start of termy, see transport/pcan.py

        return [
            can.Message(
                arbitration_id=self._tx[0],
                is_extended_id=self._tx[1],
                data=data[i : i + MAX_PAYLOAD],
            )
            for i in range(0, len(data), MAX_PAYLOAD)
        ]

    def decode(self, msg: can.Message) -> bytes:
        """The payload of a frame that belongs to the stream, otherwise nothing."""
        if msg.is_error_frame or msg.is_remote_frame:
            return b""
        if (msg.arbitration_id, msg.is_extended_id) != self._rx:
            return b""
        return bytes(msg.data)
