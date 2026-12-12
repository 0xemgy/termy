# termy — Architecture

Reasons and alternatives are in [decisions.md](decisions.md), the plan and open questions in
[roadmap.md](roadmap.md), the requirements in [../spec.md](../spec.md), PCAN facts and measurements in
[pcan.md](pcan.md), throughput in [performance.md](performance.md).

Everything described here is implemented. Statements marked **(validate)** are not yet confirmed.

---

## 1. Overview

termy connects to one device at a time, shows its VT100 output on a character grid, and sends command lines to it.

```
 TCP ──── TcpTransport (QTcpSocket) ───────┐
                                           ├── RxChunk ──► Controller
 PCAN ─── CanTransport (reader thread) ────┘                 │   (own channel or net)
            └ CanStreamCodec                                 ├─ 1. Recorder ────► .termyrec
                                                             ├─ 2. Terminal (parser + screen) ──► TerminalWidget
                                                             └─ 3. RefreshDetector ──► snapshot event
 CommandPanel ── resolve ── encode ── transport.send()
 Player (.termyrec) ── RX events ──► Terminal
```

- `Controller` is the only place where transport, terminal and recorder meet.
- The recorder sees each chunk **before** the terminal, so a terminal bug can't lose raw data.
- Playback replaces the transport and feeds the same `Terminal`, so it needs no hardware.

## 2. Modules

```
src/termy/
    __main__.py
    core/                    no Qt
        commands.py          Command, placeholders, catalog, resolution
        history.py           command history, navigation, search
        scripts.py           Script, Step: commands with waits
        completion.py        suggestions: whole commands, and words learned from the history
        files.py             termy home, atomic writing
        project.py           Project, validation, migration
        recording.py         .termyrec writer and reader
        refresh.py           when to take a snapshot
        snapshots.py         a project's snapshots, stored until deleted
    term/                    no Qt
        parser.py            byte parser (state machine)
        screen.py            grid, cursor, modes, scrollback, resize
        selection.py         selected positions and their text
        snapshot.py          screen as data and back
        replay.py            events of a recording applied to a screen
    can/                     no Qt
        bus_load.py          frame length and bus load
        stream.py            CanStreamCodec: frames <-> bytes
    transport/
        base.py              Transport, RxChunk, State
        tcp.py
        can.py               CanTransport: byte stream over a PCAN channel
        pcan.py              channel enumeration, reader thread, bus status
        nets.py              optional PCAN nets: loads their code from a given folder (ADR-026)
    ui/
        can_status.py        bus in the status bar; popup with details, bus-off reset, counter reset
        identifier_box.py    CAN identifier with the ones used before
        connection_dialog.py net, own channel or TCP, and their settings
        main_window.py       window, menus, status bar, hint bar
        shortcuts.py         termy's fixed shortcuts: hint bar and overview
        controller.py        Controller: transport, terminal and recorder meet
        player.py            Player, playback bar
        terminal_widget.py   painting, selection, clipboard
        command_panel.py     history strip, input line, Send button, popup
        script_manager.py    script manager (dialog)
        script_runner.py     sends a script step by step
        command_manager.py   command manager (dialog)
        command_buttons.py   the commands as buttons below the input
        sidebar.py           dock that minimizes to a narrow rail
        snapshot_panel.py    snapshot sidebar: list, view, copy, save, delete
        dialogs.py           project and application settings
        settings.py          application settings in an INI file
tools/demo_device.py         TCP server that behaves like an ECU with a VT100 screen
tools/termy.spec             PyInstaller: the Windows program (ADR-020)
tests/  examples/
```

| Rule (enforced by import-linter) | Reason |
|---|---|
| `core`, `term` and `can` never import Qt | Testable without a GUI |
| `core` imports no other package of termy | Models that everybody may use |
| `term` imports neither `transport`, `can` nor `core` | Spec §22.3 and §22.6 |
| `transport` never imports `ui` or `term` | Transports only know bytes |

## 3. Main data models

Frozen dataclasses with explicit validation. No validation library.

