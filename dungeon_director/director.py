"""Tension-curve AI director.

The director turns per-tick player stress signals into a smoothed tension
estimate. The signals are health deltas, retreats, resource hoarding, and
combat load. The director compares that estimate against a target pacing curve:

    BUILD_UP -> PEAK -> RELAX -> BUILD_UP ...

A PI controller closes the gap between measured and target tension by adjusting
spawn density and loot generosity. Narrative beats are only allowed during
relief phases so that story moments never compete with combat peaks.
"""

from __future__ import annotations

import argparse
import random
from dataclasses import dataclass, field
from enum import Enum


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


class PacingPhase(Enum):
    BUILD_UP = "build_up"
    PEAK = "peak"
    RELAX = "relax"


@dataclass(frozen=True)
class StressSignals:
    """Raw telemetry for a single tick."""

    health_delta: float  # fraction of max HP lost this tick (negative = healed)
    retreated: bool  # player moved away from engaged enemies
    resources_held: int  # consumables currently in inventory
    resources_used: int  # consumables spent this tick
    enemies_engaged: int  # hostiles currently in combat with the player


@dataclass
class DirectorConfig:
    smoothing: float = 0.15  # EMA factor for stress signals
    peak_tension: float = 0.8
    relax_tension: float = 0.25
    build_duration: int = 60
    peak_duration: int = 20
    relax_duration: int = 40
    overload_ratio: float = 1.15  # leave PEAK early if tension exceeds peak * ratio
    gain_p: float = 1.2
    gain_i: float = 0.05
    integral_limit: float = 5.0
    weights: dict[str, float] = field(
        default_factory=lambda: {"damage": 0.45, "retreat": 0.2, "hoard": 0.15, "combat": 0.2}
    )


@dataclass(frozen=True)
class DirectorDecision:
    phase: PacingPhase
    target_tension: float
    measured_tension: float
    spawn_density: float  # multiplier applied to encounter spawn budgets
    loot_multiplier: float  # multiplier applied to loot drop tables
    allow_narrative_beat: bool


class TensionDirector:
    """Tracks player stress and modulates pacing toward a target engagement curve."""

    def __init__(self, config: DirectorConfig | None = None) -> None:
        self.config = config or DirectorConfig()
        self.phase = PacingPhase.BUILD_UP
        self.phase_ticks = 0
        self.tension = 0.0
        self._damage = 0.0
        self._retreat = 0.0
        self._hoard = 0.0
        self._combat = 0.0
        self._integral = 0.0

    # ----------------------------------------------------------------- sensing
    def _ema(self, current: float, sample: float) -> float:
        a = self.config.smoothing
        return (1.0 - a) * current + a * sample

    def _update_tension(self, s: StressSignals) -> float:
        # Losing 20% HP in one tick saturates the damage channel.
        self._damage = self._ema(self._damage, _clamp(s.health_delta * 5.0))
        self._retreat = self._ema(self._retreat, 1.0 if s.retreated else 0.0)
        # Holding resources without spending them is read as anxiety-driven hoarding.
        hoard = s.resources_held / (s.resources_held + 4.0 * s.resources_used + 1.0)
        self._hoard = self._ema(self._hoard, _clamp(hoard))
        self._combat = self._ema(self._combat, _clamp(s.enemies_engaged / 5.0))

        w = self.config.weights
        raw = (
            w["damage"] * self._damage
            + w["retreat"] * self._retreat
            + w["hoard"] * self._hoard
            + w["combat"] * self._combat
        )
        self.tension = self._ema(self.tension, _clamp(raw * 2.0))
        return self.tension

    # ------------------------------------------------------------------ pacing
    def target_tension(self) -> float:
        cfg = self.config
        if self.phase is PacingPhase.BUILD_UP:
            progress = _clamp(self.phase_ticks / max(cfg.build_duration, 1))
            return cfg.relax_tension + (cfg.peak_tension - cfg.relax_tension) * progress
        if self.phase is PacingPhase.PEAK:
            return cfg.peak_tension
        return cfg.relax_tension

    def _advance_phase(self) -> None:
        cfg = self.config
        self.phase_ticks += 1
        next_phase = self.phase
        if self.phase is PacingPhase.BUILD_UP and self.phase_ticks >= cfg.build_duration:
            next_phase = PacingPhase.PEAK
        elif self.phase is PacingPhase.PEAK and (
            self.phase_ticks >= cfg.peak_duration
            or self.tension > cfg.peak_tension * cfg.overload_ratio
        ):
            next_phase = PacingPhase.RELAX
        elif (
            self.phase is PacingPhase.RELAX
            and self.phase_ticks >= cfg.relax_duration
            and self.tension < cfg.relax_tension + 0.1
        ):
            next_phase = PacingPhase.BUILD_UP
        if next_phase is not self.phase:
            self.phase = next_phase
            self.phase_ticks = 0
            self._integral = 0.0  # avoid windup carrying across phases

    # ------------------------------------------------------------------ public
    def observe(self, signals: StressSignals) -> DirectorDecision:
        """Ingest one tick of telemetry and return the director's modulation decision."""
        cfg = self.config
        measured = self._update_tension(signals)
        self._advance_phase()
        target = self.target_tension()

        error = target - measured
        self._integral = _clamp(self._integral + error, -cfg.integral_limit, cfg.integral_limit)
        output = cfg.gain_p * error + cfg.gain_i * self._integral

        spawn = _clamp(1.0 + output, 0.2, 2.5)
        if self.phase is PacingPhase.RELAX:
            spawn = min(spawn, 0.5)  # guarantee breathing room
        # Loot works opposite to spawns: struggling players get more help.
        loot = _clamp(1.0 - 0.5 * output, 0.5, 2.0)

        return DirectorDecision(
            phase=self.phase,
            target_tension=round(target, 4),
            measured_tension=round(measured, 4),
            spawn_density=round(spawn, 4),
            loot_multiplier=round(loot, 4),
            allow_narrative_beat=self.phase is PacingPhase.RELAX,
        )


def _simulate(seed: int, ticks: int) -> None:
    """Headless demo: a scripted player whose stress responds to spawn density."""
    rng = random.Random(seed)
    director = TensionDirector()
    spawn_density = 1.0
    held = 3
    for tick in range(ticks):
        engaged = max(0, int(rng.gauss(2.0 * spawn_density, 1.0)))
        damage = max(0.0, rng.gauss(0.03 * engaged, 0.02))
        retreated = engaged >= 4 and rng.random() < 0.5
        used = 1 if damage > 0.08 and held > 0 else 0
        held = held - used + (1 if rng.random() < 0.1 else 0)
        decision = director.observe(
            StressSignals(damage, retreated, held, used, engaged)
        )
        spawn_density = decision.spawn_density
        if tick % 10 == 0:
            print(
                f"t={tick:4d} {decision.phase.value:9s} "
                f"target={decision.target_tension:.2f} measured={decision.measured_tension:.2f} "
                f"spawn={decision.spawn_density:.2f} loot={decision.loot_multiplier:.2f} "
                f"beat={'yes' if decision.allow_narrative_beat else 'no'}"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run a headless tension-director demo.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--ticks", type=int, default=300)
    args = parser.parse_args()
    _simulate(args.seed, args.ticks)
