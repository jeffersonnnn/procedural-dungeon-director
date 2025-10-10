"""Behavioral telemetry collection for the AI director.

The tracker keeps a sliding window of player events and derives the stress
signals the director uses to modulate pacing: health delta rate, retreat
frequency and resource hoarding.

The window is inclusive and spans exactly ``window_ticks`` ticks ending at
the current tick. Rates are normalized by the number of ticks actually
observed, not by the nominal window size. Otherwise early-game signals are
underestimated and the director overspawns in the first rooms.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Deque, Dict, Optional, Union

TICKS_PER_SECOND = 20


class EventKind(str, Enum):
    DAMAGE_TAKEN = "damage_taken"
    HEALED = "healed"
    RETREAT = "retreat"
    ADVANCE = "advance"
    ITEM_PICKED = "item_picked"
    ITEM_USED = "item_used"
    ROOM_ENTERED = "room_entered"


@dataclass(frozen=True)
class TelemetryEvent:
    tick: int
    kind: EventKind
    value: float = 0.0


@dataclass(frozen=True)
class StressSignals:
    """Snapshot of derived stress signals.

    ``health_delta_rate`` is the net fraction of max health lost per second.
    It is negative when the player is recovering.
    ``retreat_frequency`` is the share of movement events that were retreats.
    ``hoarding_ratio`` is the share of picked-up items that were not used.
    """

    health_delta_rate: float = 0.0
    retreat_frequency: float = 0.0
    hoarding_ratio: float = 0.0
    sample_ticks: int = 0

    def as_dict(self) -> Dict[str, float]:
        return asdict(self)


class TelemetryTracker:
    """Sliding-window aggregator of player behavior events."""

    def __init__(self, window_ticks: int = 600, max_health: float = 100.0) -> None:
        if window_ticks <= 0:
            raise ValueError("window_ticks must be positive")
        if max_health <= 0:
            raise ValueError("max_health must be positive")
        self.window_ticks = window_ticks
        self.max_health = float(max_health)
        self._events: Deque[TelemetryEvent] = deque()
        self._current_tick = 0
        self._first_tick: Optional[int] = None

    @property
    def current_tick(self) -> int:
        return self._current_tick

    def __len__(self) -> int:
        return len(self._events)

    def reset(self) -> None:
        self._events.clear()
        self._current_tick = 0
        self._first_tick = None

    def record(
        self, kind: Union[EventKind, str], tick: int, value: float = 0.0
    ) -> TelemetryEvent:
        self._check_tick(tick)
        event = TelemetryEvent(tick=tick, kind=EventKind(kind), value=float(value))
        self._events.append(event)
        self._move_to(tick)
        return event

    def advance(self, tick: int) -> None:
        """Move the clock forward without an event so idle time evicts old data."""
        self._check_tick(tick)
        self._move_to(tick)

    def _check_tick(self, tick: int) -> None:
        if tick < self._current_tick:
            raise ValueError(
                "telemetry ticks must be non-decreasing "
                f"(got {tick}, current {self._current_tick})"
            )

    def _move_to(self, tick: int) -> None:
        self._current_tick = tick
        if self._first_tick is None:
            self._first_tick = tick
        self._evict()

    def _window_start(self) -> int:
        # Inclusive start: the window covers exactly ``window_ticks`` ticks.
        return self._current_tick - self.window_ticks + 1

    def _evict(self) -> None:
        start = self._window_start()
        while self._events and self._events[0].tick < start:
            self._events.popleft()

    def _elapsed_ticks(self) -> int:
        if self._first_tick is None:
            return 0
        start = max(self._first_tick, self._window_start())
        return self._current_tick - start + 1

    def signals(self) -> StressSignals:
        elapsed = self._elapsed_ticks()
        if elapsed <= 0 or not self._events:
            return StressSignals(sample_ticks=max(elapsed, 0))

        damage = healed = 0.0
        retreats = advances = 0
        picked = used = 0
        for event in self._events:
            if event.kind is EventKind.DAMAGE_TAKEN:
                damage += event.value
            elif event.kind is EventKind.HEALED:
                healed += event.value
            elif event.kind is EventKind.RETREAT:
                retreats += 1
            elif event.kind is EventKind.ADVANCE:
                advances += 1
            elif event.kind is EventKind.ITEM_PICKED:
                picked += 1
            elif event.kind is EventKind.ITEM_USED:
                used += 1

        seconds = elapsed / TICKS_PER_SECOND
        health_delta_rate = ((damage - healed) / self.max_health) / seconds

        movement = retreats + advances
        retreat_frequency = retreats / movement if movement else 0.0

        if picked:
            hoarding_ratio = min(1.0, max(0.0, (picked - used) / picked))
        else:
            hoarding_ratio = 0.0

        return StressSignals(
            health_delta_rate=health_delta_rate,
            retreat_frequency=retreat_frequency,
            hoarding_ratio=hoarding_ratio,
            sample_ticks=elapsed,
        )