| Model | Fields |
|---|---|
| `RxChunk` | `data: bytes`, `t_ns: int` (monotonic), `frames` (CAN metadata, empty for TCP) |
| `Command` | `command`, `alias`, `description`, `category`, `shortcut` (F1–F12), `enabled`, `shortcut_sends` (None: the setting) |
| `TerminalConfig` | `cols=80`, `rows=23`, `scrollback=2000`, `encoding`, font, colours, cursor |
| `TcpConfig` | `host`, `port`, `timeout_ms`, `auto_reconnect`, `rx_buffer` |
| `CanConfig` | `net` (empty: own channel), `channel`, `device_id`, `bitrate`, `tx_id`, `tx_extended`, `rx_id`, `rx_extended` |
| `Project` | `schema`, `version`, `id` (UUID), `name`, `description`, `terminal`, `transport`, `tcp`, `can`, `line_ending`, `local_echo`, `snapshots`, `commands`, `scripts` |
| `Script`, `Step` | `name`, `repeat` (0: until stopped), `steps`; `command`, `wait_ms` |
| snapshot data | size, cursor, rows as runs of (text, attributes) (`term/snapshot.py`) |
| `Snapshot` | time taken, reason, the snapshot data, whether it is also in a recording, its file (`core/snapshots.py`) |

There are no sessions: one project is one device or connection (ADR-018). Runtime state
(socket, connection state, statistics) lives only in `Controller` and is never persisted.

## 4. Transport interface

```python
class State(Enum):
    DISCONNECTED = auto()
    CONNECTING = auto()
    CONNECTED = auto()


class Transport(QObject):
    received = Signal(object)  # RxChunk
    state_changed = Signal(object)  # State
    error = Signal(str)  # readable text

    def open(self) -> None: ...
    def close(self) -> None: ...
    def send(self, data: bytes) -> bool: ...  # False: nothing was sent; the reason follows in `error`
```

There is **one connection at a time**, TCP or CAN. The transport is chosen in the connection dialog (ADR-027) and can only
be changed while disconnected.

`open`/`close` replace the spec's `connect`/`disconnect`, because those names collide with `QObject`.

**TCP**
- `QTcpSocket` in the GUI thread.
- `setReadBufferSize` gives real back-pressure. If the terminal is slower than the device, TCP flow control slows the
  device down and nothing is lost.
- Data that arrived before the device closed the connection is still delivered.
- Timeout and automatic reconnect (off by default) are settings; their dialog follows in phase 5.

**PCAN** (`PcanChannel`, used by `CanTransport` and by the status bar)
- python-can's `PcanBus` (ADR-002). One reader thread blocks in `recv`, passes frames on in batches of up to 64, publishes
  `BusStats` every 250 ms, and is joined by `close()`.
- **Status frames are switched off**, because python-can delivers them as data ([pcan.md](pcan.md)).
- **Error frames** carry the error counters of the controller, but come by the thousand. After the first one they are
  switched off until the next status update.
- **Bus state** is the PCAN status code. "Error passive" is also derived from a counter of at least 128, because the
  PCAN-USB reports only "heavy" there. Only counters from the current interval count.
- **Receive errors:** python-can raises the same exception for bus-off and overrun, so the status decides. An overrun is
  counted and reading goes on.
- **Nothing waits on the bus** (ADR-017). The adapter would send a waiting command as soon as a device appears.
  - *Not acknowledged:* 0.5 s after sending, if the TX error counter is at least 96 and error frames came in each of the
    last two intervals, the channel is reopened. That discards what is waiting, and the user is told that the command was
    **probably** not received.
  - *Bus-off:* the channel is closed until the user resets. Sending is refused, and the command stays in the input.
- **Bus load** comes from the exact bit length of received and sent frames (up to 50 per update, extrapolated), averaged
  over 1 s. Error frames and repetitions are not included.
- **A lost adapter** is recognised by its status code and closes the channel.
- **The adapter is checked** by its device ID before every opening, also after a reset or a discard. If the channel name
  belongs to another adapter, nothing is opened (ADR-019).
- **Bitrate** is checked against python-can's list, because an unknown value silently becomes 500 kbit/s.
- If queuing fails, e.g. with a full transmit queue, the rest of the command is not sent and the error is shown.

## 5. CAN stream adapter

`CanStreamCodec` is pure Python: `decode(frame) -> bytes` and `encode(bytes) -> list[frame]`. The maximum payload is a
parameter (8 now, 64 for CAN FD later).

**Raw framing, the only one in v1:**
- **RX:** the payloads of all data frames with `rx_id` are concatenated in arrival order. Remote and error frames are
  ignored.
