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
- ☑ Project file: load, save, validation, migration (one session is enough here).
- ☑ Shortcut hint bar and F1 overview.

**Exit:** the spec's example works with the keyboard alone; the project survives a restart. **Met**, except that `sta`
gives `start` and `status`: `stop` (`motor stop`) doesn't contain `sta`. `st` gives all three.

## Phase 4 — PCAN ◐
- ☑ Channel enumeration and selection, reader thread, error handling.
- ☑ Bus status, bus load, bus-off reset by the user (ADR-016).
- ☑ TCP and CAN in one connection bar, mutually exclusive.
- ☐ `CanStreamCodec` (raw) and the CAN transport. Channel and bitrate in the project file.
- ☐ Solve open question 1 before commands can be sent.
- ☐ Discard unacknowledged commands (architecture §4).
- ☑ Measurements with two adapters ([pcan.md](pcan.md)).
- ☐ Hardware checklist, run with the user: unplugging, the real device.
- ☑ Tests with two adapters, skipped when they are not connected.

**Exit:** the checklist has passed with a real adapter and a real device.

## Phase 5 — Projects and sessions ☐
- ☐ New, open, save as, recent projects; create, rename, duplicate, delete and switch sessions.
- ☐ Session dialog, command manager with import/export, command browser, settings dialog (also the number of
  history rows, now 4).
- ☐ Session overrides of the terminal settings, local echo, shortcuts for commands.
- ☐ Safe switching while connected.

**Exit:** a project with a TCP and a CAN session can be used on a second PC.

## Phase 6 — Recording and playback ☐
- ☐ Recorder, refresh detection, snapshots.
- ☐ Player: speed, stepping, snapshot navigation, text export.

**Exit:** a replayed recording ends on exactly the same screen as the live session.

## Phase 7 — Finish ☐
- ☐ README as listed in spec §19, example project and recording.
- ☐ Copy as HTML; sending single control characters (e.g. Ctrl+C) from the menu.
- ☐ Packaging, if wanted.

## Later, on demand
- ISO-TP framing, CAN FD, serial port, alternate screen, typing directly into the terminal, hex input, typed parameter
  completion, heuristic refresh detection.

---

## Open questions
1. **Which way out of bus-off is safe and always works?** Adapter ID 255 gets stuck until
   it is re-plugged, whether the channel stays open or is closed at bus-off. Staying open also lets waiting commands
   out before the reset. Not tested: closing at bus-off with ID 1. See [pcan.md](pcan.md).

## Resolved (user, 2026-12-02)
- **CAN framing:** plain payload bytes, up to 8 per frame, without padding; configurable RX/TX IDs, also extended
  (ADR-004).
- **Device:** a third-party device. UART is an option for later; the motor control project uses plotty and dashy
  instead.
- **Keys:** the device reads only whole lines after Enter.
- **pyte:** dropped (ADR-015).
- **CAN FD:** not necessary yet.
- **History:** everything may be stored, also passwords. No exceptions are built.
- **Suite:** termy follows toolsy. Packaging is open; a packaged build has to respect the LGPL of python-can and
  PySide6.
