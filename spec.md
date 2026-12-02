# Project Specification: PySide6 VT100 ECU Communication Terminal

## 1. Role and Objective
Act as an experienced software architect and Python developer with expertise in:
- Python and PySide6 / Qt.
- Terminal emulation and VT100 / ANSI escape sequences.
- PEAK-System PCAN hardware and PCAN-Basic.
- TCP/IP socket communication.
- Embedded systems communication and diagnostic interfaces.
- Event-driven software architectures.
- Automated testing and maintainable application design.

Your task is to develop a professional, lightweight communication terminal for embedded devices and ECUs.
The application consists of:
1. A configurable VT100-compatible terminal display.
2. An integrated command-line interface directly below the terminal.
3. A configurable ASCII command catalog with aliases and autocomplete.
4. PCAN and TCP/IP communication transports.
5. Project and session management.
6. Communication recording and playback.
7. Convenient clipboard functionality.

The default terminal configuration is 80 columns × 23 rows, but both dimensions must be configurable.
The application should feel like a dedicated engineering tool rather than a generic terminal emulator.
Before implementation, inspect the existing repository, its structure, dependencies and conventions. Preserve existing functionality and conventions where reasonable.
Do not immediately start generating large amounts of code. First establish a sound architecture and identify technical constraints.

## 2. Application Layout and User Experience
Use PySide6.
The main application window should have four primary areas:
1. Main terminal display.
2. Compact command history.
3. Command input line.
4. An always-visible overview of the most important keyboard shortcuts.

A conceptual layout:
```text
┌──────────────────────────────────────────────────────────────┐
│ File   Edit   View   Connection   Commands   Recording   Help │
├──────────────────────────────────────────────────────────────┤
│                                                              │
│                                                              │
│                     VT100 TERMINAL                           │
│                                                              │
│                  Configurable rows/columns                   │
│                                                              │
│                                                              │
├──────────────────────────────────────────────────────────────┤
│ > motor start                                                │
│ > get status                                                 │
│ > version                                                    │
├──────────────────────────────────────────────────────────────┤
│ Command: motor _                                             │
├──────────────────────────────────────────────────────────────┤
│ PCAN: Connected     Session: Motor ECU     REC: OFF          │
└──────────────────────────────────────────────────────────────┘
```
The terminal should receive the majority of the available space.
The command history and input should remain compact.
Allow resizing the relative panel heights where practical.
The terminal's character dimensions must be independent of the window's pixel dimensions.
Provide a connection configuration interface and convenient access to project/session management.
Incoming communication must never steal keyboard focus.

## 3. VT100 Terminal Emulator
Implement an actual terminal emulator, not a QTextEdit-based approximation.
The architecture must separate:
- Terminal parser.
- Terminal state.
- Character buffer.
- Terminal rendering.
- Qt widget interaction.

The terminal emulator must maintain an actual character grid.

### 3.1 Configurable dimensions
Default:
- Columns: 80.
- Rows: 23.

Both values must be configurable.
The implementation must support arbitrary reasonable terminal dimensions.
Changing dimensions should resize the terminal buffer while preserving existing content where practical.

### 3.2 Terminal functionality
Support commonly used VT100 and ANSI behavior:

#### Control characters
- CR
- LF
- BS
- TAB
- ESC
- BEL
- Other commonly used control characters where appropriate.

#### CSI commands
- Cursor positioning.
- Cursor movement.
- Cursor visibility.
- Erase display.
- Erase line.
- Character insertion/deletion.
- Line insertion/deletion.
- Scrolling.
- Scroll regions.
- Character attributes (SGR).
- Reset.

#### SGR attributes
Support:
- Foreground colors.
- Background colors.
- Bright colors.
- Bold.
- Underline.
- Reverse video.
- Reset attributes.

Support the standard 16-color palette and optionally 256-color sequences.

### 3.3 Parser robustness
The parser must:
- Handle fragmented escape sequences across incoming packets.
- Handle multiple escape sequences in one packet.
- Preserve parser state between input chunks.
- Handle malformed or unsupported sequences gracefully.
- Avoid corrupting the terminal state.
- Be independently unit-testable.

