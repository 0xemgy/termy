# Architecture Decision Records

Format: each ADR has a status, the decision, the reasons and, where useful, alternatives and consequences.
Statuses:
- **Accepted**: agreed and binding.
- **Proposed**: waiting for the user's review or a validation step.
- **Superseded**: replaced by a later ADR. Superseded ADRs are kept, never deleted.


| ADR | Title | Status |
|---|---|---|
| 001 | Own byte parser, grid from `pyte.Screen` | Superseded by 015 |
| 002 | python-can for PCAN | Accepted |
| 003 | No PCAN net support | Superseded by 026 |
| 004 | Raw CAN framing only, behind a codec | Accepted |
| 005 | One process, one reader thread for CAN | Accepted |
| 006 | Strict alias resolution; completion inserts the actual command | Accepted |
| 007 | The terminal is display-only; device queries are not answered by default | Accepted |
| 008 | One JSON file per project; machine state stays outside | Accepted; sessions superseded by 018 |
| 009 | QSettings as INI in termy home | Accepted |
| 010 | Recording as JSON Lines, raw events first | Accepted |
| 011 | Four refresh detectors instead of five | Superseded by 038 |
| 012 | A selection belongs to positions, not to content | Accepted |
| 013 | One package, plotty's tooling | Accepted |
| 014 | Vertical slices instead of the spec's stage order | Accepted |
| 015 | Own screen as well, no pyte | Accepted |
| 016 | Bus status, bus load and bus-off reset by the user | Accepted |
| 017 | Nothing waits on the bus | Accepted |
| 018 | No sessions | Accepted |
| 019 | An adapter is identified by its device ID | Accepted |
| 020 | Windows program with PyInstaller, as a folder | Accepted |
| 021 | One click semantics: a left click sends, a right click inserts | Accepted; sidebar superseded by 029 |
| 022 | Completion learns words from the history; Enter accepts a suggestion | Accepted |
| 023 | Display pause through a frozen copy of the screen | Accepted |
| 024 | F1 to F12 belong to the commands | Accepted; Ctrl+F3 and Ctrl+F4: 027 |
| 025 | Snapshots per project, kept until deleted, in their own sidebar | Accepted |
| 026 | PCAN nets only with an option, otherwise PCAN-Basic | Accepted |
| 027 | The connection is in the menu and a dialog, not in a tool bar | Accepted |
| 028 | Scripts: commands with waits, stored in the project | Accepted |
| 029 | Commands as buttons at the bottom, no command sidebar | Accepted |
| 030 | An installer for the Windows program | Accepted |
| 031 | Nothing that comes and goes changes the layout | Accepted |
| 032 | The content determines the size of the window | Accepted |
| 033 | The history shows more and is easier to use | Accepted |
| 034 | No origin mode | Accepted |
| 035 | Fewer settings, no sidebar | Accepted |
| 036 | The connection goes on during a playback | Accepted |
| 037 | Quiet status bar, one settings window, fewer menus | Accepted |
| 038 | No local echo, no choice of encoding, only manual snapshots | Accepted |
| 039 | Python 3.11 or newer | Accepted |
| 040 | Inno Setup as a Packsy package | Accepted |

## Deviations from the spec

| Spec | Deviation | ADR |
|---|---|---|
| §3.3 prefer a package | Own parser and screen | 015 |
| §4 preserve spaces | Trailing blanks of a line are trimmed when copying | 012 |
| §5.4, §6.2 alias handling | Stricter, so a device command is never altered | 006 |
| §6, §7 placeholders "for future extensibility" | In v1, because §5.1 asks for them | 006 |
| §8 `connect`/`disconnect` | Named `open`/`close`; the names collide with `QObject` | – |
| §9.3 CAN FD | Prepared, not in v1 | 004 |
| §11 detect lost messages | Not possible with raw framing; only overruns and bus errors | 004 |
| §6.2 example: `sta` suggests `stop` | Not suggested; `motor stop` doesn't contain `sta` | – |
| §2 resize the relative panel heights | The command line is as high as it has to be, the terminal takes the rest (user, 2026-12-02) | – |
| §6.2 shortcuts for commands | Only F1 to F12. Loading or sending is chosen per command, with a setting as the default (user, 2026-12-02 and 2026-12-03) | 024 |
| §6.2 shortcuts of termy | Fixed, from one list; the overview and Go to Input have none (user, 2026-12-03) | 024 |
| §13 colour palette | Text and background colour; the 16 ANSI colours are fixed | – |
| §5.2 no duplicate consecutive commands | Every sent command is stored, with its time (user, 2026-12-02); Up and Down skip repetitions | – |
| §8 send control characters | Removed; not needed (user, 2026-12-03) | – |
| §12 sessions | None; a project is one device or connection | 018 |
| §14.2 recording of dirty regions | Left out; the raw events already contain it | 010 |
| §14.3 detecting a complete screen; §5.1 and §12.3 local echo | Left out: snapshots are only manual, text is UTF-8 | 038 |
| §17 structure, §20 order | Fewer files; different order | 013, 014 |

