"""Throughput of parser and screen on one core. Run: uv run python bench/bench_terminal.py"""

from __future__ import annotations

import time

from termy.term.parser import Parser
from termy.term.screen import Screen

CASES = {
    "text": b"Hello world 123\r\n",
    "fields": b"\x1b[5;10H\x1b[32m 1234.5\x1b[0m",
}
SIZE = 2_000_000


def measure(data: bytes, chunk: int) -> float:
    parser = Parser(Screen())
    start = time.perf_counter()
    for i in range(0, len(data), chunk):
        parser.feed(data[i : i + chunk])
    return len(data) / (time.perf_counter() - start) / 1e6


for name, piece in CASES.items():
    data = piece * (SIZE // len(piece))
    for chunk in (8, 4096):
        best = max(measure(data, chunk) for _ in range(3))
        print(f"{name:8} {chunk:5}-byte chunks: {best:6.2f} MB/s")
