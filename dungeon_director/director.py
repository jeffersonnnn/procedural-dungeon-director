"""AI director that modulates spawns, loot, and pacing from player tension.

The stress/tension model lives in :mod:`dungeon_director.tension`; this
module is only responsible for translating the current tension and pacing
phase into concrete content decisions.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, fields
from typing import Any, Deque, Mapping, Optional, Tuple

from dungeon_director.tension import (
    PacingPhase,
    StressSignals,
    StressWeights,
    TensionCurve,
)

__all__ = [
    "Director",
    "DirectorConfig",
    "DirectorDecision",
    "PacingPhase",
    "StressSignals",
]


@dataclass(frozen=True)
class DirectorConfig:
    """Tunable parameters for the director."""

    base_spawn_density: float = 1.0
    min_spawn_density: float = 0.2
    max_spawn_density: float = 2.0
    base_loot_multiplier: float = 1.0
    max_loot_multiplier: float = 2.0
    attack: float = 0.5
    decay: float = 0.1
    peak_threshold: float = 0.75
    peak_duration: int = 3
    relax_duration: int = 5
    relax_floor: float = 0.25
    history_size: int = 256

    def __post_init__(self) -> None:
        if not 0.0 <= self.min_spawn_density <= self.max_spawn_density:
            raise ValueError("spawn density bounds are inconsistent")
        if self.max_loot_multiplier < self.base_loot_multiplier:
            raise ValueError("max_loot_multiplier must be >= base_loot_multiplier")
        if self.history_size < 1:
            raise ValueError("history_size must be positive")

    @classmethod
    def from_mapping(cls, data: Optional[Mapping[str, Any]]) -> "DirectorConfig":
        """Build a config from a mapping, ignoring unknown keys."""
        if not data:
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def build_curve(self, weights: Optional[StressWeights] = None) -> TensionCurve:
        return TensionCurve(
            attack=self.attack,
            decay=self.decay,
            peak_threshold=self.peak_threshold,
            peak_duration=self.peak_duration,
            relax_duration=self.relax_duration,
            relax_floor=self.relax_floor,
            weights=weights or StressWeights(),
        )


@dataclass(frozen=True)
class DirectorDecision:
    """Content modulation produced by the director for a single tick."""

    tick: int
    tension: float
    phase: PacingPhase
    spawn_density: float
    loot_multiplier: float


class Director:
    """Maps tension and pacing phase onto spawn density and loot drops."""

    def __init__(
        self,
        config: Optional[DirectorConfig] = None,
        weights: Optional[StressWeights] = None,
    ) -> None:
        self.config = config or DirectorConfig()
        self.curve = self.config.build_curve(weights)
        self._tick = 0
        self._history: Deque[DirectorDecision] = deque(
            maxlen=self.config.history_size
        )

    @property
    def tension(self) -> float:
        return self.curve.value

    @property
    def phase(self) -> PacingPhase:
        return self.curve.phase

    @property
    def history(self) -> Tuple[DirectorDecision, ...]:
        return tuple(self._history)

    def reset(self) -> None:
        self.curve.reset()
        self._tick = 0
        self._history.clear()

    def observe(self, signals: StressSignals) -> DirectorDecision:
        """Ingest one tick of player signals and return a content decision."""
        tension = self.curve.update(signals)
        phase = self.curve.phase
        decision = DirectorDecision(
            tick=self._tick,
            tension=tension,
            phase=phase,
            spawn_density=self._spawn_density(tension, phase),
            loot_multiplier=self._loot_multiplier(tension, phase),
        )
        self._history.append(decision)
        self._tick += 1
        return decision

    def _spawn_density(self, tension: float, phase: PacingPhase) -> float:
        cfg = self.config
        if phase is PacingPhase.RELAX:
            density = cfg.min_spawn_density
        elif phase is PacingPhase.PEAK:
            density = cfg.base_spawn_density * (1.0 + tension)
        else:
            # Ramp pressure up while the player is comfortable.
            density = cfg.base_spawn_density * (1.0 + (1.0 - tension) * 0.5)
        return max(cfg.min_spawn_density, min(cfg.max_spawn_density, density))

    def _loot_multiplier(self, tension: float, phase: PacingPhase) -> float:
        cfg = self.config
        if phase is PacingPhase.RELAX:
            spread = cfg.max_loot_multiplier - cfg.base_loot_multiplier
            return cfg.base_loot_multiplier + spread * tension
        return cfg.base_loot_multiplier
