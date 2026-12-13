"""Display of a Screen: painting, scrolling, selection and clipboard."""

from __future__ import annotations

from html import escape
from itertools import groupby

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QMenu, QScrollBar, QWidget

from termy.term.screen import DEFAULT, RGB, Attrs, Line, Screen
from termy.term.selection import Position, Selection, Unit
from termy.ui.fonts import monospaced

FRAME_MS = 16
_MARGIN = QColor("#3b3b3b")  # around a grid that is smaller than the widget
_OTHER_WIDTH = 40  # pixels for the frame of the window
_OTHER_HEIGHT = 320  # pixels for title bar, menus, tool bars, command line and status bar
_FOREGROUND, _BACKGROUND = QColor("#d4d4d4"), QColor("#1e1e1e")
_SELECTION_FG, _SELECTION_BG = QColor("#ffffff"), QColor("#264f78")
_ANSI = [
    "#000000",
    "#cd3131",
    "#0dbc79",
    "#e5e510",
    "#2472c8",
    "#bc3fbc",
    "#11a8cd",
    "#e5e5e5",
    "#666666",
    "#f14c4c",
    "#23d18b",
    "#f5f543",
    "#3b8eea",
    "#d670d6",
    "#29b8db",
    "#ffffff",
]


def _palette() -> list[QColor]:
    """The 256 indexed colours: 16 ANSI, a 6x6x6 cube and 24 greys."""
    steps = (0, 95, 135, 175, 215, 255)
    cube = [QColor(r, g, b) for r in steps for g in steps for b in steps]
    return [QColor(c) for c in _ANSI] + cube + [QColor(v, v, v) for v in range(8, 248, 10)]


_PALETTE = _palette()


class _OverlayBar(QScrollBar):
    """Lies on the last column, so that it needs no room.

    It is there while older lines are shown, and when the mouse is at the right edge.
    """

    left = Signal()

    def leaveEvent(self, event: QEvent) -> None:
        super().leaveEvent(event)
        self.left.emit()