- **TX:** the bytes are cut into frames of up to 8 B with `tx_id`. The DLC is the actual length, without padding: two
  bytes give a 2-byte frame.
- **Identifiers:** RX and TX are each standard or extended, independently. A frame belongs to the stream only if both
  ID and type match. Standard 0x600 and extended 0x600 are different.

**Limits:**
- Raw framing has no sequence numbers, so **lost messages can't be detected**. Only driver overruns and bus errors
  can.
- There is no flow control. A device with a small receive buffer may need a pause between frames.

ISO-TP solves both and needs matching firmware. It is added when a device needs it (ADR-004).

## 6. Terminal

Three layers: **parser** (bytes to actions), **screen** (grid and state), **widget** (painting and selection).

**Parser**
- Our own state machine: ground, escape, CSI, OSC, DCS, ignore. It works on bytes and keeps its state between chunks.
- Unknown sequences are consumed completely and counted, so they never appear as text.
- CAN, SUB and ESC abort a running sequence. Parameters are limited in number and size.
- Printable bytes are decoded with the project's encoding: `utf-8` with replacement (default), `latin-1` or `cp437`.

**Screen**
- Our own grid (ADR-015): two lists per row, characters and attributes. It tracks the rows changed since the last
  paint.
- Every character takes one cell. Wide and combining characters get no special treatment.
- Lines scrolled off a region that starts in row 1 go to the scrollback.
- Resizing keeps the content: rows are dropped below the cursor first, then at the top into the scrollback.
- A device can't change the size (132-column mode is ignored).
- Origin mode is ignored by default (`origin_mode` false, user 2026-12-03), because devices set it and still address the
  whole screen; it is then ignored completely, also when the cursor is restored. Switched on in the project, it is
  followed as on a VT100.
- An unterminated string (OSC, DCS) ends after 4096 bytes.

| Supported | Not supported, consumed silently |
|---|---|
| CR, LF, VT, FF, BS, TAB, BEL, SO/SI | DCS, APC, PM and SOS strings |
| CUU/CUD/CUF/CUB, CNL/CPL, CHA, VPA, CUP/HVP | Mouse and bracketed-paste modes |
| ED, EL, ECH, ICH, DCH, IL, DL, SU, SD | Graphics such as sixel |
| DECSTBM, DECSC/DECRC, CSI s/u, IND, RI, NEL, RIS | Window operations; OSC except the title |
| DECTCEM, DECAWM, DECOM, DECSCNM, IRM, LNM, DECSTR, tab stops | Alternate screen (on demand) |
| SGR: 16 colours, bright, 256, RGB, bold, italic, underline, reverse | Double-width/height lines, blink |
| DEC line drawing | Replies to DSR and DA, unless switched on (ADR-007) |

**Widget**
- Cells have a fixed size and the grid never depends on the window. The widget asks for enough room for all rows and
  columns, as far as the PC's screen allows it; otherwise there are scroll bars and the lowest rows are shown.
- Painting happens at most every 16 ms and only for dirty rows.
- A flood of data can't freeze the window: the TCP transport delivers at most 4096 bytes per event-loop turn.
- Lines have absolute numbers that stay the same when they scroll. View and selection use them. Limit: if a region
  scrolls into the scrollback, the rows below that region change their number and a selection there moves.
- Selection: ADR-012. The status bar shows how many characters are selected and the size in columns × rows.
- The widget shows any `Screen` (`set_model`). Besides the live one, it shows a frozen copy while the display is paused
  (ADR-023), a snapshot from the sidebar (ADR-025), and the screen of a playback. Pause and snapshot are marked by the
  colour of the margin and a banner above the terminal.

## 7. Commands

- **Placeholders** are part of the command text: `digital_in set <name> <value>`. Completion inserts the text and
  selects the first placeholder; Tab moves to the next one. A command with an unfilled placeholder is not sent.
- **Alias resolution** is strict (ADR-006). Ctrl+Enter sends the line verbatim.
- **A command in the catalog wins** over an alias of the same name.
- **Completion** of the first word inserts the actual command, not the alias, so the input always shows what will be
  sent. The history is searched after the catalog. After the first word, the word at the cursor is completed from the
  words that followed the same words before in the history and in the catalog (ADR-022). With one match there is no
  popup.
- **Tab, Shift+Tab, Up and Down** move through the suggestions and preview them in the input. **Enter** with the list
  open takes the suggestion and closes the list; with the list closed it sends what the input shows. **Esc** closes the
  popup and restores the typed text.