Conflicts inside the spec, and how they are resolved:
- **§7 "Enter executes the selected command" and §5.4 "do not execute commands when selecting suggestions":** with the
  list of suggestions open, Enter takes the selected one into the input and closes the list; a second Enter sends
  (ADR-022, replaces the earlier resolution "Enter sends what the input shows").
- **§5.4 "resolve an alias" and "allow sending arbitrary commands":** strict resolution, and Ctrl+Enter sends verbatim
  (ADR-006).

---

## ADR-001: Own byte parser, grid from `pyte.Screen`
**Status:** Superseded by ADR-015, 2026-12-02.

**Decision**
- Write our own parser (estimated 250 lines) and use a subclass of `pyte.Screen` as the grid.

**Why**
- pyte is the established package; a web search showed no better maintained alternative. Except for resizing, its grid
  passed our probes. Its parser did not (pyte 0.8.2, measured):

| Input | Result in pyte |
|---|---|
| `ESC[;;;;H`, `ESC[1;2P`, `ESC[1;2;3r`, `ESC[?3;4n` | `TypeError`; the rest of the chunk is not processed |
| ESC inside a CSI sequence | The second sequence is printed as text |
| DCS and APC strings, `ESC[!p`, `ESC[=c`, `ESC[38:5:1m` | Partly printed as text |
| `ESC[2S`, `ESC[1T`, `ESC[s`/`ESC[u`, `ESC[?1049h` | Ignored |
| Resize to fewer rows | The cursor can stay outside the grid |

- Garbage on the screen and lost data violate spec §3.3. The parser is one closed loop and can't be repaired by
  subclassing, whereas the missing grid functions can.