class TerminalWidget(QAbstractScrollArea):
    focus_input = Signal()  # the user wants to type
    erased = Signal(list)  # (row, first column, end) of the screen
    cleared = Signal()  # by the user
    resized = Signal(int, int)  # columns and rows, by the user
    hovered = Signal(int, int)  # row and column under the mouse from 1; 0, 0: none
    selection_changed = Signal()  # also while dragging
    fitted = Signal()  # the room it asks for may have changed

    def __init__(self, screen: Screen, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = screen
        self.selection = Selection(screen)
        self._following = True  # show the newest lines
        self._top = 0  # absolute number of the first shown line
        self._painted_scrolled = screen.scrolled
        self._live = screen  # the one of the device; `set_model` can show others
        self.more_actions: list[QAction] = []  # of the window, for the context menu
        self._fg, self._bg = _FOREGROUND, _BACKGROUND
        self._show_cursor = True
        self._clicks = 0
        self._click_position = QPoint()
        self._click_time = QTimer(self, singleShot=True, interval=QApplication.doubleClickInterval())
        self._frame = QTimer(self, singleShot=True, interval=FRAME_MS)
        self._frame.timeout.connect(self._show_changes)
        self._dragging = False
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.viewport().setMouseTracking(True)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        # Qt's own bar does the work, but is never shown: it would need room beside the grid.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.overlay = _OverlayBar(Qt.Orientation.Vertical, self)
        self.overlay.setCursor(Qt.CursorShape.ArrowCursor)
        self.overlay.hide()
        self.overlay.valueChanged.connect(self.verticalScrollBar().setValue)
        self.overlay.sliderReleased.connect(self._show_overlay)
        self.overlay.left.connect(lambda: self._show_overlay(at_edge=False))
        self._at_edge = False  # the mouse is where the bar appears
        self.verticalScrollBar().valueChanged.connect(self._on_vertical_scroll)
        self.horizontalScrollBar().valueChanged.connect(lambda: self.viewport().update())
        self.set_font(monospaced(11))

    # ------------------------------------------------------------------ public

    def set_font(self, font: QFont) -> None:
        metrics = QFontMetricsF(font)
        self._cell_width = max(1, round(metrics.horizontalAdvance("M")))
        self._cell_height = max(1, round(metrics.height()))
        self._ascent = round(metrics.ascent())
        self._fonts: dict[tuple[bool, bool], QFont] = {}
        for bold in (False, True):
            for italic in (False, True):
                f = QFont(font)
                f.setBold(bold)
                f.setItalic(italic)
                # Every character gets exactly one cell, whatever the font's fractional width is.
                spacing = self._cell_width - QFontMetricsF(f).horizontalAdvance("M")
                f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
                self._fonts[bold, italic] = f
        self._fit()
        self._update_scrollbars()
        self.viewport().update()

    def _fit(self) -> None:
        """Ask for enough room for all rows and columns, as far as the screen of the PC allows it."""
        wanted = self.sizeHint()
        width, height = wanted.width(), wanted.height()
        if screen := self.screen():
            available = screen.availableGeometry()
            height = min(height, available.height() - _OTHER_HEIGHT)
            width = min(width, available.width() - _OTHER_WIDTH)
        self.setMinimumSize(max(10 * self._cell_width, width), max(3 * self._cell_height, height))
        self.complete = (width, height) == (wanted.width(), wanted.height())  # all rows and columns fit
        self.fitted.emit()

    def set_colors(self, foreground: str, background: str) -> None:
        self._fg, self._bg = QColor(foreground), QColor(background)
        self.viewport().update()

    def set_cursor_shown(self, shown: bool) -> None:
        """Off: the cursor is never shown. On: as the device wants it."""
        self._show_cursor = shown
        self.viewport().update()

    def schedule_update(self) -> None:
        """The screen has changed. Painting happens once per frame."""
        if not self._frame.isActive():
            self._frame.start()

    def set_model(self, screen: Screen) -> None:
        """Show another screen, e.g. that of a playback."""
        self.model = screen
        self.selection = Selection(screen)
        self._following = True
        self._fit()
        self._show_changes(everything=True)
        self.selection_changed.emit()

    def clear_terminal(self) -> None:
        self.cleared.emit()  # first: a slot may switch to another model, which is then cleared
        self.selection.clear()
        self.model.clear()
        self._following = True
        self.schedule_update()
        self.selection_changed.emit()

    def copy(self) -> None:
        if text := self.selection.text:
            QGuiApplication.clipboard().setText(text)

    def copy_html(self) -> None:
        """With colours and styles; programs that know no HTML get the plain text."""
        if text := self.selection.text:
            data = QMimeData()
            data.setText(text)
            data.setHtml(self.selected_html())
            QGuiApplication.clipboard().setMimeData(data)

    def selected_html(self) -> str:
        span = self.selection.span
        numbers = range(span[0][0], span[1][0] + 1) if span else range(0)
        rows: list[tuple[Line, int, int]] = []
        for n in numbers:
            start, end = self.selection.columns(n) or (0, 0)
            rows.append((self.model.line_at(n), start, end))
        return lines_html(rows, self._fg, self._bg, self.model.reverse_screen)

    def screen_html(self, screen: Screen) -> str:
        """A whole screen with this widget's colours, e.g. a snapshot."""
        rows = [(line, 0, len(line.chars) - _blank_end(line)) for line in screen.lines]
        return lines_html(rows, self._fg, self._bg, screen.reverse_screen)

    @property
    def selected_count(self) -> int:
        """Characters that Copy would put on the clipboard."""
        return len(self.selection.text)

    def select_all(self) -> None:
        self.selection.select_screen()
        self.viewport().update()
        self.selection_changed.emit()

    def clear_selection(self) -> None:
        self.selection.clear()
        self.viewport().update()
        self.selection_changed.emit()

    def erase_selection(self) -> None:
        """Blank the selected text; the device may write there again (D43). Only on the live screen: the
        others show something that is kept."""
        span = self.selection.span
        if span is None or self.model is not self._live:
            return
        s = self.model
        rows: list[tuple[int, int, int]] = []  # of the screen; the scrollback is not part of a recording
        for number in range(span[0][0], span[1][0] + 1):
            if columns := self.selection.columns(number):
                s.erase(number, *columns)
                if number >= s.scrolled:
                    rows.append((number - s.scrolled, *columns))
        if rows:
            self.erased.emit(rows)
        self.clear_selection()

    def resize_screen(self, cols: int, rows: int) -> None:
        self.resized.emit(cols, rows)  # first: a slot may switch to another model, which is then resized
        self.selection.clear()
        self.model.resize(cols, rows)
        self._fit()
        self._show_changes(everything=True)
        self.selection_changed.emit()

    def sizeHint(self) -> QSize:
        return QSize(self.model.cols * self._cell_width, self.model.rows * self._cell_height)

    # ------------------------------------------------------------------ scrolling

    @property
    def _shown_rows(self) -> int:
        """The grid has a fixed size: more room doesn't show more rows."""
        fitting = self.viewport().height() // self._cell_height
        return max(1, min(self.model.rows, fitting))

    def _update_scrollbars(self) -> None:
        s = self.model
        last_top = s.end_line - self._shown_rows
        self._top = last_top if self._following else max(s.first_line, min(self._top, last_top))
        bar = self.verticalScrollBar()
        bar.blockSignals(True)
        bar.setRange(0, last_top - s.first_line)
        bar.setPageStep(self._shown_rows)
        bar.setValue(self._top - s.first_line)
        bar.blockSignals(False)
        fitting = self.viewport().width() // self._cell_width
        self.horizontalScrollBar().setRange(0, max(0, s.cols - fitting))
        self.horizontalScrollBar().setPageStep(max(1, fitting))
        self._show_overlay()

    def _show_overlay(self, at_edge: bool | None = None) -> None:
        if at_edge is not None:
            self._at_edge = at_edge
        bar, overlay = self.verticalScrollBar(), self.overlay
        overlay.blockSignals(True)
        overlay.setRange(bar.minimum(), bar.maximum())
        overlay.setPageStep(bar.pageStep())
        overlay.setValue(bar.value())
        overlay.blockSignals(False)
        wanted = not self._following or self._at_edge or overlay.underMouse() or overlay.isSliderDown()
        overlay.setVisible(bar.maximum() > 0 and wanted)
        width, area = overlay.sizeHint().width(), self.viewport().geometry()
        overlay.setGeometry(area.right() + 1 - width, area.top(), width, area.height())

    def _on_vertical_scroll(self, value: int) -> None:
        self._following = value == self.verticalScrollBar().maximum()
        self._top = self.model.first_line + value
        self._show_overlay()
        self.viewport().update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_scrollbars()
        self.viewport().update()  # the grid may have moved

    # ------------------------------------------------------------------ painting

    def _show_changes(self, everything: bool = False) -> None:
        s = self.model
        old_top = self._top
        self._update_scrollbars()
        if everything or s.scrolled != self._painted_scrolled or self._top != old_top:
            self.viewport().update()
        else:
            for row in {*s.dirty, self._painted_cursor_row, s.y}:
                self.viewport().update(self._row_rect(s.scrolled + row))
        self._painted_scrolled = s.scrolled
        self._painted_cursor_row = s.y
        s.dirty.clear()

    _painted_cursor_row = 0

    def _row_rect(self, number: int) -> QRect:
        y = (number - self._top) * self._cell_height
        return QRect(0, y, self.viewport().width(), self._cell_height)

    @property
    def _left(self) -> int:
        """The grid is centred in a wider window."""
        return max(0, (self.viewport().width() - self.model.cols * self._cell_width) // 2)

    def _x(self, column: int) -> int:
        return self._left + (column - self.horizontalScrollBar().value()) * self._cell_width

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self.viewport())
        region = event.region()
        painter.fillRect(event.rect(), _MARGIN)  # around the grid, so that its size can be seen
        s = self.model
        for number in range(self._top, self._top + self._shown_rows):
            if s.first_line <= number < s.end_line and region.intersects(self._row_rect(number)):
                self._paint_line(painter, number, s.line_at(number))

    def _paint_line(self, painter: QPainter, number: int, line: Line) -> None:
        s = self.model
        y = (number - self._top) * self._cell_height
        default_bg = self._fg if s.reverse_screen else self._bg
        painter.fillRect(self._x(0), y, s.cols * self._cell_width, self._cell_height, default_bg)
        selected = self.selection.columns(number) or (0, 0)
        here = s.cursor_visible and number == s.scrolled + s.y and self._show_cursor
        cursor = s.x if here else -1
        count = min(len(line.chars), s.cols)
        start = 0
        while start < count:
            # A run has one look; selection and cursor end it.
            attrs, marked = line.attrs[start], selected[0] <= start < selected[1]
            end = start + 1
            if start != cursor:
                while (
                    end < count
                    and end != cursor
                    and line.attrs[end] == attrs
                    and (selected[0] <= end < selected[1]) == marked
                ):
                    end += 1
            fg, bg = self._colors(attrs)
            if marked:
                fg, bg = _SELECTION_FG, _SELECTION_BG
            if start == cursor:
                fg, bg = bg, fg
            self._paint_run(painter, y, start, "".join(line.chars[start:end]), attrs, fg, bg)
            start = end

    def _paint_run(
        self, painter: QPainter, y: int, start: int, text: str, attrs: Attrs, fg: QColor, bg: QColor
    ) -> None:
        x, width = self._x(start), len(text) * self._cell_width
        painter.fillRect(x, y, width, self._cell_height, bg)
        painter.setPen(fg)
        painter.setFont(self._fonts[attrs.bold, attrs.italic])
        if text.isascii():
            if not text.isspace():
                painter.drawText(x, y + self._ascent, text)
        else:
            # Characters from another font may have another width.
            for i, char in enumerate(text):
                painter.drawText(x + i * self._cell_width, y + self._ascent, char)
        if attrs.underline:
            painter.fillRect(x, y + self._ascent + 1, width, 1, fg)

    def _colors(self, attrs: Attrs) -> tuple[QColor, QColor]:
        return _colors(attrs, self._fg, self._bg, self.model.reverse_screen)

    # ------------------------------------------------------------------ mouse

    def _position(self, point: QPoint, rounded: bool) -> Position:
        """Position under a point. Rounded: the nearest gap between characters."""
        offset = self._cell_width // 2 if rounded else 0
        column = (point.x() - self._left + offset) // self._cell_width + self.horizontalScrollBar().value()
        row = max(0, min(point.y() // self._cell_height, self._shown_rows - 1))
        return self._top + row, max(0, min(column, self.model.cols))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() is not Qt.MouseButton.LeftButton:
            return
        point = event.position().toPoint()
        near = (point - self._click_position).manhattanLength() < QApplication.startDragDistance()
        self._clicks = self._clicks + 1 if self._click_time.isActive() and near else 1
        self._click_position = point
        self._click_time.start()
        unit = (Unit.CHARACTER, Unit.WORD, Unit.LINE)[(self._clicks - 1) % 3]
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.selection.extend(self._position(point, True))
        else:
            self.selection.start(self._position(point, unit is Unit.CHARACTER), unit)
        self._dragging = True
        self.viewport().update()
        self.selection_changed.emit()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self.mousePressEvent(event)  # Qt reports the second press only here

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Leave:
            self.hovered.emit(0, 0)
            # Later: only then it is known whether the mouse went to the bar.
            QTimer.singleShot(0, self, lambda: self._show_overlay(at_edge=False))
        return super().viewportEvent(event)

    def _emit_hovered(self, point: QPoint) -> None:
        number, column = self._position(point, rounded=False)
        inside = point.y() < self._shown_rows * self._cell_height and point.x() >= self._left
        inside = inside and column < self.model.cols
        row = number - self.model.scrolled + 1
        self.hovered.emit(*((row, column + 1) if inside and row > 0 else (0, 0)))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._emit_hovered(event.position().toPoint())
        edge = self.viewport().width() - self.overlay.sizeHint().width()
        if (at_edge := event.position().x() >= edge and not self._dragging) != self._at_edge:
            self._show_overlay(at_edge)
        if self._dragging:
            point = event.position().toPoint()
            bar = self.verticalScrollBar()
            if point.y() < 0:
                bar.setValue(bar.value() - 1)
            elif point.y() >= self._shown_rows * self._cell_height:
                bar.setValue(bar.value() + 1)
            self.selection.extend(self._position(point, self._clicks % 3 == 1))
            self.viewport().update()
            self.selection_changed.emit()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False

    # ------------------------------------------------------------------ keyboard and menu

    def event(self, event: QEvent) -> bool:
        # Keep Ctrl+C and Ctrl+A here, even if the window uses them for something else.
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and (
                event.matches(QKeySequence.StandardKey.Copy)
                or event.matches(QKeySequence.StandardKey.SelectAll)
            )
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all()
        elif event.key() == Qt.Key.Key_Escape:
            self.focus_input.emit()
        elif event.key() == Qt.Key.Key_L and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.clear_terminal()
        else:
            super().keyPressEvent(event)  # arrows and page keys scroll

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = self.context_menu()
        menu.exec(event.globalPos())
        menu.deleteLater()

    def context_menu(self) -> QMenu:
        menu = QMenu(self)
        has_selection = self.selection.span is not None
        copy = QAction("Copy", menu, enabled=has_selection)
        copy.setShortcut(QKeySequence.StandardKey.Copy)
        copy.triggered.connect(self.copy)
        html = QAction("Copy as HTML", menu, enabled=has_selection)
        html.triggered.connect(self.copy_html)
        everything = QAction("Select All", menu)
        everything.setShortcut(QKeySequence.StandardKey.SelectAll)
        everything.triggered.connect(self.select_all)
        live = self.model is self._live
        erase = QAction("Clear Selection", menu, enabled=has_selection and live)
        erase.triggered.connect(self.erase_selection)
        clear = QAction("Clear Terminal", menu)
        clear.setShortcut(QKeySequence("Ctrl+L"))
        clear.triggered.connect(self.clear_terminal)
        menu.addActions([copy, html, everything])
        menu.addSeparator()
        menu.addActions([erase, clear])
        if self.more_actions:
            menu.addSeparator()
            menu.addActions(self.more_actions)
        return menu


def lines_html(rows: list[tuple[Line, int, int]], fg: QColor, bg: QColor, reverse_screen: bool) -> str:
    """Rows as (line, first column, end column) in HTML, with colours and styles."""
    style = f"font-family:monospace;color:{fg.name()};background:{bg.name()}"
    return (
        f'<pre style="{style}">{"<br>".join(_row_html(*row, fg, bg, reverse_screen) for row in rows)}</pre>'
    )


def _row_html(line: Line, start: int, end: int, fg: QColor, bg: QColor, reverse_screen: bool) -> str:
    parts: list[str] = []
    for attrs, cells in groupby(range(start, end), key=lambda x: line.attrs[x]):
        fore, back = _colors(attrs, fg, bg, reverse_screen)
        style = f"color:{fore.name()};background:{back.name()}"
        style += ";font-weight:bold" * attrs.bold + ";font-style:italic" * attrs.italic
        style += ";text-decoration:underline" * attrs.underline
        parts.append(f'<span style="{style}">{escape("".join(line.chars[x] for x in cells))}</span>')
    return "".join(parts)


def _blank_end(line: Line) -> int:
    """Untouched blanks at the end of a line."""
    count = 0
    for char, attrs in zip(reversed(line.chars), reversed(line.attrs), strict=True):
        if char != " " or attrs != DEFAULT:
            break
        count += 1
    return count


def _colors(attrs: Attrs, fg: QColor, bg: QColor, reverse_screen: bool) -> tuple[QColor, QColor]:
    fore, back = _color(attrs.fg, fg), _color(attrs.bg, bg)
    return (back, fore) if attrs.reverse != reverse_screen else (fore, back)


def _color(value: int | None, default: QColor) -> QColor:
    if value is None:
        return default
    return QColor.fromRgb(value & 0xFFFFFF) if value & RGB else _PALETTE[value]
