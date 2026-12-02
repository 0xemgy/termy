from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from termy.can.bus_load import BusLoad, frame_bits


@given(st.integers(0, 0x7FF), st.binary(max_size=8))
def test_standard_frame_is_within_the_stuffing_limits(can_id: int, data: bytes) -> None:
    n = 8 * len(data)
    bits = frame_bits(can_id, False, False, len(data), data)
    assert 47 + n <= bits <= 47 + n + (34 + n - 1) // 4


@given(st.integers(0, 0x1FFFFFFF), st.binary(max_size=8))
def test_extended_frame_is_within_the_stuffing_limits(can_id: int, data: bytes) -> None:
    n = 8 * len(data)
    bits = frame_bits(can_id, True, False, len(data), data)
    assert 67 + n <= bits <= 67 + n + (54 + n - 1) // 4


def test_remote_frame_has_no_data_bits() -> None:
    assert frame_bits(0x555, False, True, 8, b"") < frame_bits(0x555, False, False, 8, b"\x55" * 8) - 50


def test_stuffing_is_counted() -> None:
    assert frame_bits(0x555, False, False, 8, bytes(8)) > frame_bits(0x555, False, False, 8, b"\x55" * 8)


def test_load_is_averaged_over_the_window() -> None:
    load = BusLoad(bitrate=1000, window=2)
    bits = frame_bits(1, False, False, 0, b"")
    load.add(1, False, False, 0, b"")
    assert load.tick(1.0) == bits / 1000
    assert load.tick(1.0) == bits / 2000
    assert load.tick(1.0) == 0.0


def test_load_of_many_frames_is_extrapolated_and_limited() -> None:
    load = BusLoad(bitrate=1_000_000)
    for _ in range(1000):
        load.add(1, False, False, 8, b"\x55" * 8)
    want = 1000 * frame_bits(1, False, False, 8, b"\x55" * 8) / 1_000_000
    assert abs(load.tick(1.0) - want) < 1e-9
    for _ in range(100_000):
        load.add(1, False, False, 8, b"\x55" * 8)
    assert load.tick(1.0) == 1.0
