# termy – Project Instructions

termy is a VT100 terminal with an integrated command line for embedded devices, over PCAN and TCP/IP. Python, PySide6,
Windows first. It belongs to the **toolsy** suite (plotty, dashy, ...), so follow the suite's conventions.

## Key documents
- `spec.md`: the user's requirements. Edit it only when the user asks. Deviations are recorded in
  `docs/decisions.md`, not in the spec.
- `docs/roadmap.md`: **start here in a new session.** Phases, exit criteria, status, open questions.
- `docs/architecture.md`: components, layering, data models, formats, risks.
- `docs/pcan.md`: what PCAN-Basic and python-can really do. Read it before changing `transport/pcan.py`.
- `docs/performance.md`: throughput.
- `docs/decisions.md`: ADRs and the table of spec deviations. Change an accepted decision only by adding a
  superseding ADR.

## Naming
- The tool name is always lowercase: termy. This applies in prose, docs, UI text and folder names, even at the
  start of a sentence. Environment variables are uppercase (`TERMY_HOME`).

## Development approach
- Challenge questionable requirements instead of implementing them blindly. No abstraction without a second user.
- Work phase by phase. The application runs and the tests pass after each one.
- Probe libraries and drivers before relying on them; see ADR-015 and `docs/pcan.md` for why.
- Never invent device behaviour, especially CAN framing. Ask, or make it configurable and say so.
- Say what was not verified. Nothing that needs a PCAN adapter counts as done before it ran on one.

## Documentation
- Update the roadmap as phases progress, and `architecture.md` when the structure changes.
- Record significant decisions with their reasons in `docs/decisions.md`.

## Commands
- `uv sync`: set up or refresh the environment.
- `uv run termy`: start the application. The code for PCAN nets is private and stays outside: no details of
  it in this repository, the dependencies or the Windows program (ADR-026).
- `uv run python tools/demo_device.py`: a device to connect to, on 127.0.0.1:2323.
- `uv run --group exe pyinstaller --noconfirm tools/termy.spec`: Windows program in `dist/termy`, about 2 min.
- `uv run pytest`: all tests. Those marked `hardware` run if two PCAN adapters on one terminated bus are free, else they
  are skipped.
- `uv run pytest -m "not hardware"`: without adapters, about 2 min. Test windows open on the leftmost screen
  (`tests/conftest.py`), because the user keeps the editor on the other one.
- `uv run python bench/bench_terminal.py`: throughput.
- `uv run ruff check`, `uv run ruff format`, `uv run pyright`, `uv run lint-imports`: all must be clean.

## Conventions
- Text files are UTF-8 with LF line endings.
- Docs and comments are in English.

## Pitfalls
- Escape sequences in Python sources must stay written as `\x1b`. Scripts that edit files have put raw ESC bytes into
  sources before, and the editing tools can't match them. Check with `grep -c $'\033' <file>`.
- Git Bash heredocs break on this PC when they are large, and they change backslashes. Write files with the editing
  tools instead.
- Don't use `QTest.qWait` together with the PCAN reader thread: it keeps Python's lock and starves the thread. Use an event
  loop, as `qtbot.wait` does.
- Never run two programs on the PCAN adapters at once, including a test run in the background.
- Driving an adapter into bus-off can leave it stuck until it is re-plugged (`docs/pcan.md`). The hardware test
  `test_hw_bus_off_and_user_reset` does that. It runs only if `TERMY_TEST_BUS_OFF` is set; ask the user first.
- The hardware tests send frames. Run them only on a bus with nothing else on it.