- **Buttons and history** share their clicks (ADR-021): left sends, right puts the command into the input. Disabled
  commands are greyed out and never sent from there.
- **Quick add:** Ctrl+D adds the line to the catalog without a dialog. termy can't know whether a command worked, so this
  stays the user's decision.
- **Ctrl+R** searches the history while typing. Enter takes a hit over, a second Enter sends it.
- **History** is per project and stored in termy home, not in the project file (ADR-008). It stores what was sent, each
  time, with the time. Up and Down skip repetitions, search and suggestions show a command once. Histories of older versions
  have no times.
- **Shortcuts** of termy are fixed and listed in `ui/shortcuts.py`. A one-line hint bar shows those of the focused widget;
  Help → Keyboard Shortcuts shows all, with the project's command shortcuts. Commands may only use F1 to F12 (ADR-024).

**Scripts** (ADR-028)
- `ScriptRunner` sends the lines with a single-shot timer, so the window never blocks. The wait counts from sending a step.
- The lines are fixed at the start: aliases resolved, placeholders checked. Changing the script or the catalog meanwhile
  has no effect on a script that is running.
- It ends with the last step, by the user, when a line can't be sent, with any error of the controller, and when the
  connection ends.

## 8. Project file (`.termy`)

One JSON file per project, with stable order and indentation, so it can be versioned in git.

```json
{
  "schema": "termy-project",
  "version": 3,
  "id": "0b0f3c9e-6a0e-4a43-9a52-3d1f3f6c5a11",
  "name": "Motor ECU",
  "terminal": { "cols": 80, "rows": 23, "scrollback": 2000, "encoding": "utf-8", "origin_mode": false },
  "transport": "can",
  "tcp": {
    "host": "127.0.0.1", "port": 2323,
    "timeout_ms": 5000, "auto_reconnect": false, "rx_buffer": 65536
  },
  "can": {
    "channel": "PCAN_USBBUS1", "device_id": 1, "bitrate": 500000,
    "tx_id": "0x600", "tx_extended": false, "rx_id": "0x18DA10F1", "rx_extended": true
  },
  "line_ending": "CR",
  "commands": [
    { "command": "motor start", "alias": "start", "category": "Motor", "shortcut": "F2", "shortcut_sends": true },
    { "command": "motor reset", "enabled": false },
    { "command": "digital_in set <name> <value>" }
  ],
  "scripts": [
    { "name": "Warm up", "repeat": 1, "steps": [
      { "command": "start", "wait_ms": 2000 },
      { "command": "motor stop", "wait_ms": 0 }
    ] }
  ]
}
```

`transport` says which of `tcp` and `can` is used. Defaults are CAN, 250 kbit/s and CR.

- **Missing fields** get their default. **Unknown fields** are kept and written back.
- **Invalid values** are reported with their path and replaced by their default. The project loads but can't connect
  until the file is corrected. The first save keeps the original as `.bak`.
- **Older versions** are migrated step by step, also with a `.bak`. **Newer versions** open read-only. A file that is
  no project at all is never overwritten.
- The connection settings are stored with OK in their dialog. Invalid input in the tab that is not chosen is ignored.
- `can.net` names a PCAN net. Without it, `channel` and `bitrate` are used.
- A script with an invalid step is left out as a whole.
- termy saves by itself after every change. Without an argument it opens the last project, or `default.termy` in termy
  home.
- The defaults up to version 2 were TCP, 500 kbit/s and CRLF. The migration writes them where they are missing, so that
  nothing changes silently.
- Version 1 had sessions. Its active session becomes part of the project; the others are only left in the `.bak`.
- **Save As** makes a project of its own, with a new id and therefore its own, empty history.
- Commands are exported and imported as `termy-commands` JSON; a whole project can be imported, too.
- Saving is atomic (temporary file plus `os.replace`).
- `enabled`, `shortcut_sends`, `snapshots.in_sidebar`, `can.net` and `scripts` are written only when they differ from the default, so the
  version stays 3 and older termy keeps them as unknown fields.
- The CAN identifiers shown in bold are those loaded with the project. Saving doesn't change them.
- `PCAN_USBBUS1` can mean another adapter after plugging in again. The adapter is found by `device_id` if that is unique
  among the connected ones, otherwise by `channel` (ADR-019).

