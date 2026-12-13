"""Dialogs for the settings, except those of the connection.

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
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from termy.core.project import LINE_ENDINGS, Project, TerminalConfig
from termy.ui.fonts import monospaced
from termy.ui.settings import HISTORY_ROWS, Appearance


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
    """All settings except the connection: of the project, and the appearance for all projects (ADR-037)."""

    def __init__(
        self,
        project: Project,
        appearance: Appearance,
        default_font: QFont,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Settings", parent)
        self._default_family = (
            default_font.families()[0] if default_font.families() else default_font.family()
        )
        self.tabs = QTabWidget()
        of_project = f"Saved in the project “{project.name}”"
        self._add_tab("Project", of_project, self._project_page())
        self._add_tab("Terminal", of_project, self._terminal_page())
        self._add_tab("Appearance", "For all projects", self._appearance_page())
        self._add_tab("General", "For all projects", self._general_page())
        self.body.addWidget(self.tabs)
        self.finish()
        self.defaults_button.setToolTip("Only of the tab that is shown")
        self.name.setText(project.name)
        self._show_project(project)
        self._show_terminal(project.terminal)
        self._show_appearance(appearance)
        self._show_general(appearance)

    def _add_tab(self, title: str, note: str, form: QFormLayout) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        scope = QLabel(note)
        scope.setEnabled(False)
        layout.addWidget(scope)
        layout.addLayout(form)
        layout.addStretch(1)
        self.tabs.addTab(page, title)

    # ------------------------------------------------------------------ pages

    def _project_page(self) -> QFormLayout:
        self.name = QLineEdit()
        self.line_ending = QComboBox()
        self.line_ending.addItems(list(LINE_ENDINGS))
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Line ending", self.line_ending)
        return form

    def _terminal_page(self) -> QFormLayout:
        self.cols = QSpinBox(minimum=1, maximum=1000)
        self.rows = QSpinBox(minimum=1, maximum=1000)
        self.terminal_history = QSpinBox(minimum=0, maximum=1_000_000, singleStep=1000, suffix=" lines")
        self.terminal_history.setToolTip("Output of the device that is kept above the screen, to scroll back")
        form = QFormLayout()
        form.addRow("Columns", self.cols)
        form.addRow("Rows", self.rows)
        form.addRow("Terminal history", self.terminal_history)
        return form

    def _appearance_page(self) -> QFormLayout:
        self.font_family = QFontComboBox()
        self.font_family.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        self.font_size = QSpinBox(minimum=4, maximum=72, suffix=" pt")
        self.foreground = _ColorButton("#000000")
        self.background = _ColorButton("#000000")
        self.show_cursor = QCheckBox("Show the cursor of the terminal")
        self.history_rows = QSpinBox(minimum=HISTORY_ROWS[0], maximum=HISTORY_ROWS[1], suffix=" rows")
        self.history_rows.setToolTip("Rows that are visible above the input. Older commands are scrolled to.")
        form = QFormLayout()
        form.addRow("Font", self.font_family)
        form.addRow("Font size", self.font_size)
        form.addRow("Text", self.foreground)
        form.addRow("Background", self.background)
        form.addRow("Cursor", self.show_cursor)
        form.addRow("Command history", self.history_rows)
        return form

    def _general_page(self) -> QFormLayout:
        self.connect_at_start = QCheckBox("Connect when termy starts with a project")
        form = QFormLayout()
        form.addRow("Start", self.connect_at_start)
        return form

    # ------------------------------------------------------------------ values

    def _show_project(self, project: Project) -> None:
        """Not the name, which has no default."""
        self.line_ending.setCurrentText(project.line_ending)

    def _show_terminal(self, config: TerminalConfig) -> None:
        self.cols.setValue(config.cols)
        self.rows.setValue(config.rows)
        self.terminal_history.setValue(config.scrollback)

    def _show_appearance(self, appearance: Appearance) -> None:
        self.font_family.setCurrentFont(QFont(appearance.font_family or self._default_family))
        self.font_size.setValue(appearance.font_size)
        self.foreground.set_color(appearance.foreground)
        self.background.set_color(appearance.background)
        self.show_cursor.setChecked(bool(appearance.show_cursor))
        self.history_rows.setValue(appearance.history_rows)

    def _show_general(self, appearance: Appearance) -> None:
        self.connect_at_start.setChecked(bool(appearance.connect_at_start))

    def restore_defaults(self) -> None:
        """Of the tab that is shown, so that nothing changes unseen."""
        default = Project("")
        [
            lambda: self._show_project(default),
            lambda: self._show_terminal(default.terminal),
            lambda: self._show_appearance(Appearance()),
            lambda: self._show_general(Appearance()),
        ][self.tabs.currentIndex()]()

    def accept(self) -> None:
        if not self.name.text().strip():
            self.tabs.setCurrentIndex(0)
            self.show_error("The project needs a name.")
            return
        super().accept()

    def apply_to(self, project: Project) -> None:
        project.name = self.name.text().strip()
        project.line_ending = self.line_ending.currentText()
        project.terminal = replace(
            project.terminal,
            cols=self.cols.value(),
            rows=self.rows.value(),
            scrollback=self.terminal_history.value(),
        )

    @property
    def appearance(self) -> Appearance:
        family = self.font_family.currentFont().family()
        return Appearance(
            font_family="" if family == self._default_family else family,
            font_size=self.font_size.value(),
            foreground=self.foreground.color,
            background=self.background.color,
            show_cursor=int(self.show_cursor.isChecked()),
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
