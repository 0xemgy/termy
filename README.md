# termy

[![CI](https://github.com/0xemgy/termy/actions/workflows/ci.yml/badge.svg)](https://github.com/0xemgy/termy/actions/workflows/ci.yml)
[![Coverage](https://raw.githubusercontent.com/0xemgy/termy/python-coverage-comment-action-data/badge.svg)](https://github.com/0xemgy/termy/tree/python-coverage-comment-action-data)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A VT100 terminal with an integrated command line for embedded devices, over PCAN and TCP/IP. Part of the toolsy suite.

**State:** early development. It works over TCP, and over CAN with a real device.

## Requirements
- Windows. From source: Python 3.11 or newer and [uv](https://docs.astral.sh/uv/), which installs the dependencies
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
This builds the folder `dist/termy` with `termy.exe` (about 110 MB). [Inno Setup](https://jrsoftware.org/isinfo.php) makes an
installer of it, `dist/termy-<version>-setup.exe`. It comes as a [Packsy](https://github.com/0xemgy/packsy) package in
`tools/inno_setup`, so it need not be installed:
```
packsy install
tools\inno_setup\ISCC.exe tools\termy.iss
```
It installs termy for the current user, without administrator rights, with an entry in the start menu and, if selected, a
desktop icon and `.termy` files opening with termy. Running a newer one updates termy. Uninstalling keeps settings and
projects. It is not signed, so Windows may warn. The folder also works without installing: copy all of it.

Python is not needed on the other PC, for CAN the PEAK driver is. Without a console, messages go to `termy.log` in `TERMY_HOME`. The
licences of the included libraries are in `_internal`.

## Projects
A project file (`.termy`, JSON) holds one connection (TCP or CAN), line ending, terminal settings, the command
catalog and the scripts. For a second device, make a second project with **Save Project As**.
- **File** menu: new, open, recent projects, save, save as.
- **Configuration > Settings** has the settings of the project (tabs Project and Terminal) and, for all projects,
  the tabs Appearance (font, colours, cursor, visible rows of the command history) and General (connecting at the start). **Restore Defaults** is
  about the tab that is shown. Host, port, timeout, reconnecting, net, channel and identifiers are in
  **Connection > Settings**.
- termy saves changes by itself. Without an argument it opens the last project. It connects by itself at the start if the
  project has a connection; **Configuration > Settings**, tab General, can switch that off.
- Switching asks before it ends a connection, and clears the terminal.

The format is described in `docs/architecture.md` §8. Projects contain no absolute paths and can be copied to another PC.
Settings and the command history are in `TERMY_HOME` (default `%LOCALAPPDATA%\termy`); the history is plain text and
includes passwords.

## Commands
- **Configuration > Commands** edits the catalog of the project. The command alone is enough. Import adds commands that are
  not there yet. Rows can be dragged with the mouse. Ctrl+X, Ctrl+C, Ctrl+V, Del, Ctrl+D (duplicate), Alt+Up, Alt+Down,
  Ctrl+Z and Ctrl+Y work as well, also from the context menu. Pasted lines of text become commands; an alias can be before a
  tab.
- The commands are buttons at the bottom of the window, in the order of the catalog, with their key, e.g. `start (F1)`.
  **A left click sends a command, a right click puts it into the input**; with placeholders, it is always put into the
  input. Without commands there are no buttons.
- **F1 to F12** belong to the first twelve commands. A key sends its command at once; without the check mark **F key sends**
  in the command manager, it puts the command into the input. termy itself uses only Ctrl+F3 (connect) and Ctrl+F4 (disconnect).

## Scripts
A script sends several commands one after the other, with a wait after each.
- **Configuration > Scripts** creates, changes, duplicates and deletes them. Each step has a command (aliases work, the
  catalog is suggested while typing) and the wait after it in milliseconds. **Repeat** runs the script several times, or
  until you stop it. Scripts are saved in the project.
- The **Scripts** menu starts them while a connection is open, one at a time. The status bar shows the step and has a
  **Stop** button. You can send other commands meanwhile.
- A placeholder without a value is reported before anything is sent. Any error ends the script: a command that could not be
  sent or was not acknowledged, bus off, a lost connection. termy doesn't wait for the answers of the device.
- Commands of a script are added to the history, marked with ►.

## Command line
- **Alias:** `start` sends `motor start`. It only counts as the whole line, or with exactly as many words behind it
  as its command has placeholders: `di enable 1` sends `digital_in set enable 1`. `start bootloader` is sent as typed.
- **Placeholders** such as `<name>` have to be filled in before a line is sent. Ctrl+Enter sends any line as typed.
- **History:** the rows above the input show the commands sent, newest at the bottom; scroll for older ones. As with the
  buttons, a left click sends, a right click puts the command into the input. Drag to select text and copy it with
  Ctrl+C. The command under the mouse is highlighted. Beside the commands, a right click offers **Clear Command History**
  and **Clear Script Commands Only**.
  On the right is when a command was sent, with the date if it was not today, and only the
  date if it was in another year (the tooltip has all of it); ► marks commands that a script sent.
- Errors are red rows in the history, below the command they are about. They are not stored and can't be sent.
- The window is as large as its content: columns, rows, font, rows of the history and command buttons. If that doesn't fit on
  the screen, it can be resized.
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

**Help > Keyboard Shortcuts** lists all of them, with the keys of the project's commands.

## Terminal
- Enter host and port in **Connection > Settings**, tab TCP/IP, and press **Connect** there. Afterwards **Connection >
  Connect** is enough. Type commands in the line at the bottom; Enter or **Send** sends them with the line ending of the project (CR by default,
  **Configuration > Settings**). A command that could not be sent stays in the line.
- Select with the mouse: drag, double-click (word), triple-click (line), Shift+click (extend). A selection stays while
  the device updates the screen, and copies what is there at that moment.
- **Clear Selection** (right click) blanks the selected text; the rest stays where it is, and the device can write there again.
  A click into the terminal only ends the selection.
- **Copy as HTML** (right click) keeps colours and styles. The status bar shows how many characters
  are selected, the row and column under the mouse, and the size of the terminal; a click on the size changes it.
- **Pause Display** (Pause key, or right click in the terminal or the input) freezes what you see, to read or select it. The device's output keeps arriving and
  is recorded; you see it after resuming. The status bar shows the pause, with a button to resume.
- The supported VT100 sequences are listed in `docs/architecture.md` §6.

| Key | Function |
|---|---|
| Esc | Go to the input line (in the terminal) |
| Ctrl+L | Clear the terminal |
| Ctrl+C, Ctrl+A | Copy the selection, select the screen (in the terminal) |
| Pause | Pause and resume the display |

## Snapshots
- **Snapshots > Take Snapshot** keeps the screen as you see it, with its colours, and copies it to the clipboard as text
  and HTML. No recording is needed; during one, the snapshot is recorded too.
- The **Snapshots** menu lists the project's snapshots, newest first. Click one to see it full size in the terminal; Esc or
  **Live** returns. The one that is shown can be copied, saved as `.txt` or `.html`, and deleted. They are kept in
  `TERMY_HOME\snapshots` until you delete them.
- It also works while you look at a recording. The snapshot then names the file and the time in the recording; a recording that
  is running doesn't get it.
- Snapshots that older versions took by themselves during a recording are in the submenu **From Recordings**.

## Recording and playback
- **Recording** menu: start, pause, stop, save as, open a recording. Everything that is received and sent goes to a
  `.termyrec` file in `TERMY_HOME`, also if you don't save it elsewhere. The status bar shows the recorded time.
- A snapshot that you take during a recording is in the recording too. termy takes none by itself.
- **Open Recording** plays it: play and pause, single events, previous and next snapshot, speed from 0.1x to max, jump with
  the slider, export of all snapshots as text with project and times. A connection, a running script and
  a running recording go on in the background; you can't send anything until you close the playback.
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

## Connection and CAN bus in the status bar
The status bar shows CAN or TCP/IP, whether termy is connected, and what was sent (TX) and received (RX): frames for CAN, RX
only with the RX ID, and bytes for TCP. For CAN there are also the bus state and the bus load in percent. Move the mouse over
them for the rest:
- **Connection:** to what. For TCP also since when, and the receive rate. TCP has no load in
  percent, because it has no fixed bitrate.
- **CAN bus:** peak load and a graph of the last minute, all received frames (RX all), error counters, receive overruns, **Reset counters** and **Reset bus**. The tooltip of a row says what it means.

Frames that were lost because of an overrun are also reported in the command history.

At **bus off**, the channel is taken off the bus and waiting commands are discarded. Remove the cause (wiring, termination,
bitrate), move the mouse over the bus state and press **Reset bus**. termy never resets by itself. If the reset does not help,
unplug the adapter and plug it in again.

## If the screen looks wrong
- **Help > Unsupported Sequences** lists what the device sent and termy ignored. The list can be copied.
- Origin mode (DECOM) is not supported: devices set it and still address the whole screen.
- A recording (**Recording > Start Recording**) shows exactly what the device sent.

## Known limitations
- Classic CAN only.
- The bus load does not include error frames and repeated frames.
- An adapter can stay in bus-off even after a reset (`docs/pcan.md`).

## License
[MIT](LICENSE). The Windows program also contains libraries with their own licences, e.g. PySide6 and python-can (LGPL).
