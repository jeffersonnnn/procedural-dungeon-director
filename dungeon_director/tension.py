"""Tension modelling for the AI director.

This module turns raw player stress signals (health deltas, retreat
frequency, resource hoarding) into a smoothed tension value and drives a
simple pacing state machine (build-up -> peak -> relax).  It was split out
of :mod:`dungeon_director.director` so the stress model can be tested and
tuned independently of how the director maps tension onto spawns and loot.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

__all__ = [
    "PacingPhase",
    "StressSignals",
    "StressWeights",
    "TensionCurve",
]


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


class PacingPhase(str, Enum):
    """Coarse pacing state the director cycles through."""

    BUILD_UP = "build_up"
    PEAK = "peak"
    RELAX = "relax"


@dataclass(frozen=True)
class StressSignals:
    """Per-tick snapshot of player stress indicators.

    Attributes:
        health_delta: Change in health as a fraction of max health this
            tick. Negative values mean the player took damage.
        retreats: Number of retreat events (moving away from threats)
            observed this tick.
        hoard_ratio: Fraction (0..1) of consumables the player is holding
            without using; high values indicate anxious hoarding.
    """

    health_delta: float = 0.0
    retreats: int = 0
    hoard_ratio: float = 0.0

    def __post_init__(self) -> None:
        if self.retreats < 0:
            raise ValueError("retreats must be non-negative")
        if not 0.0 <= self.hoard_ratio <= 1.0:
            raise ValueError("hoard_ratio must be within [0, 1]")


@dataclass(frozen=True)
class StressWeights:
    """Relative contribution of each signal to the instantaneous stress."""

    damage: float = 2.0
    retreat: float = 0.15
    hoarding: float = 0.3

    def score(self, signals: StressSignals) -> float:
        """Return instantaneous stress in ``[0, 1]`` for ``signals``."""
        damage = max(0.0, -signals.health_delta) * self.damage
        retreat = signals.retreats * self.retreat
        hoard = signals.hoard_ratio * self.hoarding
        return _clamp(damage + retreat + hoard)


@dataclass
class TensionCurve:
    """Smoothed tension value with an attached pacing state machine.

    Tension rises quickly (``attack``) when stress exceeds the current value
    and falls slowly (``decay``) otherwise, mimicking how players stay keyed
    up for a while after a fight.
    """

    attack: float = 0.5
    decay: float = 0.1
    peak_threshold: float = 0.75
    peak_duration: int = 3
    relax_duration: int = 5
    relax_floor: float = 0.25
    weights: StressWeights = field(default_factory=StressWeights)

    def __post_init__(self) -> None:
        for name in ("attack", "decay"):
            rate = getattr(self, name)
            if not 0.0 < rate <= 1.0:
                raise ValueError(f"{name} must be within (0, 1]")
        if not 0.0 < self.peak_threshold <= 1.0:
            raise ValueError("peak_threshold must be within (0, 1]")
        if not 0.0 <= self.relax_floor < self.peak_threshold:
            raise ValueError("relax_floor must be within [0, peak_threshold)")
        if self.peak_duration < 1 or self.relax_duration < 1:
            raise ValueError("phase durations must be at least one tick")
        self._value = 0.0
        self._phase = PacingPhase.BUILD_UP
        self._phase_ticks = 0

    @property
    def value(self) -> float:
        return self._value

    @property
    def phase(self) -> PacingPhase:
        return self._phase

    @property
    def phase_ticks(self) -> int:
        return self._phase_ticks

    def reset(self) -> None:
        self._value = 0.0
        self._phase = PacingPhase.BUILD_UP
        self._phase_ticks = 0

    def update(self, signals: StressSignals) -> float:
        """Feed one tick of signals and return the new tension value."""
        stress = self.weights.score(signals)
        rate = self.attack if stress > self._value else self.decay
        self._value = _clamp(self._value + (stress - self._value) * rate)
        self._advance_phase()
        return self._value

    def _transition(self, phase: PacingPhase) -> None:
        self._phase = phase
        self._phase_ticks = 0

    def _advance_phase(self) -> None:
        self._phase_ticks += 1
        if self._phase is PacingPhase.BUILD_UP:
            if self._value >= self.peak_threshold:
                self._transition(PacingPhase.PEAK)
        elif self._phase is PacingPhase.PEAK:
            if self._phase_ticks >= self.peak_duration:
                self._transition(PacingPhase.RELAX)
        elif self._phase is PacingPhase.RELAX:
            if (
                self._phase_ticks >= self.relax_duration
                and self._value <= self.relax_floor
            ):
                self._transition(PacingPhase.BUILD_UP)