Do not implement the entire VT100 specification unnecessarily.
Prefer a well-established Python package where a suitable one exists.
Focus on a well-defined, extensible subset.
Document unsupported sequences.

### 3.4 Terminal rendering
Use a custom Qt widget backed by the terminal character grid.
Requirements:
- Monospaced font.
- Fixed character cell dimensions.
- Configurable colors and font size.
- Correct cursor rendering.
- Efficient redraws.
- Dirty-region updates where practical.
- No unnecessary full-widget redraw for every received byte.

The widget must correctly display changing character attributes and cursor positioning.

## 4. Terminal Text Selection and Clipboard
The terminal must behave like a selectable text-based display.
Implement mouse-based selection using the underlying character buffer, not rendered pixels alone.
Requirements:
- Click and drag to select text.
- Double-click to select a word.
- Triple-click to select a complete line.
- Shift+click to extend selection.
- Ctrl+C to copy selected text.
- Ctrl+A to select the entire visible screen.
- Right-click context menu.

Context menu:
- Copy.
- Select All.
- Clear Selection.
- Clear Terminal.

Clipboard contents should be plain text by default.
Preserve:
- Spaces.
- Line breaks.
- Character contents.

Do not include ANSI escape sequences in copied text.
Selection must work correctly with colored text, cursor positioning and individual field updates.
Incoming terminal data should not unexpectedly steal focus or clear the user's selection.
Define sensible selection invalidation behavior when the underlying screen changes.
Optionally support copying terminal contents as HTML with basic formatting.

## 5. Integrated Command-Line Interface
The CLI is a permanent component directly below the terminal.
Use a standard Qt input widget such as QLineEdit.
Do not implement a custom text editor unless there is a compelling technical reason.
The CLI should feel like a small developer shell.

### 5.1 Command input
Requirements:
- Single-line input.
- Monospaced font.
- Command history.
- Autocomplete.
- Command catalog integration.
- Configurable line endings.
- Optional local echo.
- Copy/paste support.
- Normal text editing behavior.

Where practical, support parameterized commands in addition to fixed ones.
Parts enclosed in angle brackets are placeholders that the user fills in; all other text is sent literally:

| Kind | Example |
|---|---|
| Fixed, one word | `help`, `password` |
| Fixed, several words | `page hello` |
| Parameterized | `digital_in set <name> <value>` |

Supported line endings:
- None.
- CR.
- LF.
- CRLF.

Do not silently modify command contents.
Allow sending arbitrary ASCII commands.
Optionally support explicit hexadecimal/raw byte input.

### 5.2 Command history display
Display the last 3–5 commands directly above the input field. The number of visible entries is configurable.
Requirements:
- Compact presentation.
- Chronological order.
- Clicking an entry loads it into the input field.
- Clicking an entry must not execute it.
- Session-specific history.
- Persistent history across application restarts.

Avoid storing duplicate consecutive commands.

### 5.3 Shell-like keyboard interaction
Support:

| Shortcut | Function |
|---|---|
| Up | Previous command |
| Down | Next command |
| Ctrl+R | Incremental history search |
| Tab | Autocomplete |
| Shift+Tab | Previous suggestion |
| Enter | Execute command |
| Esc | Close autocomplete |
| Ctrl+A | Select all input text |
| Ctrl+E | Move to end |
| Ctrl+U | Clear before cursor |
| Ctrl+K | Clear after cursor |
| Ctrl+W | Delete previous word |
| Ctrl+L | Clear terminal |
| Ctrl+C | Copy selected input text |
| Ctrl+X | Cut selected input text |
| Ctrl+V | Paste clipboard |
| Ctrl+Z | Undo |
| Ctrl+Y | Redo |

Use native Qt editing behavior wherever possible.
Preserve unfinished input when navigating command history.
When navigating back to the newest entry, restore the original unfinished input.
Provide a keyboard shortcut to focus the command input.
Incoming communication must never steal focus.
After executing a command, retain focus in the command input.

