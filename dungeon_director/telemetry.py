"""Behavioral telemetry and stress-signal estimation.

The AI director needs a compact, continuously updated picture of how
stressed the player is. This module records low-level gameplay events
(damage, healing, movement relative to threats, item pickups/uses) in a
rolling tick window and condenses them into normalized stress signals:

* ``health_pressure``  - net damage over the window plus low-health bias
* ``retreat_rate``     - fraction of engaged moves that move away from threats
* ``hoarding``         - tendency to pick up consumables without using them
* ``combat_intensity`` - density of combat events in the window

All values are clamped to ``[0, 1]``. A weighted composite is smoothed with
an exponential moving average so the director reacts to trends rather than
single spikes. Everything here is driven by simulation ticks, never wall
clock time, so results stay deterministic under replay.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Deque, Dict, Iterable, Optional


def _clamp01(value: float) -> float:
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


class EventKind(str, Enum):
    DAMAGE_TAKEN = "damage_taken"
    HEALED = "healed"
    MOVED = "moved"
    ENEMY_SIGHTED = "enemy_sighted"
    ITEM_PICKED = "item_picked"
    ITEM_USED = "item_used"
    KILL = "kill"


_COMBAT_KINDS = frozenset({EventKind.DAMAGE_TAKEN, EventKind.KILL})
_THREAT_KINDS = frozenset({EventKind.DAMAGE_TAKEN, EventKind.ENEMY_SIGHTED})


@dataclass(frozen=True)
class TelemetryEvent:
    """A single observed player event.

    ``value`` is interpreted per kind:

    * DAMAGE_TAKEN / HEALED: amount of health lost/gained (>= 0)
    * MOVED: change in distance to the nearest known threat
      (positive means moving away)
    * ITEM_PICKED / ITEM_USED: number of items (usually 1)
    * ENEMY_SIGHTED / KILL: count (usually 1)
    """

    tick: int
    kind: EventKind
    value: float = 1.0


@dataclass(frozen=True)
class StressWeights:
    health_pressure: float = 0.4
    retreat_rate: float = 0.25
    hoarding: float = 0.1
    combat_intensity: float = 0.25

    def total(self) -> float:
        return (
            self.health_pressure
            + self.retreat_rate
            + self.hoarding
            + self.combat_intensity
        )


@dataclass(frozen=True)
class StressSnapshot:
    tick: int
    health_pressure: float
    retreat_rate: float
    hoarding: float
    combat_intensity: float
    composite: float
    smoothed: float

    def as_dict(self) -> Dict[str, float]:
        return {
            "tick": float(self.tick),
            "health_pressure": self.health_pressure,
            "retreat_rate": self.retreat_rate,
            "hoarding": self.hoarding,
            "combat_intensity": self.combat_intensity,
            "composite": self.composite,
            "smoothed": self.smoothed,
        }


@dataclass
class TelemetryRecorder:
    """Rolling-window recorder that turns raw events into stress signals."""

    max_health: float = 100.0
    window_ticks: int = 300
    engagement_ticks: int = 40
    combat_saturation: float = 0.15
    smoothing: float = 0.2
    weights: StressWeights = field(default_factory=StressWeights)

    current_health: float = field(init=False)
    smoothed_stress: float = field(init=False, default=0.0)
    _events: Deque[TelemetryEvent] = field(init=False, repr=False)
    _engaged_moves: Deque[tuple] = field(init=False, repr=False)
    _last_threat_tick: Optional[int] = field(init=False, default=None, repr=False)
    _last_tick: int = field(init=False, default=0, repr=False)

    def __post_init__(self) -> None:
        if self.max_health <= 0:
            raise ValueError("max_health must be positive")
        if self.window_ticks <= 0:
            raise ValueError("window_ticks must be positive")
        if not 0.0 < self.smoothing <= 1.0:
            raise ValueError("smoothing must be in (0, 1]")
        if self.weights.total() <= 0:
            raise ValueError("stress weights must sum to a positive value")
        self.current_health = self.max_health
        self._events = deque()
        self._engaged_moves = deque()

    # ------------------------------------------------------------------ input
    def record(self, event: TelemetryEvent) -> None:
        if event.tick < self._last_tick:
            raise ValueError(
                f"telemetry events must be non-decreasing in tick "
                f"(got {event.tick} after {self._last_tick})"
            )
        self._last_tick = event.tick

        if event.kind is EventKind.DAMAGE_TAKEN:
            self.current_health = max(0.0, self.current_health - event.value)
        elif event.kind is EventKind.HEALED:
            self.current_health = min(self.max_health, self.current_health + event.value)

        if event.kind in _THREAT_KINDS:
            self._last_threat_tick = event.tick

        if event.kind is EventKind.MOVED and self._is_engaged(event.tick):
            self._engaged_moves.append((event.tick, event.value > 0.0))

        self._events.append(event)
        self._prune(event.tick)

    def record_many(self, events: Iterable[TelemetryEvent]) -> None:
        for event in events:
            self.record(event)

    def set_health(self, health: float) -> None:
        """Synchronize with authoritative health from the simulation."""
        self.current_health = max(0.0, min(self.max_health, health))

    # ----------------------------------------------------------------- output
    def snapshot(self, tick: Optional[int] = None) -> StressSnapshot:
        """Compute signals at ``tick`` and advance the smoothed stress value."""
        now = self._last_tick if tick is None else tick
        if now < self._last_tick:
            raise ValueError("cannot snapshot before the last recorded event")
        self._last_tick = now
        self._prune(now)

        health = self._health_pressure()
        retreat = self._retreat_rate()
        hoard = self._hoarding()
        combat = self._combat_intensity()

        w = self.weights
        composite = _clamp01(
            (
                w.health_pressure * health
                + w.retreat_rate * retreat
                + w.hoarding * hoard
                + w.combat_intensity * combat
            )
            / w.total()
        )
        self.smoothed_stress += self.smoothing * (composite - self.smoothed_stress)

        return StressSnapshot(
            tick=now,
            health_pressure=health,
            retreat_rate=retreat,
            hoarding=hoard,
            combat_intensity=combat,
            composite=composite,
            smoothed=self.smoothed_stress,
        )

    def reset(self) -> None:
        self._events.clear()
        self._engaged_moves.clear()
        self._last_threat_tick = None
        self._last_tick = 0
        self.current_health = self.max_health
        self.smoothed_stress = 0.0

    # -------------------------------------------------------------- internals
    def _is_engaged(self, tick: int) -> bool:
        return (
            self._last_threat_tick is not None
            and tick - self._last_threat_tick <= self.engagement_ticks
        )

    def _prune(self, now: int) -> None:
        cutoff = now - self.window_ticks
        while self._events and self._events[0].tick <= cutoff:
            self._events.popleft()
        while self._engaged_moves and self._engaged_moves[0][0] <= cutoff:
            self._engaged_moves.popleft()

    def _sum(self, kind: EventKind) -> float:
        return sum(e.value for e in self._events if e.kind is kind)

    def _health_pressure(self) -> float:
        net_loss = self._sum(EventKind.DAMAGE_TAKEN) - self._sum(EventKind.HEALED)
        trend = _clamp01(net_loss / self.max_health)
        low_health = 1.0 - self.current_health / self.max_health
        # Low health matters even when the player is not currently bleeding.
        return _clamp01(max(trend, low_health * low_health))

    def _retreat_rate(self) -> float:
        if not self._engaged_moves:
            return 0.0
        retreats = sum(1 for _, away in self._engaged_moves if away)
        return retreats / len(self._engaged_moves)

    def _hoarding(self) -> float:
        picked = self._sum(EventKind.ITEM_PICKED)
        used = self._sum(EventKind.ITEM_USED)
        if picked + used <= 0:
            return 0.0
        ratio = picked / (picked + used)
        # Hoarding under pressure is a stronger stress signal than hoarding
        # while healthy, so scale by how hurt the player currently is.
        hurt = 1.0 - self.current_health / self.max_health
        return _clamp01(ratio * (0.5 + 0.5 * hurt))

    def _combat_intensity(self) -> float:
        count = sum(1 for e in self._events if e.kind in _COMBAT_KINDS)
        per_tick = count / self.window_ticks
        return _clamp01(per_tick / self.combat_saturation)
