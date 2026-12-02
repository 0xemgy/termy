"""CAN bus panel: connection, bus status, bus load and bus-off reset."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QHelpEvent, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from termy.transport.pcan import BITRATES, TICK, BusState, BusStats, PcanChannel, list_channels

_BLUE, _GOOD, _WARNING, _SERIOUS, _CRITICAL = "#257de0", "#0aac23", "#fbb315", "#f18a59", "#dc3c3d"
_LOAD_WARNING, _LOAD_CRITICAL = 0.7, 0.9
_HISTORY_SECONDS = 60

# Symbol and text carry the state as well, not only the colour.
_STATE_LOOK = {
    BusState.OK: ("●", _GOOD),
    BusState.LIGHT: ("▲", _WARNING),
    BusState.HEAVY: ("▲", _WARNING),
    BusState.PASSIVE: ("◆", _SERIOUS),
    BusState.OFF: ("■", _CRITICAL),
}


class LoadMeter(QWidget):
    """Bus load: value, bar and the course of the last minute."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.history: deque[float] = deque(maxlen=int(_HISTORY_SECONDS / TICK))
        self._peak = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(220, self.fontMetrics().height() + 84)

    def add(self, load: float, peak: float) -> None:
        self.history.append(load)
        self._peak = peak
        self.update()

    def clear(self) -> None:
        self.history.clear()
        self._peak = 0.0
        self.update()

    def _plot_rect(self) -> QRectF:
        top = self.fontMetrics().height() + 26
        return QRectF(0.5, top, self.width() - 1, self.height() - top - 1)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text_height = self.fontMetrics().height()
        load = self.history[-1] if self.history else 0.0
        ink = self.palette().windowText().color()
        muted = QColor(ink)
        muted.setAlpha(150)

        row = QRectF(0, 0, self.width(), text_height)
        painter.setPen(ink)
        value = f"Bus load {load:.0%}" if self.history else "Bus load –"
        painter.drawText(row, Qt.AlignmentFlag.AlignLeft, value)
        painter.setPen(muted)
        if self.history:
            painter.drawText(row, Qt.AlignmentFlag.AlignRight, f"peak {self._peak:.0%}")

        fill = QColor(_CRITICAL if load >= _LOAD_CRITICAL else _WARNING if load >= _LOAD_WARNING else _BLUE)
        track = QColor(fill)
        track.setAlpha(60)
        bar = QRectF(0, text_height + 6, self.width(), 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(bar, 4, 4)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * load, bar.height()), 4, 4)

        plot = self._plot_rect()
        grid = QColor(ink)
        grid.setAlpha(40)
        painter.setPen(QPen(grid, 1))
        for y in (plot.top(), plot.center().y(), plot.bottom()):  # 100, 50 and 0 %
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        if len(self.history) > 1:
            step = plot.width() / ((self.history.maxlen or 2) - 1)
            x0 = plot.right() - step * (len(self.history) - 1)
            points = [
                QPointF(x0 + i * step, plot.bottom() - v * plot.height()) for i, v in enumerate(self.history)
            ]
            painter.setPen(QPen(QColor(_BLUE), 2))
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
        text = "From received and sent frames of the last second, without error frames and repetitions."
        if 0 <= back < len(self.history):
            text = f"{self.history[-1 - back]:.0%}, {back * TICK:.0f} s ago\n{text}"
        return text