**Alternatives**
- pyte as is: rejected, see the table.
- Everything ourselves: repeats the half that works. It remains the fallback if the subclass gets awkward.
- pyavt (bindings to asciinema's avt): its README says it has no automated tests yet.

## ADR-002: python-can for PCAN
**Status:** Accepted, 2026-12-02.

**Decision**
- Use python-can 4.x instead of PEAK's `PCANBasic.py` directly.

**Why**
- It contains PEAK's binding, waits on Windows events instead of polling, and enumerates through
  `PCAN_ATTACHED_CHANNELS`.
- Its `virtual` bus allows realistic tests without hardware or hand-written mocks.
- Tested with two adapters on 2026-12-02 ([pcan.md](pcan.md)): content, IDs, order and throughput are correct.

**Consequences**
- Three small extra dependencies.
- Four weaknesses were found on hardware. They need workarounds (architecture §4): status messages arrive as data,
  error frames flood the reader, an unknown bitrate silently becomes 500 kbit/s, and errors carry text instead of a
  code. Switching the frames off uses python-can's internal `m_objPCANBasic`.
- If the workarounds grow, use python-can's bundled PEAK binding directly. Only `transport/pcan.py` changes.

## ADR-003: No PCAN net support
**Status:** Superseded by ADR-026, 2026-12-12. Spec §9.2 and §22.4 make nets optional.

**Decision**
- Channels only. No net selection and no capability layer for it.

**Why**
- `PCANBasic.dll` 4.7.1.818 exports no net function: `CAN_ConnectToNet`, `CAN_RegisterNet`, `CAN_RegisterClient` and
  `CAN_GetNetParam` are missing (measured). Those names occur only as strings inside the DLL.
- PEAK forum posts say that shared hardware access belongs to the PCAN-Developer package and that PCAN-Basic allows one
  application per channel. Only search excerpts were read, not the full threads:
  [How to connect to a net](https://forum.peak-system.com/viewtopic.php?p=2893),
  [PCAN USB always in use](https://forum.peak-system.com/viewtopic.php?p=18179).
- A capability layer for something this API doesn't have is dead code.

## ADR-004: Raw CAN framing only, behind a codec
**Status:** Accepted, 2026-12-02 (user).

**Decision**
- Raw framing: the payload bytes are the stream, up to 8 per frame, and the DLC is the real length (no padding).
- RX and TX identifiers are configurable, each standard or extended.
- CAN FD is not needed yet; ISO-TP follows when a device needs it.

**Why**
- The user confirmed that this is how the device works, so nothing has to be invented.
- The codec is a pure class, so a second framing changes nothing else.

**Consequences**
- No loss detection beyond driver overruns and bus errors.

## ADR-005: One process, one reader thread for CAN
**Status:** Accepted, 2026-12-02.

**Decision**
- TCP runs in the Qt event loop. CAN has one blocking reader thread. There is no engine process as in plotty.

**Why**
- CAN delivers at most about 72 kB/s, over 100 times less than plotty's 10 MB/s. A process would add IPC for nothing.
- The recorder writes small buffered lines and needs no thread of its own **(validate in phase 6)**.

## ADR-006: Strict alias resolution; completion inserts the actual command
**Status:** Accepted, 2026-12-02.

**Decision**
- An alias is one word. It is resolved only if it is the whole line, or if it is followed by exactly as many arguments
  as its command has placeholders.
- Completion inserts the actual command. Ctrl+Enter sends the line verbatim.
- Placeholders are written in the command text (`<name>`). A line with unfilled placeholders is not sent.

**Why**
- Replacing the first word whenever it matches would turn the device command `start bootloader` into
  `motor start bootloader`. Sending an ECU something the user didn't type is the worst failure here.

## ADR-007: The terminal is display-only; device queries are not answered by default
**Status:** Accepted, 2026-12-02. The user confirmed that the device reads only whole lines.

**Decision**
- Keys go to the input line, never directly to the device.
- Replies to DSR and DA queries are an option of the project, off by default.
- Local echo writes into the grid and is off by default. The history strip already shows what was sent.

**Why**
- The spec describes a line-oriented tool. Unrequested bytes could disturb a simple ECU parser, and an echo at the
  cursor damages a screen that the device draws itself.

## ADR-008: One JSON file per project; machine state stays outside
**Status:** Accepted, 2026-12-02. The parts about sessions are superseded by ADR-018.

**Decision**
- One `.termy` JSON file with catalog and sessions. Projects and sessions have UUIDs.
- Command history and the last used session are in termy home, keyed by those UUIDs.

**Why**
- The standard library can write JSON but not TOML. The project can be shared through git without history noise.
- With UUIDs, a renamed session keeps its history.

## ADR-009: QSettings as INI in termy home
**Status:** Accepted, 2026-12-02.

**Decision**
- `QSettings` with `IniFormat` in `TERMY_HOME`, default `%LOCALAPPDATA%\termy`.

**Why**
- The spec asks for QSettings, and plotty's ADR-014 for folders that can be overridden. An INI file satisfies both and
  stays out of the registry.

## ADR-010: Recording as JSON Lines, raw events first
**Status:** Accepted, 2026-12-02.

**Decision**
- Append-only JSON Lines, with bytes stored as latin-1 text. Snapshots are extra events.
- Local clear, resize and echo are events too.
- The start and the end of a pause store the complete state of screen and parser (added 2026-12-02).

**Why**
- Readable, searchable, crash-safe, and no binary format to maintain.
- The screen follows from the raw events, so recording dirty regions would store the same thing twice.

**Alternatives**
- SQLite: queries aren't needed. A binary format: not needed at these rates.

## ADR-011: Four refresh detectors instead of five
**Status:** Superseded by ADR-038, 2026-12-13.

**Decision**
- Manual, idle, marker, and "before clear-screen". The heuristic one is left out.

**Why**
- "Likely full-screen redraw" has no testable definition without real device data.
- A snapshot right before the clear shows the finished previous screen. One right after it would be empty.

## ADR-012: A selection belongs to positions, not to content
**Status:** Accepted, 2026-12-02.

**Decision**
- A selection marks positions in the buffer and moves along when lines scroll into the scrollback. Copy reads the text
  that is under it at that moment.
- It survives device writes and device clears. It ends on resize, local clear, a new click, or when its lines leave the
  scrollback.
- Trailing blanks of a line are trimmed when copying; all other spaces are kept.

**Why**
- Devices that redraw twice a second would otherwise make selecting impossible. What is highlighted is what is copied.
- The grid doesn't reliably tell written blanks from erased ones, and 80-column padding is a nuisance when pasting.

## ADR-013: One package, plotty's tooling
**Status:** Accepted, 2026-12-02.

**Decision**
- `src/termy`, uv, ruff (line length 110), pyright, pytest with pytest-qt, import-linter. Python 3.10+ as in the spec;
  development on 3.14.
- Runtime dependencies: PySide6-Essentials, python-can.
- About 16 source files instead of the spec's 30 or so.

**Why**
- Same workflow as plotty. The user confirmed that termy follows the toolsy suite. PySide6 6.12
  supports Python 3.10 to 3.15, so the spec's minimum costs nothing.

## ADR-014: Vertical slices instead of the spec's stage order
**Status:** Accepted, 2026-12-02.

**Decision**
- Widget, TCP and input line come together in phase 2. The project file comes with the catalog in phase 3.

**Why**
- In the spec's order nothing can be operated before stage 6, and the catalog is persisted (stage 5) before the project
  format exists (stage 9).

## ADR-015: Own screen as well, no pyte
**Status:** Accepted, 2026-12-02 (user). Supersedes ADR-001.

**Decision**
- `term/screen.py` implements the grid itself. pyte and its dependency wcwidth are not used.

**Why**
- ADR-001 named this as the fallback. The grid of pyte 0.8.2 turned out to be wrong in these cases (measured):

| Case | Result in pyte |
|---|---|
| Cursor up above, or down below, a scroll region | Jumps into the region; a status line outside it gets destroyed |
| Line feed below a scroll region | Jumps into the region |
| Delete line with a blank row below | The line is not deleted |
| Insert character at the right edge | A stray cell remains outside the grid and appears after widening |
| Erase line at a pending wrap | The last column is not erased |
| ESC 7 repeated | Grows without limit; ESC 8 restores an older position |
| `ESC[?3h` | The device changes the width to 132 columns |
| RGB value above 255 | Invalid colour |

- A subclass would have overridden most of the methods.

**Consequences**
- About 600 lines of our own (parser and screen), covered by property tests.
- Wide and combining characters are not supported.

## ADR-016: Bus status, bus load and bus-off reset by the user
**Status:** Accepted, 2026-12-02 (user request: like PCAN-Explorer and PCAN-View).

**Decision**
- The status bar shows bus state, error counters, frame counts, overruns, and the bus load with peak and the last minute
  (first a dockable panel; moved at the user's request, 2026-12-02). Connecting is done in the tool bar, as for TCP, and only one of the two can be
  connected (user, 2026-12-02).
- Bus-off is never left automatically. A notice appears, sending is refused, and "Reset bus" reopens the channel.
- The load is computed, because PCAN-Basic does not report it. The bar changes colour at 70 % and 90 %.

**Why**
- Only the user knows whether the cause is gone.

## ADR-017: Nothing waits on the bus
**Status:** Accepted, 2026-12-02 (user).

**Decision**
- Frames that nobody acknowledges within 0.5 s are discarded by reopening the channel, and the user is told.
- At bus-off the channel is closed at once and opened again only by the user's reset.

**Why**
- The adapter keeps repeating a frame and delivers it as soon as a device appears. During bus-off, 17 to 30 of 30 waiting
  frames were sent before the user reset anything ([pcan.md](pcan.md)). `motor start` must not run minutes later.

**Alternatives**
- Staying open during bus-off: lets waiting commands out, and adapter ID 255 got stuck as well.

**Consequences**
- The message says "probably": a disturbed bus can look the same.
- Adapter ID 255 does not leave bus-off by a reset and has to be re-plugged.
- With adapter ID 1, closing at bus-off and the reset work (one trial, [pcan.md](pcan.md)).

## ADR-018: No sessions
**Status:** Accepted, 2026-12-02 (user). Supersedes the parts of ADR-008 about sessions.

**Decision**
- A project holds one connection (TCP or CAN), line ending, local echo, terminal settings and catalog.
- Project files get version 2. Version 1 is migrated: its active session becomes part of the project.

**Why**
- The user needs projects only. A second connection is a second project, made with Save As.

**Consequences**
- Other sessions of a version 1 file are not migrated. They stay in the `.bak` that the first save writes.
- The project takes over the id of the session, because the history is stored under it.

## ADR-019: An adapter is identified by its device ID
**Status:** Accepted, 2026-12-02 (user).

**Decision**
- Before a channel is opened, also after a reset or a discard, its device ID is compared with that of the chosen adapter. If
  it differs, nothing is opened and the connection ends with a message.
- If the chosen adapter is not there, none is selected in the list. Another one is never chosen instead.

**Why**
- Channel names change while a channel is open, as soon as another adapter is unplugged ([pcan.md](pcan.md)). Commands could
  reach another device.
- The check comes before opening, because a wrong bitrate disturbs a bus at once.

**Consequences**
- Adapters with the same device ID, e.g. 255, can't be told apart. Then the channel name counts.

## ADR-020: Windows program with PyInstaller, as a folder
**Status:** Accepted, 2026-12-02 (the user wants an exe). How it is passed on: superseded by ADR-030.

**Decision**
- `tools/termy.spec` builds `dist/termy` with `termy.exe` and its libraries. PyInstaller is in a dependency group of its own.
- No console; the log goes to `termy.log` in termy home, rewritten at every start.
- `PCANBasic.dll` is not included. It belongs to the driver on the PC.

**Why**
- A folder keeps the Qt libraries (LGPL) as replaceable files and starts without unpacking (about 2 s). A single file would
  unpack about 110 MB at every start.
- PyInstaller supports Python 3.14.

**Consequences**
- The whole folder has to be copied. It is not signed, so Windows may warn.
- python-can (LGPL) is pure Python inside the program. It can be replaced by building again from source.
- The zip made from the folder must be unpacked before termy is started (user, 2026-12-03). Started from inside the zip,
  Windows unpacks every file first, which makes the start slow. An installer is not needed for that.

## ADR-021: One click semantics: a left click sends, a right click inserts
**Status:** Accepted, 2026-12-03 (user).

**Decision**
- In the command sidebar and in the history, a left click sends a command and a right click puts it into the input.
  A command with placeholders is always put into the input. The second click of a double click does nothing.
- In the sidebar, Enter sends and Shift+Enter inserts. Neither has a context menu or a Send column any more.
- Disabled commands are greyed out in the sidebar. They are not sent by a click or a shortcut, not offered by completion,
  and their alias is not resolved. Typed by hand, their text is still sent.

**Why**
- The same gesture must do the same thing everywhere; before, the sidebar needed a double click and the history a menu.
- A click in the history that only selects text does nothing, so copying a part of an old command still works.

## ADR-022: Completion learns words from the history; Enter accepts a suggestion
**Status:** Accepted, 2026-12-03 (user).

**Decision**
- In the first word, whole commands are suggested as before (catalog, then history).
- After it, the word at the cursor is completed. The words before it are the context. Candidates are the words that
  followed the same context in the history (newest first) and in the enabled commands of the catalog, compared without
  case. Only words that start with what is typed are offered; placeholders are not. If none fits, whole lines are
  suggested as before.
- A space is added after a word only if a known command goes on after it.
- With the list open, Enter takes the selected suggestion into the input and closes the list, without sending. Esc
  restores what was typed.

**Why**
- Device commands have arguments that repeat (`dio set led1 1`); typing them again was the most frequent complaint.
- Words are learned, never invented, so completion can't make up an argument the device doesn't know.
- Words that only contain the typed text were offered at first; `l` then matched `fan_enable`, which was confusing.

**Consequences**
- Enter needs to be pressed twice to send a suggestion. This replaces the earlier resolution of spec §5.4 and §7.

## ADR-023: Display pause through a frozen copy of the screen
**Status:** Accepted, 2026-12-03 (user).

**Decision**
- Pause Display (Pause key) shows a copy of the screen (`Screen.copy()`). The device's data keeps going into the live
  screen and into a running recording; the connection is not touched. Resume shows the live screen again.
- A coloured margin and a banner above the terminal show that the display is paused, and the banner resumes it.
- Clearing the terminal, a new size, another project and opening a recording resume first, so they act on the live screen.

**Why**
- Reading or selecting while a device writes continuously was not possible. Stopping the transport would lose data or
  block the device.
- The widget already shows any `Screen` (playback uses it), so a copy is enough; nothing new is drawn.

## ADR-024: F1 to F12 belong to the commands
**Status:** Accepted, 2026-12-03 (user). Replaces the shortcut rules of 2026-12-02. Which command has which key and what it
does: superseded by ADR-035.

**Decision**
- A command's shortcut may only be one of F1 to F12, without modifiers, as in the tool used before termy. termy uses no
  F key itself.
- termy's own shortcuts are fixed and listed in one place, `ui/shortcuts.py`. The overview of the shortcuts and Go to
  Input have none; they are in the menus.
- A shortcut that is no longer allowed stays in the project file, does nothing, and is reported once when the project
  is loaded. The command manager does not accept it.
- Whether a shortcut sends or only loads the command is set per command. Without a setting of its own, the setting in
  Settings counts.

**Why**
- The users know their commands by F key from the old tool.
- Fixed shortcuts in one list can't conflict, and the overview can't be wrong.

## ADR-025: Snapshots per project, kept until deleted, in their own sidebar
**Status:** Accepted, 2026-12-03 (user), including the scope per project and the file names.

**Decision**
- Take Snapshot works always, also without a recording. It takes the screen as it is shown (a paused display too),
  stores it, lists it and copies it to the clipboard as text and HTML. If a recording is running and the display is
  live, the snapshot also goes into the recording, as before.
- Snapshots are kept with their colours as JSON, one file each, in `termy home\snapshots\<project id>\`, named by the
  time they were taken. They stay until the user deletes them.
- The snapshot sidebar lists the project's snapshots, newest first, with a search and a filter for automatic ones. A
  click shows one full size in the terminal, with a banner; Esc or the banner goes back to the live screen, and the
  device's output goes on underneath. Selected snapshots can be copied as text or HTML, saved as `.txt` or `.html`
  (name `<project>_<time>`), and deleted after a question.
- Automatic snapshots of a recording are listed too, unless the project switches that off
  (`snapshots.in_sidebar`).
- The sidebar is a dock of its own, tabbed with the command sidebar. Tabbed sidebars are minimized together, and their
  tabs are on the outer edge, so a minimized group stays narrow.

**Why**
- The user wants to look at and pass on what a device showed, without starting a recording.
- Stored as data, a snapshot can be shown again with colours and turned into any format later. Text and HTML are enough
  for now (user).

**Alternatives**
- A text file per snapshot (planned first): no colours, can't be shown again.

## ADR-026: PCAN nets only with an option, otherwise PCAN-Basic
**Status:** Accepted, 2026-12-12 (user). Supersedes ADR-003.

**Decision**
- termy uses PCAN-Basic. Existing PCAN nets can be used as well if a folder with the code for them is given at the start (README).
- That code is not part of this repository, its dependencies or the Windows program.
- termy never creates, changes or removes a net, and never replaces a missing one by another (ADR-019).

**Why**
- Several programs can share one adapter through a net.

## ADR-027: The connection is in the menu and a dialog, not in a tool bar
**Status:** Accepted, 2026-12-12 (user, after the tool used before). Replaces the tool bar of ADR-016.

**Decision**
- Menu Connection: Connect, Disconnect, Settings. The dialog has a tab for PCAN and one for TCP/IP; the tab that is shown is
  the one that is used. **Connect** in the dialog takes the settings over and connects.
- The status bar always shows what the project connects to.
- The settings can't be changed while connected, as before.
- Ctrl+F3 connects and Ctrl+F4 disconnects, as in the old tool (user, D22). This is an exception to "termy uses no F key" in
  ADR-024; F1 to F12 without modifiers still belong to the commands alone.

**Consequences**
- Changes are stored with OK instead of at once. Cancel discards them.
- The adapter is searched when connecting, not when a connection has ended.

## ADR-028: Scripts: commands with waits, stored in the project
**Status:** Accepted, 2026-12-12 (the user asked for sequences of commands with a delay per command, stored and editable; the
details below were left to the implementation).

**Decision**
- A script is a name, a number of repetitions (0: until stopped) and steps of a command and the wait after it.
- Aliases are resolved and placeholders checked for all steps before the first is sent.
- One script at a time, started from the menu. Any error of the connection ends it, also one caused by a command typed
  meanwhile.
- A script with an invalid step in the file is left out as a whole and reported.
- What a script sends is not added to the history; repetitions would flood it. (Superseded by ADR-033.)

**Why**
- A part of a sequence can do harm, e.g. a start without the stop. So it is checked first and never sent in pieces that were
  already known to be wrong.

**Alternatives**
- A script language with conditions, or steps that wait for a text of the device: not asked for. A step can get more fields
  later.

## ADR-029: Commands as buttons at the bottom, no command sidebar
**Status:** Accepted, 2026-12-12 (user, after the tool used before). Supersedes the command sidebar of ADR-021; its click
semantics stay.

**Decision**
- The commands are buttons below the input, in the order of the catalog and in as many rows as needed, with the shortcut in
  the text. Without commands the bar is not there.
- They are configured only in the menu Configuration, as are the scripts.
- The snapshot sidebar stays and is hidden until the user shows it (Ctrl+B).

**Consequences**
- Category and search are no longer visible outside the command manager. The description is in the tooltip.
- The buttons are above the status bar, not below it as in the old tool: Qt's main window keeps the status bar at the bottom.
- The saved arrangement of docks is ignored once after the update.

## ADR-030: An installer for the Windows program
**Status:** Accepted, 2026-12-12 (user, D26). Supersedes passing the program on as a zip (ADR-020); the folder stays.

**Decision**
- `tools/termy.iss` (Inno Setup) installs the folder `dist/termy` for the current user in `%LOCALAPPDATA%\Programs\termy`.
- Opening `.termy` files with termy and the desktop icon are options, both off.
- The version comes from `pyproject.toml`.

**Why**
- The files are unpacked once, not at every start. Measured on 2026-12-12, 8 starts each in turn, median: folder 0.65 s, single
  file (PyInstaller onefile) 2.2 s.
- For one user, no administrator rights are needed.

**Consequences**
- Settings, history and projects in `%LOCALAPPDATA%\termy` are never touched, also not by uninstalling.
- The installer is not signed, so Windows may warn.

## ADR-031: Nothing that comes and goes changes the layout
**Status:** Accepted, 2026-12-12 (user, D28 and D30). Supersedes the banner above the terminal of ADR-023 and ADR-025.

**Decision**
- An error is a red row of the history strip, below the command that was the last one then, without a time. It stays until termy
  is closed or another project is opened. It is not stored, can't be sent by a click, and Up and Down don't reach it.
- What only informs, e.g. that something was saved, is shown in the status bar for 4 s.
- A paused display and a snapshot are shown by the coloured margin and in the status bar, with the button to go back.
- Row, column and size in the status bar have a fixed width and are right of everything that comes and goes.

**Why**
- A line that appeared above or below the terminal made the window higher, and Qt doesn't shrink it again.
- Below the command, it is clear what an error is about, and it can still be read later.

**Alternatives**
- A message on top of the history: tried, covered commands by halves.
- Errors in the status bar: hide the state of the bus, and long texts are cut off.

## ADR-032: The content determines the size of the window
**Status:** Accepted, 2026-12-12 (user, D29).

**Decision**
- The window is as large as the grid (columns, rows, font), the rows of the history, the rows of command buttons and the bars
  that are shown. It can't be resized or maximized. Only the position is remembered.
- If the grid doesn't fit on the screen of the PC, the window can be resized and the terminal scrolls.

**Why**
- More room would only be margin: the number of columns and rows belongs to the project, not to the window.

**Consequences**
- Showing the sidebar or a recording makes the window larger; afterwards it has its old size again.
- The docked sidebar has a fixed width as well.

## ADR-033: The history shows more and is easier to use
**Status:** Accepted, 2026-12-12 (user, D31).

**Decision**
- The time of a command is always shown, right of the commands. It is not a setting any more.
- The command under the mouse is highlighted, on its button as well. In the history, only the text of a command can be clicked.
- A right click beside the commands opens a menu with Clear History. It asks first, because the history is stored.
- Commands of a script are added, marked with ►, with the name of the script in the tooltip and in the file.
- The history has at least 4 rows.

- Every run of a repeated script is added. The history keeps 1000 commands, so an endless script displaces what was typed;
  the user knows that. The menu can clear only the commands of scripts.
- What a script sends is shown and stored every 100 ms, not command by command: with a full history, one takes about 45 ms.

## ADR-034: No origin mode
**Status:** Accepted, 2026-12-12 (user). Supersedes the setting of 2026-12-03.

**Decision**
- `CSI ?6h` and `CSI ?6l` are counted as unsupported. Positions always count from the first row.
- `origin_mode` in older project files is dropped.

**Why**
- The only known device that sets it addresses the whole screen. The setting was off by default and not needed.

**Consequences**
- A device that really uses origin mode is shown wrongly.
- So is an older recording that was made with origin mode switched on.

## ADR-035: Fewer settings, no sidebar
**Status:** Accepted, 2026-12-12 (user, D32 to D35).

**Decision**
- F1 to F12 belong to the first twelve commands by their position; this can't be set. The command manager shows the
  keys and can move commands, also with the mouse.
- Whether the key sends or puts the command into the input is set per command, without a global setting. Without a setting of its
  own, a command is sent, as by a left click.
- A command has only an alias and the command. Description, category and disabling are removed.
- The command manager works on lists of rows: every change is a new list, undo goes back to an earlier one.
- A left click sends, a right click puts the command into the input; this can't be set either.
- The snapshot sidebar is replaced by the menu Snapshots. Supersedes the sidebar of ADR-025; how snapshots are stored stays.
- Removed: form of the cursor (always a block), colour around the terminal and the margin itself, display of row and column
  (always shown), receive buffer of TCP (64 KiB), description of the project, automatic snapshots in the sidebar.
- The size of the terminal can also be changed by a click on it in the status bar.
- The vertical scroll bar of the terminal lies on the last column and is shown only while older lines are shown or with the
  mouse at the right edge. A bar of its own would be an empty strip most of the time.

**Consequences**
- Descriptions and categories in an older project file stay there, unused. The other removed fields are dropped; a command that
  was disabled is enabled again.
- Moving, adding in between or deleting a command changes the keys of those after it.
- There is no search in snapshots any more, and only one can be copied or saved at a time.

## ADR-036: The connection goes on during a playback
**Status:** Accepted, 2026-12-12 (user).

**Decision**
- Opening a recording doesn't end the connection and asks nothing. What arrives goes into the live screen, which is shown
  again after closing the playback. A running script goes on too and can be stopped.
- So does a running recording (D37). Clearing the screen of the playback is not recorded.
- Take Snapshot takes the screen of the playback (D38). It is stored with the project that is open, with the file and the time in
  the recording, and never goes into a running recording.
- The command line, the command buttons, F1 to F12 and the scripts are disabled meanwhile.
- The status bar keeps showing the connection; the name of the recording is in the title of the window.

**Why**
- The playback has a screen of its own anyway, as has a paused display (ADR-023).

**Consequences**
- The keys have to be disabled explicitly: they would send to a device that is not shown.
- A lost connection can be opened again only after closing the playback.

## ADR-037: Quiet status bar, one settings window, fewer menus
**Status:** Accepted, 2026-12-13 (user, D39 to D43). Supersedes the places of menu entries in earlier ADRs.

**Decision**
- The status bar shows CAN or TCP/IP, connected or not, TX and RX and, for CAN, bus state and load. The rest, e.g. RX all, is
  shown under the mouse. Every field has the width of its widest text, and there are no lines between the fields. The hint
  with shortcuts is removed for lack of room.
- Lost frames (overruns) are reported once as an error in the history, because the status bar doesn't show them any more.
- TCP shows the bytes sent and received, with target, time and receive rate in the tooltip, but no load. D40 had the bytes in
  the tooltip only; the user then wanted TX and RX always visible.
- One window, Configuration > Settings, has tabs for the project and for all projects. The connection keeps its own dialog
  with the Connect button; timeout and reconnecting of TCP moved there (D42).
- The menus Edit and View are removed. The context menu has what was in Edit; Pause Display is in the context menus of the
  terminal and the input. Tools is now Recording (D41); Unsupported Sequences is in Help.
- Clear Selection blanks the selected text, as Clear Terminal does for everything (D43). It is recorded, and only possible on
  the live screen. A click ends a selection.
- One word for what is kept: terminal history (output of the device) and command history (what was sent).
- A command of another year shows only its date in the history (D39).

**Why**
- Texts that change their width draw attention, also when nothing important happens.
- A load in percent needs a fixed bitrate to refer to, and TCP has none.
- Date and time with the year would make the column wider for good.

**Consequences**
- In the project file, the terminal history is still called `scrollback`.
- If a pause, a recording and a script are shown at once over CAN, a window of 80 columns is too narrow for all the fields: RX is cut off.

## ADR-038: No local echo, no choice of encoding, only manual snapshots
**Status:** Accepted, 2026-12-13 (user). Supersedes ADR-011 and the local echo of ADR-007; deviates from spec §14.3.

**Decision**
- Local echo is removed; the command history shows what was sent.
- Text is always UTF-8.
- A recording takes no snapshots by itself. Only the user takes them.

**Why**
- The user needs none of it, and every setting makes the window harder to read.

**Consequences**
- `local_echo`, `encoding` and `snapshots` in older project files are dropped. A device that sends other characters than ASCII
  in Latin-1 or CP437 is shown with replacement characters.
- Older recordings are played as before, with their encoding, echo and automatic snapshots. Automatic snapshots that are
  already stored stay in the submenu From Recordings until they are deleted.

## ADR-039: Python 3.11 or newer
**Status:** Accepted, 2026-12-13 (user, D44). Supersedes the minimum of 3.10 in ADR-013 and the spec.

**Why**
- Newer versions of coverage, hypothesis and import-linter need 3.11, so Dependabot failed every time.
- The Windows program has its own Python; only those who start termy from source need a newer one.

**Consequences**
- CI runs the tests with 3.11 and 3.14.

## ADR-040: Inno Setup as a Packsy package
**Status:** Accepted, 2026-12-19 (user). Supplements ADR-030.

**Decision**
- `packsy.toml` puts the portable Inno Setup 6.7.4 of `github.com/0xemgy/inno_setup` (tag `v6.7.4`) into `tools/inno_setup`,
  as a link to Packsy's cache. `packsy_lock.toml` fixes the commit.

**Why**
- The installer can be built on any PC with Packsy, without installing Inno Setup, and always with the same version.

**Consequences**
- Inno Setup 6.7.4 instead of the 7 installed before. `tools/termy.iss` compiles with it without warnings (2026-12-19).
- Building the installer needs Packsy and Git LFS. CI does not build it.
