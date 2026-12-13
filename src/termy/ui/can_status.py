"""CAN bus in the status bar: bus state, bus load, TX and RX. The rest is in a popup above it (ADR-037)."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QFont,
    QFontMetrics,
    QHelpEvent,
    QHideEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from termy.core.project import CanConfig
from termy.transport.pcan import TICK, BusState, BusStats, PcanChannel
from termy.ui.counters import Counters, short_count

_BLUE, _GOOD, _WARNING, _SERIOUS, _CRITICAL = "#257de0", "#0aac23", "#fbb315", "#f18a59", "#dc3c3d"
_LOAD_WARNING, _LOAD_CRITICAL = 0.7, 0.9
_HISTORY_SECONDS = 60
_SHOW_DELAY, _HIDE_DELAY = 200, 400  # ms; the mouse needs time to get from the bar into the popup

# Symbol and text carry the state as well, not only the colour.
_STATE_LOOK = {
    BusState.OK: ("●", _GOOD),
    BusState.LIGHT: ("▲", _WARNING),
    BusState.HEAVY: ("▲", _WARNING),
    BusState.PASSIVE: ("◆", _SERIOUS),
    BusState.OFF: ("■", _CRITICAL),
}
_LOST = "Received frames were lost: termy read them too late. Output of the device may be missing."
_BUS_OFF_HELP = (
    "Bus off: too many errors. The channel is off the bus, and waiting frames were discarded. "
    "Check wiring, termination and bitrate. Then move the mouse over the bus state in the status bar "
    "and press Reset bus. "
    "If that does not help, unplug the adapter and plug it in again."
)

_BUS_OFF_HELP_HERE = (
    "<b>Bus off:</b> too many errors. The channel is off the bus, and waiting frames were discarded.<br>"
    "Check wiring, termination and bitrate, then press Reset bus.<br>"
    "If that does not help, unplug the adapter and plug it in again."
)


class LoadMeter(QWidget):
    """Bus load in the popup: the last minute, a bar with the current value, single values under the mouse.

    Not in the status bar (user, 2026-12-03).
    """

    def __init__(self, width: int, lines: int, history: deque[float], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.history = history
        self._size = QSize(width, lines * self.fontMetrics().height() + 4)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

    def sizeHint(self) -> QSize:
        return self._size

    def _plot_rect(self) -> QRectF:
        return QRectF(0.5, 1.5, self.width() - 1, self.height() - 8)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        load = self.history[-1] if self.history else 0.0
        fill = QColor(_CRITICAL if load >= _LOAD_CRITICAL else _WARNING if load >= _LOAD_WARNING else _BLUE)
        track = QColor(fill)
        track.setAlpha(60)
        plot = self._plot_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        bar = QRectF(0, self.height() - 5, self.width(), 4)
        painter.drawRoundedRect(bar, 2, 2)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * load, bar.height()), 2, 2)
        if len(self.history) > 1:
            step = plot.width() / ((self.history.maxlen or 2) - 1)
            x0 = plot.right() - step * (len(self.history) - 1)
            points = [
                QPointF(x0 + i * step, plot.bottom() - v * plot.height()) for i, v in enumerate(self.history)
            ]
            painter.setPen(QPen(QColor(_BLUE), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(QPolygonF(points))

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            QToolTip.showText(event.globalPos(), self._tooltip(event.x()), self)
            return True
        return super().event(event)

    def _tooltip(self, x: float) -> str:
        plot = self._plot_rect()
        step = plot.width() / ((self.history.maxlen or 2) - 1)
        back = round((plot.right() - x) / step)
        if 0 <= back < len(self.history):
            return f"{self.history[-1 - back]:.0%}, {back * TICK:.0f} s ago"
        return ""


# Rows of the popup: name, and what the value means, as a tooltip.
_STATE, _LOAD, _TX, _RX, _ALL, _ERRORS, _OVERRUNS = range(7)
_ROWS = [
    ("Bus state", "From OK over light, heavy and passive to bus off: more and more errors on the bus"),
    ("Bus load", "Without error frames and repetitions"),
    ("TX", "Frames handed to the adapter. Whether a device received them is not known."),
    ("RX", "Frames received with the RX ID of the connection"),
    ("RX all", "Frames received with any identifier"),
    ("Errors", "Error counters of the CAN controller"),
    ("Overruns", "How often received frames were lost, because they were read too late"),
]


class CanDetails(QFrame):
    """Popup above the status bar while the mouse is over the bus. It never takes the focus."""

    def __init__(self, anchor: QWidget, history: deque[float]) -> None:
        super().__init__(anchor, Qt.WindowType.ToolTip | Qt.WindowType.WindowDoesNotAcceptFocus)
        self._anchor = anchor
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.help = QLabel(_BUS_OFF_HELP_HERE)
        self.help.setWordWrap(True)
        self.help.hide()
        table = QGridLayout()
        table.setHorizontalSpacing(16)
        table.setColumnStretch(1, 1)
        self.names, self.values = [], []
        for row, (name, tip) in enumerate(_ROWS):
            for column, (labels, text) in enumerate(((self.names, name), (self.values, ""))):
                label = QLabel(text)
                label.setToolTip(tip)
                labels.append(label)
                table.addWidget(label, row, column)
        self.meter = LoadMeter(320, 3, history)
        self.reset_button = QPushButton("Reset bus")
        self.reset_button.setToolTip(
            "Reopen the channel to leave bus-off.\nFrames that were not sent yet are discarded."
        )
        self.counters_button = QPushButton("Reset counters")
        self.counters_button.setToolTip("Frames, overruns and peak load start again at zero")
        buttons = QHBoxLayout()
        for button in (self.reset_button, self.counters_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            buttons.addWidget(button)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(self.help)
        layout.addLayout(table)
        layout.addWidget(self.meter)
        layout.addLayout(buttons)
        self._show_timer = QTimer(self, singleShot=True, interval=_SHOW_DELAY)
        self._show_timer.timeout.connect(self.show_now)
        self._hide_timer = QTimer(self, singleShot=True, interval=_HIDE_DELAY)
        self._hide_timer.timeout.connect(self.hide)
        # It would stay above other programs.
        QApplication.instance().applicationStateChanged.connect(self._on_application_state)  # type: ignore[union-attr]

    def show_soon(self) -> None:
        self._hide_timer.stop()
        if not self.isVisible():
            self._show_timer.start()

    def show_now(self) -> None:
        self._show_timer.stop()
        self._hide_timer.stop()
        self.show()
        self.place()

    def hide_soon(self) -> None:
        self._show_timer.stop()
        self._hide_timer.start()

    def hide_now(self) -> None:
        self._show_timer.stop()
        self._hide_timer.stop()
        self.hide()

    def place(self) -> None:
        self.adjustSize()
        corner = self._anchor.mapToGlobal(QPoint(0, 0))
        area = self._anchor.screen().availableGeometry()
        x = min(corner.x(), area.right() - self.width())
        self.move(max(area.left(), x), max(area.top(), corner.y() - self.height()))

    def enterEvent(self, event: QEnterEvent) -> None:
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        if self.isVisible():  # a late event must not cancel the next showing
            self._hide_timer.start()
        super().leaveEvent(event)

    def _on_application_state(self, state: Qt.ApplicationState) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            self.hide_now()

    def show_stats(self, stats: BusStats, config: CanConfig) -> None:
        off = stats.state is BusState.OFF
        self.help.setVisible(off)
        self.reset_button.setEnabled(True)
        self.reset_button.setStyleSheet(f"border: 2px solid {_CRITICAL}; padding: 1px 6px;" if off else "")
        errors = "none recently"
        if stats.tx_errors is not None or stats.rx_errors is not None:
            errors = f"TX {stats.tx_errors or 0}, RX {stats.rx_errors or 0}"
        self.names[_TX].setText(f"TX {_id(config.tx_id)}")
        self.names[_RX].setText(f"RX {_id(config.rx_id)}")
        for row, value in (
            (_STATE, f"<b>{stats.state.value}</b>"),
            (_LOAD, f"{stats.load:.0%}, peak {stats.peak:.0%}"),
            (_TX, f"{stats.tx_frames}"),
            (_RX, f"{stats.rx_own}"),
            (_ALL, f"{stats.rx_frames}"),
            (_ERRORS, errors),
            (_OVERRUNS, f"{stats.overruns}"),
        ):
            self.values[row].setText(value)
        if self.isVisible():
            self.place()


class CanStatus(QWidget):
    problem = Signal(str)  # bus off, with what the user can do about it, or lost frames

    def __init__(self, channel: PcanChannel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._channel = channel
        self._config = CanConfig()
        self._state = BusState.OK
        self._overruns = 0
        self._connected = False
        self._history: deque[float] = deque(maxlen=int(_HISTORY_SECONDS / TICK))
        self.state_label = QLabel()
        self.load_label = QLabel()
        self.load_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.details = CanDetails(self, self._history)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        # Fixed widths: nothing beside them moves when a value changes.
        bold = QFont(self.font())
        bold.setBold(True)
        texts = [f"{symbol} {state.value}" for state, (symbol, _) in _STATE_LOOK.items()]
        widest = max(QFontMetrics(bold).horizontalAdvance(text) for text in texts)
        self.state_label.setFixedWidth(widest + 4)
        self.load_label.setFixedWidth(self.fontMetrics().horizontalAdvance("100%") + 4)
        self.counters = Counters(short_count, "99999")
        for widget in (self.state_label, self.load_label, self.counters):
            layout.addWidget(widget)
        self.details.reset_button.clicked.connect(self._reset)
        self.details.counters_button.clicked.connect(channel.reset_counters)
        channel.opened.connect(self._on_opened)
        channel.closed.connect(self._show_disconnected)
        channel.stats.connect(self._on_stats)
        channel.was_reset.connect(self._history.clear)
        self._show_disconnected()

    def set_config(self, config: CanConfig) -> None:
        """The connection whose identifiers are shown."""
        self._config = config

    def _reset(self) -> None:
        self.details.reset_button.setEnabled(False)  # until the next status
        self._channel.reset()

    def _on_opened(self) -> None:
        self._connected = True
        self._state = BusState.OK
        self._overruns = 0
        self._history.clear()
        self._on_stats(BusStats())

    def _show_disconnected(self) -> None:
        self._connected = False
        self.details.hide_now()
        self.state_label.clear()  # the field of the connection says it
        self.load_label.clear()
        self._history.clear()

    def _on_stats(self, stats: BusStats) -> None:
        if not self._connected:
            return  # a late update after closing
        symbol, color = _STATE_LOOK[stats.state]
        self.state_label.setText(f'<span style="color:{color}">{symbol}</span> <b>{stats.state.value}</b>')
        if stats.state is BusState.OFF and self._state is not BusState.OFF:
            self.problem.emit(_BUS_OFF_HELP)
        self._state = stats.state
        if stats.overruns and not self._overruns:  # once, until the counters are reset
            self.problem.emit(_LOST)
        self._overruns = stats.overruns
        self._history.append(stats.load)
        self.details.meter.update()
        self.load_label.setText(f"{stats.load:.0%}")
        self.counters.show_counts(stats.tx_frames, stats.rx_own)
        self.details.show_stats(stats, self._config)

    # ------------------------------------------------------------------ popup

    def enterEvent(self, event: QEnterEvent) -> None:
        if self._connected:
            self.details.show_soon()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self.details.hide_soon()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._connected:
            self.details.show_now()

    def hideEvent(self, event: QHideEvent) -> None:
        self.details.hide_now()
        super().hideEvent(event)


def _id(identifier: int) -> str:
    return f"0x{identifier:X}"