### 5.4 Command execution
When Enter is pressed:
1. Resolve an alias to the actual command, if applicable.
2. Apply the configured command termination.
3. Encode the command appropriately.
4. Send it through the active transport.
5. Add it to the command history.
6. Update the short history display.
7. Clear the input.

Do not execute commands when selecting autocomplete suggestions.
If disconnected, show clear feedback instead of silently discarding commands.
Ctrl+C must not accidentally trigger a transport interrupt.

## 6. ASCII Command Catalog
Implement a project-specific command catalog.
Each entry supports:
- `command`: Actual ASCII command sent to the device.
- `alias`: Optional short name.
- `description`: Human-readable description.
- `category`: Optional grouping.
- Optional parameter definitions/placeholders for future extensibility.

Example:
```json
{
  "command": "motor start",
  "alias": "start",
  "description": "Start the motor",
  "category": "Motor"
}
```
Another entry:
```json
{
  "command": "version",
  "alias": "",
  "description": "Show firmware version",
  "category": "System"
}
```
Important display rule:
**When an alias is empty, display the command itself.**
When an alias exists, display the alias as the short name.
The actual command string must always be transmitted, never the alias.

### 6.1 Command management
Provide a command manager allowing:
- Add.
- Edit.
- Delete.
- Duplicate.
- Categorize.
- Search.
- Import.
- Export.

Adding a command should be very quick.
Entering only the command must be sufficient. Alias and description are optional.
It should also be possible to add a command without opening the command manager: after a command has been typed, executed and found to work, a single action in the command-line interface adds it to the catalog.

### 6.2 Command catalog integration
The catalog should be accessible through:
- Command autocomplete.
- Searchable command browser.
- Optional categorized command list.
- Recently used commands.
- Optional keyboard shortcuts.

Autocomplete must match both aliases and actual commands.
Example:
```text
Input: sta

Suggestions:

start      motor start
status     get status
stop       motor stop
```
After selecting a suggestion, display the appropriate command representation in the input field.
Pressing Enter executes it.
Support arbitrary commands that are not in the catalog.
The command catalog belongs to the project, with optional session-specific extensions or overrides.

## 7. Autocomplete
Implement natural Tab-based autocomplete.
Requirements:
- Case-insensitive matching by default.
- Match aliases.
- Match actual command strings.
- Optionally include command history.
- Display multiple matches in a suggestion popup.
- Tab cycles forward.
- Shift+Tab cycles backward.
- Enter executes the selected command.
- Esc closes the popup.
- Keep the input freely editable.

Design the autocomplete component independently of the main window.
Avoid intrusive popups when only one unambiguous suggestion exists.
Support future parameter completion.

## 8. Transport Architecture
Create a clean transport abstraction.
The terminal must only consume and produce bytes.
It must not know whether communication happens over PCAN or TCP/IP.
Use separate transport implementations.
Define a common interface with appropriate PySide6 signals/slots.
Conceptually:
```python
class Transport:
    def connect(self) -> None: ...
    def disconnect(self) -> None: ...
    def send(self, data: bytes) -> None: ...
```
Expose signals for:
- Data received.
- Connection state changed.
- Errors.
- Optional transport status information.

Use appropriate QObject-based implementations.
Do not put transport-specific logic in the terminal widget.

## 9. PCAN Transport
Use PEAK-System PCAN-Basic.
PCAN support is a core feature.

### 9.1 Channel enumeration
Enumerate available PCAN channels/interfaces.
Display meaningful information:
- Channel handle.
- Interface name.
- Hardware information where available.
- Connection availability/status.

Do not hardcode a single adapter.

