"""Dialogs for project and application settings.

Each edits a copy and offers it after `exec()`; nothing changes until the caller takes it over.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtGui import QColor, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from termy.core.project import LINE_ENDINGS, Project
from termy.ui.settings import CURSORS, Appearance

ENCODINGS = ("utf-8", "latin-1", "cp437", "ascii")


class _Dialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.body = QVBoxLayout(self)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

    def finish(self) -> None:
        self.body.addWidget(self.error)
        self.body.addWidget(self.buttons)

    def show_error(self, text: str) -> None:
        self.error.setText(f"⚠ {text}")
        self.error.show()


class ProjectDialog(_Dialog):
    """Host, port, channel and identifiers are in the connection bar."""

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__("Project Settings", parent)
        form = QFormLayout()
        self.name = QLineEdit(project.name)
        self.description = QLineEdit(project.description)
        self.line_ending = QComboBox()
        self.line_ending.addItems(list(LINE_ENDINGS))
        self.line_ending.setCurrentText(project.line_ending)
        self.local_echo = QCheckBox("Show sent commands in the terminal")
        self.local_echo.setChecked(project.local_echo)
        form.addRow("Name", self.name)
        form.addRow("Description", self.description)
        form.addRow("Line ending", self.line_ending)
        form.addRow("Local echo", self.local_echo)

        terminal = QGroupBox("Terminal")
        terminal_form = QFormLayout(terminal)
        config = project.terminal
        self.cols = QSpinBox(minimum=1, maximum=1000, value=config.cols)
        self.rows = QSpinBox(minimum=1, maximum=1000, value=config.rows)
        self.scrollback = QSpinBox(minimum=0, maximum=1_000_000, value=config.scrollback, singleStep=1000)
        self.encoding = QComboBox()
        self.encoding.addItems(ENCODINGS)
        if config.encoding not in ENCODINGS:
            self.encoding.addItem(config.encoding)
        self.encoding.setCurrentText(config.encoding)
        terminal_form.addRow("Columns", self.cols)
        terminal_form.addRow("Rows", self.rows)
        terminal_form.addRow("Scrollback lines", self.scrollback)
        terminal_form.addRow("Encoding", self.encoding)

        tcp = QGroupBox("TCP")
        tcp_form = QFormLayout(tcp)
        self.timeout = QSpinBox(minimum=1, maximum=600_000, value=project.tcp.timeout_ms, suffix=" ms")
        self.auto_reconnect = QCheckBox("Connect again when the connection is lost")
        self.auto_reconnect.setChecked(project.tcp.auto_reconnect)
        self.rx_buffer = QSpinBox(
            minimum=1, maximum=100_000_000, value=project.tcp.rx_buffer, suffix=" bytes", singleStep=4096
        )
        tcp_form.addRow("Timeout", self.timeout)
        tcp_form.addRow("Reconnect", self.auto_reconnect)
        tcp_form.addRow("Receive buffer", self.rx_buffer)

        self.body.addLayout(form)
        self.body.addWidget(terminal)
        self.body.addWidget(tcp)
        self.finish()

    def accept(self) -> None:
        if not self.name.text().strip():
            self.show_error("The project needs a name.")
            return
        super().accept()

    def apply_to(self, project: Project) -> None:
        project.name = self.name.text().strip()
        project.description = self.description.text()
        project.line_ending = self.line_ending.currentText()
        project.local_echo = self.local_echo.isChecked()
        project.terminal = replace(
            project.terminal,
            cols=self.cols.value(),
            rows=self.rows.value(),
            scrollback=self.scrollback.value(),
            encoding=self.encoding.currentText(),
        )
        project.tcp = replace(
            project.tcp,
            timeout_ms=self.timeout.value(),
            auto_reconnect=self.auto_reconnect.isChecked(),
            rx_buffer=self.rx_buffer.value(),
        )


class _ColorButton(QPushButton):
    def __init__(self, color: str) -> None:
        super().__init__()
        self.set_color(color)
        self.clicked.connect(self._pick)

    def set_color(self, color: str) -> None:
        self.color = color
        self.setText(color)
        swatch = QPixmap(24, 16)
        swatch.fill(QColor(color))
        self.setIcon(QIcon(swatch))
        self.setIconSize(swatch.size())

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self.color), self)
        if chosen.isValid():
            self.set_color(chosen.name())


class SettingsDialog(_Dialog):
    def __init__(self, appearance: Appearance, default_font: QFont, parent: QWidget | None = None) -> None:
        super().__init__("Settings", parent)
        form = QFormLayout()
        self._default_family = (
            default_font.families()[0] if default_font.families() else default_font.family()
        )
        self.font_family = QFontComboBox()
        self.font_family.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        self.font_family.setCurrentFont(QFont(appearance.font_family or self._default_family))
        self.font_size = QSpinBox(minimum=4, maximum=72, value=appearance.font_size, suffix=" pt")
        self.foreground = _ColorButton(appearance.foreground)
        self.background = _ColorButton(appearance.background)
        self.cursor_style = QComboBox()
        self.cursor_style.addItems([c.capitalize() for c in CURSORS])
        self.cursor_style.setCurrentIndex(CURSORS.index(appearance.cursor))
        self.history_rows = QSpinBox(minimum=1, maximum=20, value=appearance.history_rows)
        form.addRow("Font", self.font_family)
        form.addRow("Font size", self.font_size)
        form.addRow("Text", self.foreground)
        form.addRow("Background", self.background)
        form.addRow("Cursor", self.cursor_style)
        form.addRow("History rows", self.history_rows)
        self.body.addLayout(form)
        self.finish()

    @property
    def appearance(self) -> Appearance:
        family = self.font_family.currentFont().family()
        return Appearance(
            font_family="" if family == self._default_family else family,
            font_size=self.font_size.value(),
            foreground=self.foreground.color,
            background=self.background.color,
            cursor=CURSORS[self.cursor_style.currentIndex()],
            history_rows=self.history_rows.value(),
        )
