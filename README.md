# termy

A VT100 terminal with an integrated command line for embedded devices, over PCAN and TCP/IP. Part of the toolsy suite.

**State:** early development. It works over TCP, and over CAN with a real device.

## Requirements
- Windows. From source: Python 3.10 or newer and [uv](https://docs.astral.sh/uv/), which installs the dependencies
  (PySide6-Essentials, python-can). Developed with Python 3.14.
- For CAN: a PEAK adapter with driver and PCAN-Basic (64 bit). Developed with PCAN-Basic 4.7.1 and classic PCAN-USB adapters.

## Start
```
uv sync
uv run termy
```

To try it without a device, start the demo device in a second console and press **Connect** in termy:
```
uv run python tools/demo_device.py
uv run termy examples/demo.termy
```
With two PCAN adapters on one bus, the demo device also works over CAN; press Enter in termy to wake it up:
```
uv run python tools/demo_device.py --can PCAN_USBBUS2
```

### Windows program
```
uv run --group exe pyinstaller --noconfirm tools/termy.spec
```
This builds the folder `dist/termy` with `termy.exe` (about 110 MB). Copy the whole folder to a PC; Python is not needed
there, for CAN the PEAK driver is. Without a console, messages go to `termy.log` in `TERMY_HOME`. The licences of the
included libraries are in `_internal`.

## Projects
A project file (`.termy`, JSON) holds one connection (TCP or CAN), line ending, local echo, terminal settings and the command
catalog. For a second device, make a second project with **Save Project As**.
- **File** menu: new, open, save as, recent projects, project settings, application settings (font, colours also around the
  terminal, cursor, number of history rows). Both have **Restore Defaults**. Host, port, channel and identifiers are in the tool bar.
- termy saves changes by itself. Without an argument it opens the last project. It connects by itself at the start if that
  is set in **File > Settings**.
- Switching asks before it ends a connection, and clears the terminal.

The format is described in `docs/architecture.md` §8. Projects contain no absolute paths and can be copied to another PC.
Settings and the command history are in `TERMY_HOME` (default `%LOCALAPPDATA%\termy`); the history is plain text and
includes passwords.

## Commands
- **Commands > Manage Commands** edits the catalog of the project. The command alone is enough. Import
  adds commands that are not there yet.
- **Commands > Command Sidebar** (also in **View**) shows the catalog by category and the recently used commands, with their
  shortcuts. A double click loads one into the input, **Send** sends it at once. With placeholders, it is loaded instead. Sending
  from here does not change the order.
- A **shortcut** such as `Ctrl+1` or `F9` loads its command into the input, or sends it at once, as set in **File >
  Settings**.
- **Commands > Send Control Character** sends Ctrl+C, Ctrl+D, Ctrl+Z, Esc, Ctrl+S or Ctrl+Q alone, without line ending.
  Ctrl+C on the keyboard always copies.

## Command line
- **Alias:** `start` sends `motor start`. It only counts as the whole line, or with exactly as many words behind it
  as its command has placeholders: `di enable 1` sends `digital_in set enable 1`. `start bootloader` is sent as typed.
- **Placeholders** such as `<name>` have to be filled in before a line is sent. Ctrl+Enter sends any line as typed.
- Click an entry of the history to load it. Nothing is sent by that, nor by choosing a suggestion. Drag to select text in
  the history and copy it with Ctrl+C or the context menu. **View > Command Times** shows when a command was sent: under the
  mouse (default), always, or not at all.

| Key | Function |
|---|---|
| Tab, Shift+Tab | Complete, next or previous suggestion; next placeholder |
| Esc | Close the suggestions and restore the typed text |
| Up, Down | Previous and next command; suggestion, if the list is open |
| Ctrl+R | Search the history |
| Ctrl+D | Add the line, or the last command, to the catalog |
| F1 | All shortcuts |

## Terminal
- Choose TCP in the tool bar, enter host and port and press **Connect** on the left. Type commands in the line at the
  bottom; Enter or **Send** sends them with the line ending of the project (CR by default, **File > Project
  Settings**). A command that could not be sent stays in the line.
- Select with the mouse: drag, double-click (word), triple-click (line), Shift+click (extend). A selection stays while
  the device updates the screen, and copies what is there at that moment.
- **Copy as HTML** in the context menu keeps colours and styles.
- The supported VT100 sequences are listed in `docs/architecture.md` §6.

| Key | Function |
|---|---|
| F6 | Go to the input line; Esc does the same from the terminal |
| Ctrl+L | Clear the terminal (in the input line) |
| Ctrl+C, Ctrl+A | Copy the selection, select the screen (in the terminal) |

**View** menu: show or hide the cursor; show row and column under the mouse, always (the last
ones when the mouse is elsewhere), or not at all.

## Recording and playback
- **Recording** menu: start, pause, stop, take a snapshot, save as. Everything that is received and sent goes to a
  `.termyrec` file in `TERMY_HOME`, also if you don't save it elsewhere. The status bar shows the recorded time.
- **Snapshots** are taken before the device clears the screen, when it has been silent for a second, and after a marker
  sequence; see **File > Project Settings**. They are detected moments, not proof that the device has finished.
- **Open Recording** plays it: play and pause, single events, previous and next snapshot, speed from 0.1x to max, jump with
  the slider, export of all snapshots as text with project and times. It ends the connection, takes the place of the
  tool bar, and nothing can be sent until you close it.
- `examples/demo.termyrec` is a recording of the demo device.
- Recordings contain everything, including passwords. The format is described in `docs/architecture.md` §9.

## CAN
Choose CAN in the tool bar, then channel and bitrate, and press **Connect**. Only one connection, TCP or CAN, is possible
at a time.
- **TX ID** is the identifier of the commands, **RX ID** that of the device's output. Both are hexadecimal, with or without
  0x. "ext" makes an identifier extended (29 bits). Above 0x7FF that happens by itself; if you select it, it stays selected.
  Identifiers used before are in the list; Up and Down go through them, Tab completes. The one of the project is bold.
- **Adapter:** it is recognised by its device ID, because the channel names change when adapters are unplugged. If it is
  missing, termy selects none. Give your adapters different device IDs.
- **Framing:** the payload bytes of the frames are the stream, up to 8 per frame and without padding. Lost frames can't be
  detected, except receive overruns.
- **No answer:** if no device acknowledges a command within half a second, termy discards what is still waiting and says
  so. Otherwise the adapter would send it later, when a device appears.

## CAN bus in the status bar
While CAN is connected, the status bar shows:
- **Bus state:** OK, bus light, bus heavy, error passive or bus off.
- **Bus load** of the last minute, now and the peak.
- **Frames:** sent (TX), received with the RX ID (RX), and all received ones (RX all). Error counters and receive overruns
  are added when there are any.

Move the mouse over it for the rest: a larger load graph with single values, what the numbers mean, **Reset counters** and
**Reset bus**. The shortcut hints are hidden meanwhile; F1 shows them.

At **bus off**, the channel is taken off the bus and waiting commands are discarded. Remove the cause (wiring, termination,
bitrate), move the mouse over the bus state and press **Reset bus**. termy never resets by itself. If the reset does not help,
unplug the adapter and plug it in again.

## If the screen looks wrong
- **Help > Unsupported Sequences** lists what the device sent and termy ignored. The list can be copied.
- **Rows near the top appear near the bottom:** switch off **File > Project Settings > Origin mode**.
- A recording (**Recording > Start**) shows exactly what the device sent.

## Known limitations
- Classic CAN only. PCAN nets are not supported (ADR-003).
- The bus load does not include error frames and repeated frames.
- An adapter can stay in bus-off even after a reset (`docs/pcan.md`).
