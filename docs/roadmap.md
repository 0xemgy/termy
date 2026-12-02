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
- ☐ The real device (not at hand yet).
- ☑ Tests with two adapters, skipped when they are not connected.

**Exit:** the checklist has passed with a real adapter and a real device.

## Phase 5 — Projects ◐
- ☑ New, open, save, save as, recent projects. No sessions (ADR-018).
- ☑ Project and settings dialogs; command manager with import and export; command browser.
- ☑ Local echo, shortcuts for commands.
- ☑ A question before a connection is ended by switching.
- ☑ The adapter is checked by its device ID (ADR-019).

**Exit:** a project for TCP and one for CAN can be used on a second PC (pending, by the user).

## Phase 6 — Recording and playback ☐
- ☐ Recorder, refresh detection, snapshots.
- ☐ Player: speed, stepping, snapshot navigation, text export.

**Exit:** a replayed recording ends on exactly the same screen as the live session.

## Phase 7 — Finish ☐
- ☐ README as listed in spec §19, example project and recording.
- ☐ Copy as HTML; sending single control characters (e.g. Ctrl+C) from the menu.
- ☐ Packaging, if wanted.

## Later, on demand
- Configurable ANSI colours, ISO-TP framing, CAN FD, serial port, alternate screen, typing directly into the terminal,
  hex input, typed parameter completion, heuristic refresh detection.

---

## Open questions
None.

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
