# Roadmap

Each phase ends runnable, with passing tests and explicit exit criteria. Decisions are in
[decisions.md](decisions.md).

Status legend: ☐ not started · ◐ in progress · ☑ done

The order differs from spec §20 (ADR-014): a usable slice comes early, so real use can correct the design.

---

## Phase 0 — Foundation ☑
- ☑ uv project, ruff, pyright, pytest, pytest-qt, import-linter, `.gitignore`, `.gitattributes` (LF).
- ☑ Package that starts a window.

**Exit:** all checks are clean; `uv run termy` opens a window. **Met.**

## Phase 1 — Terminal core ☑
- ☑ Parser state machine with property tests: any chunking gives the same result, random bytes never raise.
- ☑ Screen: SU/SD, save/restore, scrollback, resize.
- ☑ Regression tests for the pyte defects of ADR-001 and ADR-015.
- ☑ Throughput measurement ([performance.md](performance.md)).

**Exit:** ADR-001 accepted or replaced; not slower than pyte. **Met:** replaced by ADR-015; faster than pyte in all
four cases.

## Phase 2 — First usable slice ☑
- ☑ Terminal widget: painting, cursor, selection, clipboard.
- ☑ TCP transport, with fragmentation tests.
- ☑ Plain input line with line endings and clear feedback when disconnected.
- ☑ `tools/demo_device.py`: menu screen, updating fields, log output.

**Exit:** the user operates the demo device over TCP; a selection survives continuously updating fields. **Met.**

## Phase 3 — Command line ☑
- ☑ History strip, navigation with unfinished input, Ctrl+R, persistence.
- ☑ Catalog, aliases, placeholders, completion popup, quick add.
- ☑ Project file: load, save, validation, migration (one connection is enough here).
- ☑ Shortcut hint bar and F1 overview.

**Exit:** the spec's example works with the keyboard alone; the project survives a restart. **Met**, except that `sta`
gives `start` and `status`: `stop` (`motor stop`) doesn't contain `sta`. `st` gives all three.

## Phase 4 — PCAN ◐
- ☑ Channel enumeration and selection, reader thread, error handling.
- ☑ Bus status, bus load, bus-off reset by the user (ADR-016).
- ☑ TCP and CAN in one connection bar, mutually exclusive.
- ☑ `CanStreamCodec` (raw) and the CAN transport. CAN settings in the project file.
- ☑ Waiting commands are discarded, when not acknowledged and at bus-off (ADR-017).
- ☑ Demo device over CAN.
- ☑ Measurements with two adapters ([pcan.md](pcan.md)).
- ☑ Reset after bus-off with adapter ID 1.
- ☑ Unplugging while connected.
- ◐ The real device: connecting, reading and writing work (user); see open question 1.
- ☑ Tests with two adapters, skipped when they are not connected.

**Exit:** the checklist has passed with a real adapter and a real device.

## Phase 5 — Projects ◐
- ☑ New, open, save, save as, recent projects. No sessions (ADR-018).
- ☑ Project and settings dialogs; command manager with import and export; command browser.
- ☑ Local echo, shortcuts for commands.
- ☑ A question before a connection is ended by switching.
- ☑ The adapter is checked by its device ID (ADR-019).

**Exit:** a project for TCP and one for CAN can be used on a second PC. CAN: met (user, with a real device); TCP: not tried.

## Phase 6 — Recording and playback ☑
- ☑ Recorder, refresh detection, snapshots.
- ☑ Player: speed, stepping, snapshot navigation, text export.

**Exit:** a replayed recording ends on exactly the same screen as the live connection. **Met**, with the demo device over TCP
and CAN, and by a property test.

## Phase 7 — Finish ◐
- ☑ Feedback of the first use on the real device: CAN and 250 kbit/s as default, bus in the status bar, history of the
  identifiers, settings stored without connecting, file name in the title, row and column, cursor can be hidden, CR as
  default, Send button, history can be copied and shows repetitions and times, defaults can be restored,
  frames per identifier with reset, bus details and reset in a popup of the status bar. Second round: playback in place of
  the connection bar, bus next to the connection, grid set off from its margin, no gaps at the command line, extended
  identifiers by themselves, Send and shortcuts in the sidebar, origin mode as a setting. Third round: minimum width,
  snapshots with project and times, keys and highlight for identifiers, colour around the terminal, shortcuts can send,
  connecting at the start.
