"""Playback of a recording."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QLabel, QSlider, QToolBar, QToolButton, QWidget

from termy.core.recording import Recording
from termy.term.replay import Replayer
from termy.term.screen import Screen
from termy.term.snapshot import load_snapshot, snapshot_text
from termy.ui.fonts import with_symbols

TICK_MS = 16
BUDGET = 0.01  # s of work per tick, so that the window stays responsive
SPEEDS = (0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, float("inf"))


class Player(QObject):
    """Replays the events on a screen of its own. `position` is the next event."""

    changed = Signal()  # position, time or playing
    screen_changed = Signal()
    failed = Signal(str)

    def __init__(self, recording: Recording, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.recording = recording
        self.screen = Screen()
        self.speed = 1.0
        self.position = 0
        self._time = 0.0  # s in the recording
        self._shows_snapshot = False  # the screen does not belong to `position`
        self._wall = 0.0
        self._timer = QTimer(self, interval=TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._restart()

    # ------------------------------------------------------------------ queries

    @property
    def playing(self) -> bool:
        return self._timer.isActive()

    @property
    def time(self) -> float:
        return self._time

    @property
    def at_end(self) -> bool:
        return self.position >= len(self.recording.events)

    @property
    def snapshot_number(self) -> int:
        """1-based number of the last snapshot before the position; 0: none yet."""
        return sum(1 for i in self.recording.snapshots if i < self.position)

    # ------------------------------------------------------------------ control

    def play(self) -> None:
        if self.at_end:
            self.seek(0)
        self._leave_snapshot()
        self._wall = time.monotonic()
        self._timer.start()
        self.changed.emit()

    def pause(self) -> None:
        self._timer.stop()
        self.changed.emit()

    def set_speed(self, speed: float) -> None:
        self.speed = speed

    def step(self) -> None:
        """The next event that can change the screen, and everything before it."""
        self.pause()
        self._leave_snapshot()
        while not self.at_end:
            kind = self.recording.events[self.position]["e"]
            if not self._apply_next() or kind in ("state", "rx", "echo", "resize", "clear", "erase"):
                break
        self._show()

    def seek(self, position: int) -> None:
        """Replay without delays up to a position."""
        position = max(0, min(position, len(self.recording.events)))
        if position < self.position or self._shows_snapshot:
            self._restart()
        while self.position < position and self._apply_next():
            pass
        self._show()

    def seek_time(self, seconds: float) -> None:
        events = self.recording.events
        position = next((i for i, e in enumerate(events) if e["t"] > seconds * 1e9), len(events))
        self.seek(position)
        self._time = max(0.0, min(seconds, self.recording.duration))
        self._wall = time.monotonic()
        self.changed.emit()

    def next_snapshot(self) -> None:
        self._show_snapshot(next((i for i in self.recording.snapshots if i >= self.position), None))

    def previous_snapshot(self) -> None:
        # The one that is shown is right before the position.
        before = [i for i in self.recording.snapshots if i < self.position - 1]
        self._show_snapshot(before[-1] if before else None)

    def text(self) -> str:
        """All snapshots as plain text, with the project and when they were taken."""
        if not self.recording.snapshots:
            return ""
        parts = []
        if self.project:
            parts.append(f"Project: {self.project}")
        if self.started:
            parts.append(f"Recorded: {self.started:%Y-%m-%d %H:%M:%S}")
        for number, i in enumerate(self.recording.snapshots, start=1):
            event = self.recording.events[i]
            taken = self._taken(i)
            when = f"{taken:%Y-%m-%d %H:%M:%S}, " if taken else ""
            offset = format_time(event["t"] / 1e9, True)
            parts.append(f"--- snapshot {number}, {when}{offset}, {event.get('why', '?')} ---")
            parts += snapshot_text(event["screen"])
        return "\n".join(parts) + "\n"

    @property
    def project(self) -> str:
        project = self.recording.header.get("project")
        name = project.get("name") if isinstance(project, dict) else None
        return name if isinstance(name, str) else ""

    @property
    def started(self) -> datetime | None:
        """Local time."""
        return _local(self.recording.header.get("started"))

    def _taken(self, index: int) -> datetime | None:
        """When a snapshot was taken, in local time."""
        event = self.recording.events[index]
        if taken := _local(event.get("at")):
            return taken
        # Older recordings only have the time since the start, without pauses.
        paused = any(e.get("e") == "pause" for e in self.recording.events[:index])
        return self.started + timedelta(seconds=event["t"] / 1e9) if self.started and not paused else None

    # ------------------------------------------------------------------ work

    def _restart(self) -> None:
        header: Any = self.recording.header.get("terminal", {})
        cols, rows = header.get("cols", 80), header.get("rows", 23)
        if type(cols) is int and type(rows) is int and 1 <= cols <= 1000 and 1 <= rows <= 1000:
            self.screen.resize(cols, rows)
        self.screen.reset()
        self.screen.scrollback.clear()
        self._replayer = Replayer(self.screen)
        self.position = 0
        self._time = 0.0
        self._shows_snapshot = False

    def _leave_snapshot(self) -> None:
        if self._shows_snapshot:
            self.seek(self.position)

    def _show_snapshot(self, index: int | None) -> None:
        if index is None:
            return
        self.pause()
        event = self.recording.events[index]
        try:
            load_snapshot(self.screen, event["screen"])
        except (LookupError, TypeError, ValueError, AttributeError) as e:
            self.failed.emit(f"Snapshot {self.recording.snapshots.index(index) + 1} is damaged: {e}")
            return
        self.position, self._time, self._shows_snapshot = index + 1, event["t"] / 1e9, True
        self._show()

    def _apply_next(self) -> bool:
        """False: the event is damaged, and playing ends."""
        event = self.recording.events[self.position]
        try:
            self._replayer.apply(event)
        except (LookupError, TypeError, ValueError, AttributeError) as e:
            self._timer.stop()
            self.failed.emit(f"Event {self.position + 1} is damaged: {e}")
            return False
        self.position += 1
        self._time = event["t"] / 1e9
        return True

    def _tick(self) -> None:
        now = time.monotonic()
        target = self._time + (now - self._wall) * self.speed
        self._wall = now
        events = self.recording.events
        while not self.at_end and events[self.position]["t"] <= target * 1e9:
            if not self._apply_next():
                break
            if time.monotonic() - now > BUDGET:
                target = self._time  # too much at once: go on from here
                break
        if self.at_end:
            self._timer.stop()
        self._time = min(max(target, self._time), self.recording.duration)
        self._show()

    def _show(self) -> None:
        self.screen_changed.emit()
        self.changed.emit()


def _local(text: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(text).astimezone()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def format_time(seconds: float, milliseconds: bool = False) -> str:
    minutes, rest = divmod(seconds, 60)
    if milliseconds:
        return f"{int(minutes):02}:{int(rest):02}.{int(rest * 1000) % 1000:03}"
    return f"{int(minutes):02}:{int(rest):02}"


class PlaybackBar(QToolBar):
    closed = Signal()
    export_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Playback", parent)
        self.setObjectName("playback")
        self._player: Player | None = None
        self.play_button = self._button("▶", "Play or pause", self._toggle)
        self.step_button = self._button("▷|", "Next event", lambda: self._with(Player.step))
        self.previous_button = self._button(
            "|◁", "Previous snapshot", lambda: self._with(Player.previous_snapshot)
        )
        self.next_button = self._button("▷▷", "Next snapshot", lambda: self._with(Player.next_snapshot))
        self.speed = QComboBox()
        for speed in SPEEDS:
            self.speed.addItem("max" if speed == float("inf") else f"{speed:g}x", speed)
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.speed.currentIndexChanged.connect(self._on_speed)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMaximum(1000)
        self.slider.sliderReleased.connect(self._on_slider)
        self.label = QLabel()
        for widget in (self.speed, self.slider, self.label):
            self.addWidget(widget)
        self.export_button = self._button("Export…", "Save all snapshots as text", self.export_requested.emit)
        self.close_button = self._button("Close", "End the playback", self.closed.emit)

    def _button(self, text: str, tip: str, slot: Any) -> QToolButton:
        button = QToolButton()
        button.setFont(with_symbols(button.font()))
        button.setText(text)
        button.setToolTip(tip)
        button.clicked.connect(lambda: slot())
        self.addWidget(button)
        return button

    def set_player(self, player: Player | None) -> None:
        self._player = player
        if player:
            player.set_speed(self.speed.currentData())
            player.changed.connect(self.refresh)
            self.refresh()

    def _with(self, action: Any) -> None:
        if self._player:
            action(self._player)

    def _toggle(self) -> None:
        if self._player:
            self._player.pause() if self._player.playing else self._player.play()

    def _on_speed(self) -> None:
        self._with(lambda player: player.set_speed(self.speed.currentData()))

    def _on_slider(self) -> None:
        self._with(lambda player: player.seek_time(player.recording.duration * self.slider.value() / 1000))

    def refresh(self) -> None:
        player = self._player
        if player is None:
            return
        recording = player.recording
        self.play_button.setText("❚❚" if player.playing else "▶")
        self.step_button.setEnabled(not player.at_end)
        has_snapshots = bool(recording.snapshots)
        for button in (self.previous_button, self.next_button, self.export_button):
            button.setEnabled(has_snapshots)
        if not self.slider.isSliderDown():
            done = player.time / recording.duration if recording.duration else 0.0
            self.slider.setValue(round(1000 * done))
        self.label.setText(
            f" {format_time(player.time)} / {format_time(recording.duration)}"
            f"   snapshot {player.snapshot_number} / {len(recording.snapshots)} "
        )
