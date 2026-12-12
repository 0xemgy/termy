"""termy's own keyboard shortcuts, in one place: hint bar and overview.

F1 to F12 belong to the commands; termy only uses Ctrl+F3 and Ctrl+F4 (ADR-024, ADR-027).
"""

from __future__ import annotations

from html import escape

from PySide6.QtWidgets import QMessageBox, QWidget

from termy.core.commands import Catalog

INPUT = [
    ("Enter", "Send; an alias is replaced by its command. With suggestions open: take the selected one"),
    ("Ctrl+Enter", "Send the line exactly as typed"),
    ("Tab, Shift+Tab", "Complete the command or the word, next or previous suggestion; next placeholder"),
    ("Esc", "Close the suggestions and restore the typed text"),
    ("Up, Down", "Previous and next command; suggestion, if the list is open"),
    ("Ctrl+R", "Search the history"),
    ("Ctrl+D", "Add the line, or the last command, to the catalog"),
    ("Ctrl+L", "Clear the terminal"),
    ("Ctrl+E", "Go to the end"),
    ("Ctrl+U, Ctrl+K", "Delete before or after the cursor"),
    ("Ctrl+W", "Delete the previous word"),
    ("Ctrl+A, C, X, V, Z, Y", "Select all, copy, cut, paste, undo, redo"),
]
TERMINAL = [
    ("Drag, double-click, triple-click", "Select text, a word, a line"),
    ("Shift+click", "Extend the selection"),
    ("Ctrl+C, Ctrl+A", "Copy, select the screen"),
    ("Esc", "Go to the input"),
]
COMMANDS = [
    ("Left click", "Send the command (buttons and history)"),
    ("Right click", "Put the command into the input"),
    ("F1 to F12", "Send one of the first twelve commands, or put it into the input, as set for the command"),
]
WINDOW = [
    ("Ctrl+F3, Ctrl+F4", "Connect, disconnect"),
    ("Pause", "Pause or resume the display"),
    ("Ctrl+N, Ctrl+O, Ctrl+S", "New project, open project, save project"),
]

INPUT_HINT = "Tab complete · ↑↓ history · Ctrl+R search · Ctrl+D add to catalog · Ctrl+L clear"
TERMINAL_HINT = "Ctrl+C copy · Ctrl+A select screen · Esc go to input"


def overview_html(commands: Catalog | None = None) -> str:
    own = [(key, c.name) for key, c in commands.keys] if commands else []
    parts = []
    for title, rows in (
        ("Input line", INPUT),
        ("Terminal", TERMINAL),
        ("Commands", COMMANDS),
        ("Everywhere", WINDOW),
        ("Shortcuts of the project's commands", own),
    ):
        if not rows:
            continue
        cells = "".join(
            f"<tr><td><b>{escape(k)}</b>&nbsp;&nbsp;</td><td>{escape(v)}</td></tr>" for k, v in rows
        )
        parts.append(f"<h3>{title}</h3><table>{cells}</table>")
    return "".join(parts)


def show_overview(parent: QWidget, commands: Catalog | None = None) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle("Keyboard shortcuts")
    box.setText(overview_html(commands))
    box.exec()