### 9.2 PCAN networks: Optional functionality
Important distinction:
PCAN-Basic channel enumeration is mandatory.
PCAN network enumeration/configuration is optional.
Do not assume that PCAN networks are a standard PCAN-Basic feature.
Investigate the actual functionality exposed by the installed PCAN API and driver versions.
If additional network-related functionality is available, expose it as an optional capability.
If unavailable, the application must work normally through standard PCAN-Basic channel selection.
Do not make network functionality a prerequisite for PCAN operation.
Gracefully handle differences in API and driver versions.

### 9.3 CAN configuration
Allow configuring:
- PCAN channel.
- CAN bitrate.
- Standard or extended identifiers.
- RX identifier.
- TX identifier.
- Classic CAN or CAN FD where supported.
- Relevant frame options.

Handle:
- Receive errors.
- Transmit errors.
- Bus-off.
- Connection loss.
- Hardware removal.
- Invalid configuration.

Implement asynchronous/nonblocking reception.
Never block the GUI thread.
Mock PCAN hardware in automated tests.

## 10. TCP/IP Transport
Implement TCP client communication.
Use QTcpSocket or another suitable Qt-native asynchronous implementation.
Configuration:
- Hostname/IP address.
- Port.
- Connection timeout.
- Optional automatic reconnect.
- Receive buffer size.

Requirements:
- Send arbitrary byte streams.
- Receive arbitrary byte streams.
- Correctly handle fragmented and concatenated TCP packets.
- No assumptions about message boundaries.
- Handle connection loss.
- Provide meaningful error reporting.
- Avoid blocking the GUI thread.

The transport should deliver raw received bytes to the terminal processing pipeline.

## 11. CAN-to-Terminal Stream Adapter
CAN is message-oriented, whereas TCP/IP is a byte stream.
Implement a dedicated CAN stream adapter.
Responsibilities:
- Convert incoming CAN frames into a byte stream.
- Split outgoing terminal bytes into CAN frames.
- Handle reassembly where required.
- Preserve ordering as far as the transport/protocol allows.
- Detect incomplete or lost messages where possible.

Make configurable:
- RX CAN identifier.
- TX CAN identifier.
- Standard/extended identifiers.
- Frame format.
- Payload encoding/framing.

Do not mix CAN framing logic with the VT100 parser.
Document the framing mechanism and its limitations.
Do not invent an application-specific framing protocol without clearly documenting it.
Keep the adapter independent of the terminal emulator.
Allow future support for CAN FD.

## 12. Projects and Sessions
Implement proper project and session management.
Distinguish between:
1. Global application settings.
2. Projects.
3. Sessions.
4. Runtime connection state.

### 12.1 Global settings
Persist using QSettings:
- Window geometry and state.
- General UI preferences.
- Default font.
- Appearance.
- Recent projects.
- General application preferences.

### 12.2 Projects
A project represents a reusable working environment.
Store projects as portable JSON or TOML files.
A project should contain:
- Project name.
- Description.
- Schema version.
- Default terminal configuration.
- Command catalog.
- Saved sessions.
- Default session.
- Relevant application-specific configuration.

Projects should be portable between computers.
Avoid unnecessary machine-specific absolute paths.

### 12.3 Sessions
A project can contain multiple named sessions.
Examples:
- ECU development.
- Motor controller.
- Bootloader.
- Diagnostic session.
- Production testing.

Each session can define:
- Transport type.
- PCAN channel/network selection.
- CAN bitrate.
- CAN RX/TX identifiers.
- Standard/extended identifiers.
- TCP/IP hostname.
- TCP/IP port.
- Terminal dimensions (optionally inherited from project defaults).
- Line ending.
- Local echo.
- Session-specific command extensions.
- Other connection settings.

### 12.4 Project/session workflow
Provide:
- New project.
- Open project.
- Save project.
- Save project as.
- Recent projects.
- Create session.
- Rename session.
- Duplicate session.
- Delete session.
- Switch session.
- Connect/disconnect active session.

Switching sessions must handle active connections safely.
Warn before abandoning an active connection when appropriate.

### 12.5 Configuration quality
Use typed configuration models and explicit validation.
Handle:
- Missing fields.
- Invalid settings.
- Unknown fields.
- Future schema versions.
- Configuration migrations.

