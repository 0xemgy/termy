"""Connection in the status bar: CAN or TCP/IP, connected or not. The rest is in the tooltip (ADR-037)."""

from __future__ import annotations

import time
from html import escape

from PySide6.QtCore import QEvent, QPoint, QTimer
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QLabel, QToolTip, QWidget

from termy.transport.base import State
from termy.ui.connection_dialog import CAN, TCP
from termy.ui.controller import Controller
from termy.ui.counters import Counters, size_text

_TEXTS = {
    State.DISCONNECTED: "○ {}: Not connected",
    State.CONNECTING: "◌ {}: Connecting",
    State.CONNECTED: "● {}: Connected",
}
_NAMES = {TCP: "TCP/IP", CAN: "CAN"}
_UPDATE_MS = 1000


class ConnectionStatus(QLabel):
    """For TCP, the tooltip also has the traffic; the bus of CAN has a popup of its own.

    There is no load for TCP: without a fixed bitrate, there is nothing it could be a part of (D40).
    """

    def __init__(self, controller: Controller, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._state, self._kind, self._target = State.DISCONNECTED, TCP, ""
        self._rate = 0.0  # received bytes per second
        self._sampled = (0.0, 0)  # when, and how many bytes had been received
        self._mouse = QPoint()
        self.counters = Counters(size_text, "888.8 MB")  # beside it, for TCP only
        self._timer = QTimer(self, interval=_UPDATE_MS)
        self._timer.timeout.connect(self.sample)

    def _fix_width(self) -> None:
        """Wide enough for every state, so that what is right of it never moves."""
        margins, name = self.contentsMargins(), _NAMES[self._kind]
        widest = max(self.fontMetrics().horizontalAdvance(text.format(name)) for text in _TEXTS.values())
        self.setFixedWidth(widest + margins.left() + margins.right() + 2)

    def show_state(self, state: State, kind: str, target: str) -> None:
        started = state is State.CONNECTED and self._state is not State.CONNECTED
        self._state, self._kind, self._target = state, kind, target
        self.setText(_TEXTS[state].format(_NAMES[kind]))
        self._fix_width()
        self.counters.setVisible(kind == TCP)
        if started:
            self._rate = 0.0
            self._sampled = (time.monotonic(), self._controller.traffic.received)
            self.counters.show_counts(0, 0)
        if state is State.CONNECTED and kind == TCP:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def sample(self) -> None:
        now, received = time.monotonic(), self._controller.traffic.received
        then, before = self._sampled
        self._rate = (received - before) / (now - then) if now > then else 0.0
        self._sampled = (now, received)
        self.counters.show_counts(self._controller.traffic.sent, received)
        if self.underMouse() and QToolTip.isVisible():
            QToolTip.showText(self._mouse, self.details(), self)

    def details(self) -> str:
        """The tooltip, as HTML."""
        words = {
            State.DISCONNECTED: "Connects to",
            State.CONNECTING: "Connecting to",
            State.CONNECTED: "Connected to",
        }
        rows = [(words[self._state], self._target)]
        if self._state is State.CONNECTED and self._kind == TCP:
            traffic = self._controller.traffic
            rows += [
                ("Connected for", _duration(time.monotonic() - traffic.since)),
                ("Sent", size_text(traffic.sent)),
                ("Received", size_text(traffic.received)),
                ("Receive rate", f"{size_text(self._rate)}/s"),
            ]
        cells = "".join(f"<tr><td>{k}&nbsp;&nbsp;</td><td>{escape(v)}</td></tr>" for k, v in rows)
        return f"<table style='white-space:nowrap'>{cells}</table>"

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            self._mouse = event.globalPos()
            QToolTip.showText(self._mouse, self.details(), self)
            return True
        return super().event(event)


def _duration(seconds: float) -> str:
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{rest:02}"
