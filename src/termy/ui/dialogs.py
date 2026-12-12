"""Dialogs for project and application settings.

Each edits a copy and offers it after `exec()`; nothing changes until the caller takes it over.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPixmap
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
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from termy.core.project import LINE_ENDINGS, Project
from termy.core.refresh import parse_marker
from termy.ui.fonts import monospaced
from termy.ui.settings import HISTORY_ROWS, Appearance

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
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.RestoreDefaults
        )
        self.defaults_button = self.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
        self.defaults_button.setText("Restore Defaults")
        self.defaults_button.clicked.connect(lambda: self.restore_defaults())
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

    def finish(self) -> None:
        self.body.addWidget(self.error)
        self.body.addWidget(self.buttons)

    def restore_defaults(self) -> None:
        """Only the fields change; OK takes them over."""
        raise NotImplementedError

    def show_error(self, text: str) -> None:
        self.error.setText(f"⚠ {text}")
        self.error.show()


class ProjectDialog(_Dialog):
    """Host, port, net, channel and identifiers are in the connection dialog."""

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__("Project Settings", parent)
        form = QFormLayout()
        self.name = QLineEdit(project.name)
        self.line_ending = QComboBox()
        self.line_ending.addItems(list(LINE_ENDINGS))
        self.line_ending.setCurrentText(project.line_ending)
        self.local_echo = QCheckBox("Show sent commands in the terminal")
        self.local_echo.setChecked(project.local_echo)
        form.addRow("Name", self.name)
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
        tcp_form.addRow("Timeout", self.timeout)
        tcp_form.addRow("Reconnect", self.auto_reconnect)

        snapshots = QGroupBox("Automatic snapshots in recordings")
        snapshot_form = QFormLayout(snapshots)
        self.on_clear = QCheckBox("Before the device clears the screen")
        self.on_clear.setChecked(project.snapshots.on_clear)
        self.idle = QSpinBox(
            minimum=0, maximum=3_600_000, value=project.snapshots.idle_ms, suffix=" ms", singleStep=100
        )
        self.idle.setSpecialValueText("off")
        self.marker = QLineEdit(project.snapshots.marker)
        self.marker.setPlaceholderText(r"none, e.g. \x1b[6n")
        self.marker.setToolTip(r"Sequence after which the screen is complete. ESC is \x1b.")
        snapshot_form.addRow("Clear", self.on_clear)
        snapshot_form.addRow("Without data for", self.idle)
        snapshot_form.addRow("Marker", self.marker)

        self.body.addLayout(form)
        self.body.addWidget(terminal)
        self.body.addWidget(tcp)
        self.body.addWidget(snapshots)
        self.finish()

    def restore_defaults(self) -> None:
        """The name stays."""
        default = Project("")
        self.line_ending.setCurrentText(default.line_ending)
        self.local_echo.setChecked(default.local_echo)
        self.cols.setValue(default.terminal.cols)
        self.rows.setValue(default.terminal.rows)
        self.scrollback.setValue(default.terminal.scrollback)
        self.encoding.setCurrentText(default.terminal.encoding)
        self.timeout.setValue(default.tcp.timeout_ms)
        self.auto_reconnect.setChecked(default.tcp.auto_reconnect)
        self.on_clear.setChecked(default.snapshots.on_clear)
        self.idle.setValue(default.snapshots.idle_ms)
        self.marker.setText(default.snapshots.marker)

    def accept(self) -> None:
        if not self.name.text().strip():
            self.show_error("The project needs a name.")
            return
        try:
            parse_marker(self.marker.text())
        except ValueError as e:
            self.show_error(str(e))
            return
        super().accept()

    def apply_to(self, project: Project) -> None:
        project.name = self.name.text().strip()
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
        )
        project.snapshots = replace(
            project.snapshots,
            on_clear=self.on_clear.isChecked(),
            idle_ms=self.idle.value(),
            marker=self.marker.text(),
        )


class SizeDialog(_Dialog):
    """Columns and rows of the terminal, from the status bar."""

    def __init__(self, cols: int, rows: int, parent: QWidget | None = None) -> None:
        super().__init__("Terminal Size", parent)
        self.cols = QSpinBox(minimum=1, maximum=1000, value=cols)
        self.rows = QSpinBox(minimum=1, maximum=1000, value=rows)
        form = QFormLayout()
        form.addRow("Columns", self.cols)
        form.addRow("Rows", self.rows)
        self.body.addLayout(form)
        self.finish()

    def restore_defaults(self) -> None:
        default = Project("").terminal
        self.cols.setValue(default.cols)
        self.rows.setValue(default.rows)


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
        self.font_size = QSpinBox(minimum=4, maximum=72, suffix=" pt")
        self.foreground = _ColorButton(appearance.foreground)
        self.background = _ColorButton(appearance.background)
        self.history_rows = QSpinBox(minimum=HISTORY_ROWS[0], maximum=HISTORY_ROWS[1])
        self.connect_at_start = QCheckBox("Connect when termy starts with a project")
        self._show(appearance)
        form.addRow("Font", self.font_family)
        form.addRow("Font size", self.font_size)
        form.addRow("Text", self.foreground)
        form.addRow("Background", self.background)
        form.addRow("History rows", self.history_rows)
        form.addRow("Start", self.connect_at_start)
        self.body.addLayout(form)
        self.finish()

    def _show(self, appearance: Appearance) -> None:
        self._rest = appearance  # what the View menu sets
        self.font_family.setCurrentFont(QFont(appearance.font_family or self._default_family))
        self.font_size.setValue(appearance.font_size)
        self.foreground.set_color(appearance.foreground)
        self.background.set_color(appearance.background)
        self.history_rows.setValue(appearance.history_rows)
        self.connect_at_start.setChecked(bool(appearance.connect_at_start))

    def restore_defaults(self) -> None:
        """Also what the View menu sets."""
        self._show(Appearance())

    @property
    def appearance(self) -> Appearance:
        family = self.font_family.currentFont().family()
        return replace(
            self._rest,
            font_family="" if family == self._default_family else family,
            font_size=self.font_size.value(),
            foreground=self.foreground.color,
            background=self.background.color,
            history_rows=self.history_rows.value(),
            connect_at_start=int(self.connect_at_start.isChecked()),
        )


class TextDialog(QDialog):
    """Text to read, select and copy."""

    def __init__(self, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.text = QPlainTextEdit(text)
        self.text.setReadOnly(True)
        self.text.setFont(monospaced(10))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.copy_button = buttons.addButton("Copy All", QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(text))
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(buttons)
        self.resize(480, 300)