- ☑ README as listed in spec §19, example recording.
- ☑ Copy as HTML; sending single control characters (e.g. Ctrl+C) from the menu.
- ◐ Windows program (ADR-020): built and tried over TCP on the development PC. Open: CAN, and a PC without Python.

## Phase 8 — Fourth feedback round ◐
Decisions of the user, 2026-12-03 (D3–D12 of that session):
- Origin mode is off by default; files without the field get the new default, no migration.
- A CAN identifier is bold if it is the one loaded with the project. Autosave stays; saving doesn't change which one is
  bold.
- Sidebar with the commands: a left click sends, a right click puts the command into the input; the same in the history.
  Commands can be disabled. Only "Manage Commands…" as a configuration entry. Minimize to a narrow rail.
- Sending single control characters is removed.
- Send or insert by shortcut is set per command. Command shortcuts are F1–F12 only; termy itself uses no F-key, and
  the overview and "Go to Input" have no shortcut.
- The history scrolls; completion learns words and values from the history; Enter accepts an open suggestion.
- Display pause; snapshots without recording; selection count and size in the status bar.
- Snapshot sidebar (D14–D18): a snapshot is shown full size in the terminal; snapshots are stored with their colours per
  project and kept until deleted (instead of a text file); copied and saved as text or HTML only; automatic snapshots of
  recordings are listed with a filter, and a project can switch that off; a dock of its own, tabbed with the commands.
- The Windows program is unzipped before it is started; documented in the README, no installer (D13). Superseded by an installer (ADR-030).
- Menus: File, Edit, View (with Settings), Tools, Help.
- The bus load graph is only in the popup; the status bar shows the load as text.

Steps:
- ☑ Origin default, control characters removed
- ☑ Bold identifier as loaded
- ☑ Sidebar and shared click semantics, disabled commands, shortcut per command
- ☑ History strip scrolls, sends and inserts
- ☑ Completion learned from the history
- ☑ Menus and shortcut registry
- ☑ Bus load graph only in the popup
- ☑ Display pause
- ☑ Snapshots without recording, snapshot sidebar and store
- ☑ Status bar: selection and size
- ☑ ADRs 021–025, architecture, README
- ☐ Tried by the user with the demo device and the real device

Not verified yet: nothing of this phase has run on a PCAN adapter or the real device; the Windows program was not
rebuilt.

**Exit:** all of it works with the demo device; the user has tried it on the real device.

## Phase 9 — Nets, connection menu, scripts ◐
Requests of the user, 2026-12-12.
- ☑ PCAN nets as an option, otherwise PCAN-Basic (ADR-026)
- ☑ Connection menu and dialog instead of the tool bar, Ctrl+F3 and Ctrl+F4 (ADR-027)
- ☑ Scripts: commands with waits, repetition, manager, stored in the project (ADR-028)
- ☑ Commands as buttons at the bottom instead of the sidebar, menu Configuration (ADR-029)
- ☑ Faster start ([performance.md](performance.md)); hardware tests passed afterwards, except for bus-off (not run)
- ☑ Hardware tests with the final state of 2026-12-12: passed, except for bus-off (not run). An earlier failure was the
  wiring between the adapters.
- ☑ Errors are rows of the history, information is in the status bar (ADR-031)
- ☑ The content determines the size of the window (ADR-032)
- ☑ Default: connecting at the start if the project has a connection
- ☑ Installer (ADR-030)
- ☑ History: times on the right, highlight, Clear History, commands of scripts (ADR-033); no origin mode (ADR-034)
- ☑ Fewer settings, F1 to F12 by position, Snapshots menu instead of the sidebar, no margin (ADR-035)
- ☑ Command manager: only alias and command, undo, clipboard, rows can be dragged
- ☑ Paused display and snapshots in the status bar (ADR-031); commands of another day with date and time
- ☑ The connection goes on during a playback (ADR-036)
- ☑ Demo device over CAN, termy on a net, with a script running
- ☑ Quiet status bar, traffic of TCP, one settings window, fewer menus (ADR-037)
- ☑ No local echo, encoding and automatic snapshots (ADR-038)
- ☑ MIT licence, CI on Windows with coverage and badges
- ☐ Tried by the user, also with the real device

