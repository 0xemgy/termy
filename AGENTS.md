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
- `uv run --group exe pyinstaller --noconfirm tools/termy.spec`: Windows program in `dist/termy`, about 2 min. Then
  `packsy install` and `tools/inno_setup/ISCC.exe tools/termy.iss` (Inno Setup from a Packsy package, ADR-040): the installer.
  In Git Bash, ISCC options need two slashes (`//Q`).
- `uv run pytest`: all tests. Those marked `hardware` run if two PCAN adapters on one terminated bus are free, else they
  are skipped.
- `uv run pytest -m "not hardware"`: without adapters, about 2 min. Test windows open on the leftmost screen
  (`tests/conftest.py`), because the user keeps the editor on the other one.
- `uv run python bench/bench_terminal.py`: throughput.
- `uv run ruff check`, `uv run ruff format`, `uv run pyright`, `uv run lint-imports`: all must be clean.
  GitHub checks the same on Windows with Python 3.11 and 3.14 (`.github/workflows/ci.yml`), and that the coverage is at least
  93 %: `uv run coverage run -m pytest -m "not hardware"`, then `uv run coverage report`.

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
- `uv sync` and `uv run` fail while the user has termy open from `.venv` (`termy.exe` is locked). Never end it; work with
  `UV_PROJECT_ENVIRONMENT` set to another folder, and run no hardware tests meanwhile.
- After a change of the window, look at a screenshot with many, long and no entries (`widget.grab()`). The tests did not notice a
  window that grew to twice its height because of Qt's height-for-width, nor columns that could not be resized
  (`ResizeMode.Stretch`).
- termy connects by itself at the start. Before hardware tests, check that no termy runs (`tasklist`), also one of the user.
- If hardware tests fail, send one frame from adapter to adapter with python-can alone first. Without termy involved, it tells a
  fault of the bus from one of the code.
- At the start, no text may need a substitute font: a font with several families or a style hint, or a symbol that Segoe UI or
  Cascadia Mono lacks, costs 0.3 to 0.7 s (`docs/performance.md`). Measure the start only while the PC is idle.
- Nothing that appears for a moment may change the size of the window or move other parts (ADR-031, ADR-032).
- A widget in the viewport margins of a scroll area has to pass wheel and context menu events on itself.