Do not persist runtime objects such as sockets or transport instances.
Separate persisted configuration from runtime connection state.
Provide example project files.

## 13. Terminal Configuration
Allow configuring:
- Columns.
- Rows.
- Font family.
- Font size.
- Foreground/background colors.
- Color palette.
- Cursor appearance.
- Cursor visibility.
- Scrollback buffer size.

Default terminal dimensions:
- 80 columns.
- 23 rows.

Allow the terminal dimensions to be configured independently per session or inherited from project defaults.
Provide sensible defaults.

## 14. Recording and Playback
Implement a recording subsystem independent of the transport and terminal widget.
There are three distinct recording layers.

### 14.1 Raw communication recording
Record all transmitted and received data.
Each event should contain:
- High-resolution timestamp.
- Direction (RX/TX).
- Raw byte payload.
- Session identifier.
- Transport information.
- Optional CAN metadata.

Preserve exact raw data, including control characters and escape sequences.
The recording must be independent of terminal rendering.

### 14.2 Terminal state recording
The terminal emulator should expose its current state and notify observers when its contents change.
Record screen snapshots containing:
- Character grid.
- Character attributes.
- Cursor position.
- Cursor visibility.
- Terminal dimensions.
- Timestamp.

Optionally record individual screen changes or dirty regions to reduce storage requirements.

### 14.3 Screen refresh detection
Do not assume VT100 guarantees explicit full-screen refresh completion.
A device may:
- Clear the entire screen and redraw everything.
- Update individual fields.
- Update several screen regions independently.
- Continuously overwrite existing characters.
- Send a complete screen without explicitly indicating completion.

