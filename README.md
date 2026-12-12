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

To try it without a device, start the demo device in a second console and choose **Connection > Connect** in termy:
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
there, for CAN the PEAK driver is. If you pass it on as a zip, unpack it first: started from inside the zip, Windows
unpacks every file at each start, which is slow. Without a console, messages go to `termy.log` in `TERMY_HOME`. The
licences of the included libraries are in `_internal`.

## Projects
A project file (`.termy`, JSON) holds one connection (TCP or CAN), line ending, local echo, terminal settings, the command
catalog and the scripts. For a second device, make a second project with **Save Project As**.
- **File** menu: new, open, recent projects, save, save as, project settings. Application settings (font, colours also
  around the terminal, cursor, number of history rows) are in **View > Settings**. Both have **Restore Defaults**. Host,
  port, net, channel and identifiers are in **Connection > Settings**.
- termy saves changes by itself. Without an argument it opens the last project. It connects by itself at the start if that
  is set in **View > Settings**.
- Switching asks before it ends a connection, and clears the terminal.

The format is described in `docs/architecture.md` §8. Projects contain no absolute paths and can be copied to another PC.
Settings and the command history are in `TERMY_HOME` (default `%LOCALAPPDATA%\termy`); the history is plain text and
includes passwords.

## Commands
- **Configuration > Commands** edits the catalog of the project. The command alone is enough. A command can be disabled: it
  stays in the catalog but is greyed out and not offered. Import adds commands that are not there yet.
- The commands are buttons at the bottom of the window, in the order of the catalog, with their shortcut, e.g. `start (F1)`.
  **A left click sends a command, a right click puts it into the input**; with placeholders, it is always put into the
  input. Without commands there are no buttons.
- A **shortcut** is one of F1 to F12. It sends its command at once or puts it into the input, as set for the command in
  the command manager; without that, as set in **View > Settings**. termy itself uses only Ctrl+F3 (connect) and
  Ctrl+F4 (disconnect).

## Scripts
A script sends several commands one after the other, with a wait after each.
- **Configuration > Scripts** creates, changes, duplicates and deletes them. Each step has a command (aliases work, the
  catalog is suggested while typing) and the wait after it in milliseconds. **Repeat** runs the script several times, or
  until you stop it. Scripts are saved in the project.
- The **Scripts** menu starts them while a connection is open, one at a time. The status bar shows the step and has a
  **Stop Script** button. You can send other commands meanwhile.
- A placeholder without a value is reported before anything is sent. Any error ends the script: a command that could not be
  sent or was not acknowledged, bus off, a lost connection. termy doesn't wait for the answers of the device.
- Commands of a script are not added to the history.

## Command line
- **Alias:** `start` sends `motor start`. It only counts as the whole line, or with exactly as many words behind it
  as its command has placeholders: `di enable 1` sends `digital_in set enable 1`. `start bootloader` is sent as typed.
- **Placeholders** such as `<name>` have to be filled in before a line is sent. Ctrl+Enter sends any line as typed.
- **History:** the rows above the input show the commands sent, newest at the bottom; scroll for older ones. As with the
  buttons, a left click sends, a right click puts the command into the input. Drag to select text and copy it with
  Ctrl+C. **View > Command Times** shows when a command was sent: under the mouse (default), always, or not at all.
- **Completion:** the first word is completed to a whole command from the catalog and the history. After it, each word
  is completed from what you sent before after the same words, e.g. `dio set l` offers `led1`. Enter takes the
  suggestion; a second Enter sends.

| Key | Function |
|---|---|
| Tab, Shift+Tab | Complete, next or previous suggestion; next placeholder |
| Enter | Take the suggestion, if the list is open; otherwise send |
| Esc | Close the suggestions and restore the typed text |
| Up, Down | Previous and next command; suggestion, if the list is open |
| Ctrl+R | Search the history |
| Ctrl+D | Add the line, or the last command, to the catalog |

**Help > Keyboard Shortcuts** lists all of them, with the shortcuts of the project's commands.