Not verified yet: bus-off and unplugging on a net.

**Exit:** the user works with a net and a script on the real device.

## Later, on demand
- Configurable ANSI colours, ISO-TP framing, CAN FD, serial port, alternate screen, typing directly into the terminal,
  hex input, typed parameter completion, heuristic refresh detection, block (rectangular) selection,
  script steps that wait for a text of the device.

---

## Open questions
None.

## Resolved (user, 2026-12-13)
- **Oldest Python:** 3.11 instead of 3.10 (D44, ADR-039).
- **Commands of another year:** only the date, with the year; the time is in the tooltip (D39).
- **TCP in the status bar:** details under the mouse, no load (D40); later the same day: TX and RX always visible, also for CAN.
- **Menu Tools:** renamed to Recording; Snapshots stays a menu of its own (D41).
- **Connection settings:** stay a dialog of their own (D42). All in ADR-037.
- **Clear Selection:** blanks the selected text (D43, ADR-037).
- **Local echo, encoding, automatic snapshots:** removed (ADR-038).

## Resolved (user, 2026-12-12)
- **Nets in the installed termy:** the user adds `--pcan-nets FOLDER` to the shortcut by hand; no setting (D36, ADR-026).
- **Playback while connected:** the connection goes on, and so does a running recording (D37, ADR-036).
- **Snapshots of a playback:** stored with the open project, marked with file and time of the recording (D38, ADR-036).
- **Times of another day:** month, day and time, e.g. `12-11 14:03:22`; the tooltip has the year (D27).
- **Paused display and snapshot:** shown in the status bar (D28, ADR-031).
- **Size of the window:** fixed by its content (D29, ADR-032).
- **Errors:** rows of the history (D30, ADR-031).
- **Installer:** yes, with Inno Setup (D26, ADR-030).
- **Repeated scripts:** every run goes into the history (D31, ADR-033).
- **Fewer settings, no sidebar:** D32, D33, ADR-035.
- **What an F key does:** set per command; it sends unless set otherwise (D34, D35, ADR-035).

## Resolved (user, 2026-12-03)
- **Misplaced row on the real device:** solved with "Origin mode" off, which is now the default. The device sends
  `CSI ?6h` and `CSI ?6l` and addresses the whole screen while origin mode is on; why another terminal shows it correctly
  stays unexplained (not pursued).
- **PCAN nets:** not now; built on 2026-12-12 (phase 9).
- **Starting the Windows program:** unzip first, documented in the README; no installer (ADR-020). Since 2026-12-12 there is one (ADR-030).
- **Snapshot sidebar:** built as designed (ADR-025), see phase 8.
- **Snapshots per project:** the sidebar lists only the open project's snapshots, stored by project id (D19).
- **Names of snapshot files:** stored as `snapshots\<project id>\<YYYYMMDD-HHMMSS-ffffff>.json`; suggested name
  when saving `<project>_<YYYYMMDD-HHMMSS>.txt` or `.html`, project first as for recordings (D20).

## Resolved (user, 2026-12-02)
- **CAN framing:** plain payload bytes, up to 8 per frame, without padding; configurable RX/TX IDs, also extended
  (ADR-004).
- **Device:** a third-party device. UART is an option for later; the motor control project uses plotty and dashy
  instead.
- **Keys:** the device reads only whole lines after Enter.
- **pyte:** dropped (ADR-015).
- **CAN FD:** not necessary yet.
- **History:** everything may be stored, also passwords. No exceptions are built.
- **Sessions:** none, projects only (ADR-018).
- **Bus-off:** close at once, reset by the user (ADR-017).
- **Suite:** termy follows toolsy. Packaging is open; a packaged build has to respect the LGPL of python-can and
  PySide6.
