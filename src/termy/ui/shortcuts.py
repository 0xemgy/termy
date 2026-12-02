"""Overview of the keyboard shortcuts: hint bar and F1 dialog."""

from __future__ import annotations

from html import escape

from PySide6.QtWidgets import QMessageBox, QWidget

INPUT = [
    ("Enter", "Send; an alias is replaced by its command"),
    ("Ctrl+Enter", "Send the line exactly as typed"),
    ("Tab, Shift+Tab", "Complete, next or previous suggestion; next placeholder"),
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
WINDOW = [
    ("F1", "This overview"),
    ("F6", "Go to the input"),
    ("Ctrl+N, Ctrl+O, Ctrl+S", "New project, open project, save project"),
]

INPUT_HINT = (
    "Tab complete · ↑↓ history · Ctrl+R search · Ctrl+D add to catalog · Ctrl+L clear · F1 all shortcuts"
)
TERMINAL_HINT = "Ctrl+C copy · Ctrl+A select screen · Esc go to input · F1 all shortcuts"


def overview_html() -> str:
    parts = []
    for title, rows in (("Input line", INPUT), ("Terminal", TERMINAL), ("Everywhere", WINDOW)):
        cells = "".join(
            f"<tr><td><b>{escape(k)}</b>&nbsp;&nbsp;</td><td>{escape(v)}</td></tr>" for k, v in rows
        )
        parts.append(f"<h3>{title}</h3><table>{cells}</table>")
    return "".join(parts)


def show_overview(parent: QWidget) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle("Keyboard shortcuts")
    box.setText(overview_html())
    box.exec()