Implement configurable detection strategies:
1. Explicit completion marker: Configurable device-specific sequence.
2. Clear-screen detection: Detect ESC[2J and related sequences.
3. Heuristic detection: Detect likely full-screen redraw patterns.
4. Idle detection: Consider the screen stable after a configurable period without incoming data.
5. Manual snapshot: User-triggered capture.

Important:
A screen becoming idle does not prove that the target has finished rendering.
Likewise, a clear-screen command does not indicate completion of the subsequent redraw.
Represent these events as detected snapshots or probable refreshes, not guaranteed protocol-level completion.
Use the terminal emulator's internal state to detect screen changes.
Keep detection independent of the transport.
Allow future device-specific refresh detection implementations.

### 14.4 Recording UI
Provide:
- Start recording.
- Pause recording.
- Resume recording.
- Stop recording.
- Recording status indicator.
- Recording duration.
- Save recording.
- Load recording.
- Playback.
- Adjustable playback speed.
- Single-event stepping.
- Previous/next snapshot navigation.
- Export snapshots as plain text.

### 14.5 Recording format
Use a documented, versioned recording format.
Preserve:
- Original raw data.
- Timestamps.
- Event ordering.
- Session metadata.
- Terminal configuration.
- Relevant CAN metadata.

Playback must work without physical PCAN hardware or an active TCP connection.
Replay raw RX events through the same terminal processing pipeline.
Ensure replay timing can be accelerated, slowed down or stepped manually.

## 15. Keyboard Shortcuts and Clipboard
Provide natural clipboard integration throughout the application.

### 15.1 Command input
Use native Qt clipboard behavior.
Support:
- Ctrl+C: Copy selection.
- Ctrl+X: Cut selection.
- Ctrl+V: Paste.
- Ctrl+A: Select all.
- Ctrl+Z: Undo.
- Ctrl+Y: Redo.

Do not override standard editing shortcuts unnecessarily.

### 15.2 Terminal
Support:
- Mouse selection.
- Double-click word selection.
- Triple-click line selection.
- Shift+click selection extension.
- Ctrl+C copy.
- Ctrl+A select all.
- Right-click context menu.

Copying should extract text from the terminal buffer.
Do not copy ANSI escape sequences.
Ensure clipboard functionality works independently in the command input and terminal widget.

## 16. Threading and Performance
The GUI must remain responsive under continuous communication.
Requirements:
- No blocking communication operations in the GUI thread.
- Prefer Qt's event-driven architecture.
- Proper signal/slot communication.
- No busy waiting.
- Efficient receive buffering.
- Avoid excessive UI updates under high incoming data rates.
- Efficient terminal rendering.
- Safe disconnect handling.
- Correct cleanup of transport objects.
- No uncontrolled background threads.

Batch incoming data processing and UI updates where appropriate.
Recording must not introduce significant communication latency.

## 17. Suggested Project Structure
Use a modular structure similar to:
```text
src/
    app/
        main.py
        main_window.py

    terminal/
        terminal_parser.py
        terminal_emulator.py
        terminal_state.py
        terminal_widget.py
        terminal_selection.py

    cli/
        command_input.py
        command_history.py
        command_history_widget.py
        autocomplete.py

    commands/
        command_catalog.py
        command_manager.py
        command_models.py

    transports/
        transport_base.py
        pcan_transport.py
        tcp_transport.py

    protocols/
        can_stream_adapter.py

    projects/
        project.py
        session.py
        configuration.py
        project_manager.py

    recording/
        recorder.py
        recording_format.py
        playback.py
        screen_snapshots.py
        refresh_detection.py

    ui/
        connection_dialog.py
        command_manager_dialog.py
        settings_dialog.py
        project_dialog.py

    common/
        logging_config.py
        models.py

tests/
    test_terminal_parser.py
    test_terminal_emulator.py
    test_terminal_selection.py
    test_command_history.py
    test_command_catalog.py
    test_autocomplete.py
    test_can_stream_adapter.py
    test_recording.py
    test_playback.py
    test_project_configuration.py
    test_tcp_transport.py
    test_pcan_transport.py
```
Adjust the structure when there is a good architectural reason.
Do not create unnecessary abstraction layers or excessive numbers of tiny files.
Keep responsibilities clear.

## 18. Testing
Use pytest.
Core functionality must be independently testable.
Tests must not require physical PCAN hardware.
Implement automated tests for:

### Terminal
- Parser behavior.
- Fragmented escape sequences.
- Multiple escape sequences per chunk.
- Cursor positioning.
- Screen clearing.
- Scrolling.
- SGR attributes.
- Configurable dimensions.
- Terminal resizing.
- Text selection and clipboard extraction.

### CLI
- Command history.
- History navigation.
- Restoring unfinished input.
- Autocomplete.
- Alias resolution.
- Command termination.
- Clipboard behavior.

### Communication
- CAN framing and reassembly.
- TCP connection state.
- TCP data fragmentation.
- PCAN channel enumeration through mocks.
- Optional PCAN capability handling.
- Error handling.

### Projects
- Serialization/deserialization.
- Configuration validation.
- Schema migration.
- Session switching.
- Command catalog persistence.

### Recording
- Raw RX/TX recording.
- Event ordering.
- Timestamps.
- Screen snapshots.
- Playback.
- Playback speed.
- Snapshot navigation.

## 19. Documentation
Provide a README covering:
- Application purpose.
- Installation.
- Python requirements.
- Dependencies.
- PCAN driver/API requirements.
- PCAN channel configuration.
- Optional PCAN network functionality.
- TCP/IP configuration.
- Project and session management.
- Command catalog format.
- Recording format.
- Supported VT100 sequences.
- Known limitations.

Include example project and recording files where appropriate.
Document the CAN framing mechanism clearly.

## 20. Development Approach
Implement in manageable stages.
Do not attempt to implement the entire application in one enormous step.

### Stage 1: Architecture
- Inspect repository.
- Identify existing conventions.
- Establish module boundaries.
- Define configuration models.
- Define transport interface.
- Define terminal state model.

### Stage 2: Terminal core
- Implement parser.
- Implement character grid.
- Implement cursor and attributes.
- Implement scrolling.
- Add comprehensive unit tests.

### Stage 3: Terminal UI
- Implement custom Qt terminal widget.
- Implement rendering.
- Implement selection.
- Implement clipboard.
- Implement configurable dimensions.

### Stage 4: CLI
- Implement command input.
- Implement history.
- Implement short history display.
- Implement keyboard shortcuts.
- Implement autocomplete.

### Stage 5: Command catalog
- Implement command models.
- Implement aliases.
- Implement command manager.
- Integrate autocomplete.
- Add persistence.

### Stage 6: TCP/IP
- Implement asynchronous TCP client.
- Integrate transport interface.
- Test connection handling and fragmented data.

### Stage 7: PCAN
- Investigate actual PCAN-Basic API capabilities.
- Implement channel enumeration.
- Implement optional network functionality where available.
- Implement CAN configuration.
- Implement asynchronous reception and transmission.
- Add mocks and tests.

### Stage 8: CAN stream adapter
- Define framing.
- Implement TX/RX conversion.
- Test reassembly.
- Document limitations.

### Stage 9: Projects and sessions
- Implement portable project format.
- Implement session management.
- Implement persistence.
- Implement validation and migrations.

### Stage 10: Recording and playback
- Implement raw event recorder.
- Implement terminal snapshots.
- Implement refresh detection.
- Implement playback.

### Stage 11: Integration and polish
- Integrate all components.
- Add connection UI.
- Add recording UI.
- Add settings.
- Add keyboard shortcuts.
- Test complete workflows.
- Complete documentation.

Keep the application runnable throughout development.

## 21. General Quality Requirements
- Python 3.10+.
- PySide6.
- Type hints throughout.
- Clear separation of concerns.
- No unnecessary dependencies.
- No unnecessary abstractions.
- No blocking GUI operations.
- Proper exception handling.
- Meaningful logging.
- Explicit configuration validation.
- Automated tests for core functionality.
- Maintainable and readable code.
- Consistent naming conventions.
- Avoid excessive global state.

Use Qt-native mechanisms where they provide a natural solution.
Do not reinvent standard Qt functionality unnecessarily.
Do not sacrifice correctness for visual appearance.

## 22. Important Architectural Decisions
The following decisions are mandatory:
1. The terminal must be a real character-grid-based emulator, not a text editor approximation.
2. The terminal dimensions must be configurable. 80×23 is only the default.
3. The terminal must be independent of the communication transport.
4. PCAN-Basic channel enumeration is mandatory. PCAN network functionality is optional and must be capability-dependent.
5. TCP/IP must handle arbitrary byte streams correctly.
6. CAN framing must be separate from VT100 parsing.
7. The command-line input must remain permanently available below the terminal.
8. Command aliases are optional. If no alias is defined, display the actual command.
9. Command history and autocomplete are essential usability features.
10. Native clipboard functionality must work in both the CLI and terminal.
11. Projects must be portable and contain reusable sessions and command definitions.
12. Recording must preserve raw communication independently of terminal rendering.
13. Screen refresh detection must be treated as a heuristic unless the target provides an explicit completion marker.
14. Playback must work without physical communication hardware.

## 23. First Deliverable: Architecture Proposal
Before implementing the complete application, provide:
1. A short architecture overview.
2. Proposed module structure.
3. Main data models.
4. Transport interface design.
5. Terminal parser/emulator design.
6. Project/session configuration format.
7. Recording format proposal.
8. PCAN-Basic capability assessment, particularly channel enumeration versus optional network functionality.
9. Identified technical risks and proposed solutions.
10. A staged implementation plan.

Identify any assumptions that need clarification.
Do not invent PCAN API functionality. Verify actual API capabilities against available documentation or installed bindings.
After the architecture proposal, proceed with implementation in stages unless a genuinely blocking decision requires clarification.
At each stage:
- Implement working functionality.
- Add or update tests.
- Run the relevant tests.
- Report completed work.
- Identify remaining limitations.
- Keep the repository in a runnable state.

The final result should be a practical, reliable engineering tool for communicating with embedded devices, not merely a demonstration application.
