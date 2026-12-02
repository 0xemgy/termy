# Performance

**Target:** a fully loaded 1 Mbit/s classic CAN bus (at most about 72 kB/s of payload) must not need more than a
fraction
of a core. Parser and screen must not be slower than pyte, the package they replace.

## Parser and screen
`uv run python bench/bench_terminal.py`, best of 3, one core, i5-1135G7, Python 3.14.2, 2026-12-02. The laptop ran at
about half its speed of the morning, so compare only values of the same run.

| Data | Chunk | termy | pyte 0.8.2 |
|---|---|---|---|
| Text | 8 B | 0.41 MB/s | 0.16 MB/s |
| Text | 4096 B | 0.60 MB/s | 0.18 MB/s |
| Positioned, coloured fields | 8 B | 0.31 MB/s | 0.26 MB/s |
| Positioned, coloured fields | 4096 B | 0.55 MB/s | 0.33 MB/s |

termy and pyte were measured a few minutes apart, not interleaved.

## Whole application
1 MB (`flood 1000`) from the demo device over loopback into the real window, 2026-12-02, one run: 1.5 s = 0.68 MB/s. A
10 ms timer in the GUI thread was never delayed by more than 29 ms (median 14 ms).
