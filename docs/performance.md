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

## Start
From creating the process until the window is visible and answers, 2026-12-12, Windows program on the development PC, old and
new started alternately, 12 starts each after a warm-up. The PC was busy, so the values scatter.

| | Median | Fastest |
|---|---|---|
| Before | 1714 ms | 1353 ms |
| After | 628 ms | 507 ms |

What took the time, and what has to stay that way (`tests/test_start.py` covers the first and the last, except for symbols):
- **Substitute fonts, about 0.7 s.** Qt 6.12 loads all of them once a font with several families or a style hint is measured, or
  a character that the font doesn't have. So `ui/fonts.py` names one installed family, and buttons with symbols use Segoe UI
  Symbol. A new symbol that is visible at the start can bring the delay back; a profile then shows a single slow Qt call,
  e.g. `addToolBar`.
- The delay is not gone but postponed: the first ⏸ or 📷 in the status bar still causes it once (0.3 to 0.5 s).
- **python-can, about 0.2 to 0.4 s.** It is imported where it is needed, and in the background once the window is shown.