Switching the project asks before it ends a connection, and clears the terminal.

Settings (font, colours, cursor, history rows, command times, recent projects, window) use `QSettings` with an INI file in termy home:
`TERMY_HOME`, default `%LOCALAPPDATA%\termy` (ADR-009).

## 9. Recording (`.termyrec`)

JSON Lines: one header, then one event per line, written from the start and flushed every second. After a crash of
termy, at most the last second is missing; an incomplete last line is left out when reading. Recordings are written to
`recordings` in termy home and never overwrite a file.

```
{"schema":"termy-rec","version":1,"started":"2026-12-02T09:14:03.123+00:00","project":{"id":"...","name":"Motor ECU"},
 "transport":"can PCAN_USBBUS1, 500 kbit/s","terminal":{"cols":80,"rows":23},"encoding":"utf-8"}
{"t":0,"e":"state","encoding":"utf-8","screen":{...},"parser":{...}}
{"t":1532000,"e":"rx","d":"\u001b[2J\u001b[1;1HMotor","can":[["0x601",false,183.0021,"1b5b324a1b5b313b"],...]}
{"t":2210455,"e":"tx","d":"motor start\r\n"}
{"t":2950000,"e":"snap","why":"idle","screen":{...}}
```

- `t` is nanoseconds since the start (monotonic), without pauses. `d` maps each byte to the code point of the same value
  (latin-1), which is lossless and readable. `can` lists identifier, extended, time stamp of the adapter and payload.

| Event | Meaning | Changes the screen |
|---|---|---|
| `state` | Complete state of screen and parser; at the start and after a pause | yes |
| `rx`, `echo` | Received data, local echo | yes |
| `resize`, `clear`, `parser` | By the user; a new parser after connecting or changing the encoding | yes |
| `tx` | Sent data | no |
| `snap` | Snapshot with its reason (`manual`, `idle`, `marker`, `clear`) and the local time `at` | no |
| `pause`, `resume`, `link` | Pause; state of the connection | no |

- **Exactness:** everything that changes the screen is recorded, and a state contains also what is not visible (modes, scroll
  region, a sequence or character that is still incomplete). A replay therefore ends on the same screen. A property test
  checks this for random data. The scrollback from before the start is not part of it.
- **A command that was sent only in part** over CAN is not recorded as `tx`.
- **Playback** runs on a screen of its own, through the same parser. It ends the connection after asking, and nothing can be
  sent meanwhile. Speed only changes the timer. Stepping goes to the next event that can change the screen. Jumping back
  replays from the start.
- **Snapshots** are shown from the file, because one before a clear lies in the middle of an event.
- **Damaged** lines are skipped with a message; a damaged event ends the playback with a message.

**Refresh detection** (ADR-011, settings in the project) takes snapshots before the device clears the screen (ED 2, ED 0 in
the first cell, RIS; at most every 100 ms), once the screen has been without new data for a time, and exactly at the end of a
marker sequence. Automatic ones are left out if the screen is empty or unchanged. They are labelled with their reason, never
as complete.

**Snapshots outside recordings** (ADR-025): Take Snapshot always stores the screen as shown in
`termy home\snapshots\<project id>\<YYYYMMDD-HHMMSS-ffffff>.json` (`termy-snapshot`, version 1, with time, reason, whether it
is also in a recording, and the snapshot data). Automatic snapshots of a recording are stored there too, unless the project
switches it off. The snapshot sidebar lists them, newest first; copied or saved, they become text or HTML.

## 10. Risks

| Risk | Answer |
|---|---|
| A command reaches the device much later than sent, because the adapter keeps retrying, also during bus-off | Nothing waits on the bus (§4) |
| Reset does not free every adapter from bus-off | Adapter ID 255 does not reset its controller when reopened; re-plugging |
| python-can hides PCAN details (error codes, status frames, bitrate fallback) | Handled in §4; replacing it with PEAK's binding stays possible |
| The real device is untested | Hardware checklist in phase 4 |
| Two adapters with the same device ID can't be told apart | Give them different IDs with PEAK's tools; ADR-019 |
| Fast TCP data overloads the parser | Time budget and back-pressure |
| Another program or a net owns the channel | Shown as in use in the channel list; clear error on connect |
| Long recordings are slow to fast-forward | Snapshots display without replay; optimise only if it hurts in practice |
