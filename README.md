# termy

A VT100 terminal with an integrated command line for embedded devices, over PCAN and TCP/IP. Part of the toolsy suite.

**State:** early development. The terminal works over TCP. Over CAN, only the bus panel exists so far.

## Requirements
- Windows, Python 3.10 or newer, [uv](https://docs.astral.sh/uv/).
- For CAN: a PEAK adapter with driver and PCAN-Basic. Developed with PCAN-Basic 4.7.1 and classic PCAN-USB adapters.

## Start
```
uv sync
uv run termy
```

To try it without a device, start the demo device in a second console and press **Connect** in termy:
```
uv run python tools/demo_device.py
```

## Terminal
- Enter host and port in the tool bar and press **Connect**. Type commands in the line at the bottom; Enter sends them
  with the chosen line ending. A command that could not be sent stays in the line.
- Select with the mouse: drag, double-click (word), triple-click (line), Shift+click (extend). A selection stays while
  the
  device updates the screen, and copies what is there at that moment.

| Key | Function |
|---|---|
| F6 | Go to the input line; Esc does the same from the terminal |
| Ctrl+L | Clear the terminal (in the input line) |
| Ctrl+C, Ctrl+A | Copy the selection, select the screen (in the terminal) |

## CAN bus panel
Choose channel and bitrate and press **Connect**. The panel shows:
- **Bus state:** OK, bus light, bus heavy, error passive or bus off.
- **Bus load** with its peak and the last minute. Hover over the curve for single values.
- **Error counters** of the controller while errors occur, numbers of frames, and receive overruns.

After **bus off**, remove the cause (wiring, termination, bitrate) and press **Reset bus**. termy never resets by
itself.
If the reset does not help, unplug the adapter and plug it in again.

## Known limitations
- Classic CAN only.
- The bus load does not include error frames and repeated frames.
- An adapter can stay in bus-off even after a reset (`docs/pcan.md`).
