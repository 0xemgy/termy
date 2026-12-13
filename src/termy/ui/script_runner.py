"""Runs a script: sends its lines one after the other, without blocking the window (ADR-028)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from termy.core.scripts import Script


class ScriptRunner(QObject):
    """One script at a time. The wait of a step counts from the moment it was sent."""

    changed = Signal()  # started, next step, ended
    finished = Signal(str)  # the name; only if the script was not stopped

    def __init__(self, send: Callable[[str], bool], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._send = send
        self.script: Script | None = None  # the one that runs
        self._lines: list[str] = []
        self.step = 0  # the last one sent, from 1
        self.run = 0  # from 1
        self._timer = QTimer(self, singleShot=True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._next)

    def start(self, script: Script, lines: list[str]) -> None:
        """`lines` is what `Script.lines` gave. They stay as they are, also if the catalog changes."""
        self.stop()
        self.script, self._lines = script, lines
        self.step, self.run = 0, 1
        self._next()

    def stop(self) -> None:
        self._timer.stop()
        if self.script is not None:
            self.script = None
            self.changed.emit()

    @property
    def progress(self) -> str:
        if self.script is None:
            return ""
        text = f"{self.script.name}: step {self.step}/{len(self._lines)}"
        if self.script.repeat != 1:
            text += f", run {self.run}" + (f"/{self.script.repeat}" if self.script.repeat else "")
        return text

    @property
    def short_progress(self) -> str:
        return f"{self.step}/{len(self._lines)}" if self.script else ""

    def _next(self) -> None:
        script = self.script
        if script is None:
            return
        if self.step == len(self._lines):
            self.step = 0
            self.run += 1
        self.step += 1
        sent = self._send(self._lines[self.step - 1])
        if self.script is not script:  # stopped meanwhile, e.g. by an error
            return
        if not sent:
            self.stop()
            return
        self.changed.emit()
        if self.step == len(self._lines) and self.run == script.repeat:
            self.stop()  # the last wait has nothing to wait for
            self.finished.emit(script.name)
            return
        self._timer.start(script.steps[self.step - 1].wait_ms)