class CanPanel(QWidget):
    summary_changed = Signal(str)  # short text for the status bar

    def __init__(self, channel: PcanChannel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._channel = channel

        self.channels = QComboBox()
        self.refresh_button = QToolButton()
        self.refresh_button.setText("⟳")
        self.refresh_button.setToolTip("Search for adapters again")
        self.bitrates = QComboBox()
        for bitrate in BITRATES:
            self.bitrates.addItem(f"{bitrate / 1000:g} kbit/s", bitrate)
        self.bitrates.setCurrentIndex(self.bitrates.findData(500_000))
        self.connect_button = QPushButton("Connect")

        self.state_label = QLabel()
        self.reset_button = QPushButton("Reset bus")
        self.reset_button.setToolTip(
            "Reopen the channel to leave bus-off.\nFrames that were not sent yet are discarded."
        )
        self.banner = QLabel(
            "Too many errors: the adapter refuses to send.\n"
            "Check wiring, termination and bitrate, then reset. "
            "If that does not help, unplug the adapter and plug it in again."
        )
        self.banner.setWordWrap(True)
        self.banner.setFrameShape(QFrame.Shape.StyledPanel)
        self.banner.setStyleSheet(f"border: 2px solid {_CRITICAL}; border-radius: 4px; padding: 6px;")
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.load = LoadMeter()
        self.values = {
            name: QLabel("–") for name in ("TX errors", "RX errors", "Received", "Queued", "Overruns")
        }

        self._build_layout()
        self.refresh_button.clicked.connect(self.refresh)
        self.connect_button.clicked.connect(self._toggle)
        self.reset_button.clicked.connect(self._reset)
        channel.opened.connect(self._on_opened)
        channel.closed.connect(self._on_closed)
        channel.stats.connect(self._on_stats)
        channel.was_reset.connect(self.load.clear)
        self.refresh()
        self._show_disconnected()

    def _build_layout(self) -> None:
        channel_row = QHBoxLayout()
        channel_row.addWidget(self.channels, 1)
        channel_row.addWidget(self.refresh_button)
        form = QFormLayout()
        form.addRow("Channel", channel_row)
        form.addRow("Bitrate", self.bitrates)
        state_row = QHBoxLayout()
        state_row.addWidget(self.state_label, 1)
        state_row.addWidget(self.reset_button)
        numbers = QFormLayout()
        for name, label in self.values.items():
            label.setAlignment(Qt.AlignmentFlag.AlignRight)
            numbers.addRow(name, label)
        for name in ("TX errors", "RX errors"):
            self.values[name].setToolTip("Error counter of the controller; – without recent errors")
        self.values["Queued"].setToolTip("Frames handed to the adapter; whether they arrived is unknown")
        self.values["Overruns"].setToolTip("Received frames were lost")

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.connect_button)
        layout.addWidget(self.error_label)
        layout.addLayout(state_row)
        layout.addWidget(self.banner)
        layout.addWidget(self.load)
        layout.addLayout(numbers)
        layout.addStretch(1)

    def refresh(self) -> None:
        selected = self.channels.currentData()
        self.channels.clear()
        for c in list_channels():
            text = f"{c.channel} – {c.name}, ID {c.device_id}" + ("" if c.available else " (in use)")
            self.channels.addItem(text, c.channel)
        self.channels.setCurrentIndex(max(0, self.channels.findData(selected)))
        self.connect_button.setEnabled(self.channels.count() > 0)
        if not self.channels.count():
            self.channels.setPlaceholderText("No adapter found")

    def _toggle(self) -> None:
        if self._connected:
            self._channel.close()
        else:
            self.error_label.hide()
            self.connect_button.setEnabled(False)
            self._channel.open(self.channels.currentData(), self.bitrates.currentData())

    def _reset(self) -> None:
        self.reset_button.setEnabled(False)  # until the next status
        self._channel.reset()

    def _on_opened(self) -> None:
        self._set_connected(True)
        self.load.clear()
        self._on_stats(BusStats())

    def _on_closed(self, reason: str) -> None:
        # A thread that ended by itself still has to be joined.
        self._channel.close()
        self._show_disconnected()
        if reason:
            self.error_label.setText(f"⚠ {reason}")
            self.error_label.show()
            self.refresh()

    def _set_connected(self, connected: bool) -> None:
        self._connected = connected
        self.connect_button.setText("Disconnect" if connected else "Connect")
        self.connect_button.setEnabled(connected or self.channels.count() > 0)
        for widget in (self.channels, self.bitrates, self.refresh_button):
            widget.setEnabled(not connected)
        self.reset_button.setEnabled(connected)

    def _show_disconnected(self) -> None:
        self._set_connected(False)
        self.state_label.setText("○ Not connected")
        self.banner.hide()
        if not self.error_label.text():
            self.error_label.hide()
        for label in self.values.values():
            label.setText("–")
        self.load.clear()
        self.summary_changed.emit("○ PCAN: not connected")

    def _on_stats(self, stats: BusStats) -> None:
        if not self._connected:
            return  # a late update after closing
        symbol, color = _STATE_LOOK[stats.state]
        self.state_label.setText(f'<span style="color:{color}">{symbol}</span> <b>{stats.state.value}</b>')
        self.banner.setVisible(stats.state is BusState.OFF)
        self.reset_button.setEnabled(True)
        self.load.add(stats.load, stats.peak)
        shown = (stats.tx_errors, stats.rx_errors, stats.rx_frames, stats.tx_frames, stats.overruns)
        for label, value in zip(self.values.values(), shown, strict=True):
            label.setText("–" if value is None else str(value))
        self.summary_changed.emit(f"{symbol} PCAN: {stats.state.value}, load {stats.load:.0%}")