## Terminal
- Enter host and port in **Connection > Settings**, tab TCP/IP, and press **Connect** there. Afterwards **Connection >
  Connect** is enough. Type commands in the line at the bottom; Enter or **Send** sends them with the line ending of the project (CR by default, **File > Project
  Settings**). A command that could not be sent stays in the line.
- Select with the mouse: drag, double-click (word), triple-click (line), Shift+click (extend). A selection stays while
  the device updates the screen, and copies what is there at that moment.
- **Copy as HTML** (**Edit** menu or context menu) keeps colours and styles. The status bar shows how many characters
  are selected, and the size of the terminal.
- **View > Pause Display** (Pause key) freezes what you see, to read or select it. The device's output keeps arriving and
  is recorded; you see it after resuming. A coloured frame and a banner show the pause.
- The supported VT100 sequences are listed in `docs/architecture.md` §6.

| Key | Function |
|---|---|
| Esc | Go to the input line (in the terminal); **View > Go to Input** does the same from anywhere |
| Ctrl+L | Clear the terminal (in the input line) |
| Ctrl+C, Ctrl+A | Copy the selection, select the screen (in the terminal) |
| Pause | Pause and resume the display |

**View** menu: show or hide the cursor; show row and column under the mouse, always (the last
ones when the mouse is elsewhere), or not at all.

## Snapshots
- **Tools > Take Snapshot** (or **Take** in the snapshot sidebar) keeps the screen as you see it, with its colours, and
  copies it to the clipboard as text and HTML. No recording is needed; during one, the snapshot is recorded too.
- **View > Snapshot Sidebar** (Ctrl+B) lists the project's snapshots, newest first, with a search. Click one to see it full size in
  the terminal; Esc or **Back to Live** returns. Selected snapshots can be copied as text or HTML, saved as `.txt` or
  `.html`, and deleted. They are kept in `TERMY_HOME\snapshots` until you delete them.
- Snapshots that a recording takes by itself are listed too (filter **Automatic**), unless **File > Project Settings**
  switches that off.

## Recording and playback
- **Tools** menu: start, pause, stop, save as, open a recording. Everything that is received and sent goes to a
  `.termyrec` file in `TERMY_HOME`, also if you don't save it elsewhere. The status bar shows the recorded time.
- **Snapshots** are taken before the device clears the screen, when it has been silent for a second, and after a marker
  sequence; see **File > Project Settings**. They are detected moments, not proof that the device has finished.
- **Open Recording** plays it: play and pause, single events, previous and next snapshot, speed from 0.1x to max, jump with
  the slider, export of all snapshots as text with project and times. It ends the connection, and nothing can
  be sent until you close it.
- `examples/demo.termyrec` is a recording of the demo device.
- Recordings contain everything, including passwords. The format is described in `docs/architecture.md` §9.

## CAN
**Connection > Settings**, tab PCAN, then **Connect**. Only one connection, TCP or CAN, is possible at a time.
- **Adapter and bitrate:** through PCAN-Basic. The adapter then belongs to termy alone; it can't be opened while a PCAN net
  uses it.
- **PCAN net** (optional): only offered if termy is started with the folder of an extension that is not part of termy:
  `termy --pcan-nets FOLDER`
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
**Reset bus**. The shortcut hints are hidden meanwhile.

At **bus off**, the channel is taken off the bus and waiting commands are discarded. Remove the cause (wiring, termination,
bitrate), move the mouse over the bus state and press **Reset bus**. termy never resets by itself. If the reset does not help,
unplug the adapter and plug it in again.

## If the screen looks wrong
- **Tools > Unsupported Sequences** lists what the device sent and termy ignored. The list can be copied.
- **Origin mode** is off by default, because devices set it and still address the whole screen. If a device really uses
  it (rows inside a scroll region appear at the top), switch it on in **File > Project Settings**.
- A recording (**Tools > Start Recording**) shows exactly what the device sent.

## Known limitations
- Classic CAN only.
- The bus load does not include error frames and repeated frames.
- An adapter can stay in bus-off even after a reset (`docs/pcan.md`).
