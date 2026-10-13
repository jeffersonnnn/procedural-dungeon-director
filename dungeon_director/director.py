"""AI director: turns tension and archetype signals into content knobs.

The director runs a three-phase pacing cycle inspired by classic
"build up / peak / relax" designs:

* ``BUILD_UP`` - pressure ramps up; spawn density is inversely related to
  current tension so quiet stretches get livelier.
* ``PEAK`` - tension crossed the peak threshold; spawning is held at a
  sustain level for at least ``min_peak_time`` seconds.
* ``RELAX`` - spawning stops and loot is boosted until the player has
  recovered (tension below ``relax_floor``) for ``relax_duration`` seconds.

The decision logic is a set of pure functions over immutable values.
This keeps it deterministic for replays and trivial to unit test.
:class:`Director` is a thin stateful wrapper for the live game loop.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional, Protocol, Tuple, runtime_checkable

__all__ = [
    "ArchetypeSource",
    "Director",
    "DirectorDecision",
    "DirectorPolicy",
    "DirectorState",
    "Phase",
    "TensionSource",
    "archetype_bias",
    "decide",
    "next_state",
]


class Phase(str, Enum):
    """Pacing phase of the director cycle."""

    BUILD_UP = "build_up"
    PEAK = "peak"
    RELAX = "relax"


@runtime_checkable
class TensionSource(Protocol):
    """Anything that can report the player's current tension in ``[0, 1]``."""

    def current(self) -> float:  # pragma: no cover - protocol
        ...


@runtime_checkable
class ArchetypeSource(Protocol):
    """Anything that can report archetype confidence weights."""

    def weights(self) -> Mapping[str, float]:  # pragma: no cover - protocol
        ...


def _default_bias() -> Mapping[str, Tuple[float, float]]:
    # (spawn multiplier, loot multiplier) per archetype.
    return MappingProxyType(
        {
            "explorer": (0.9, 1.2),
            "speedrunner": (1.2, 0.8),
            "tactician": (1.1, 1.0),
            "hoarder": (1.0, 0.7),
        }
    )


@dataclass(frozen=True)
class DirectorPolicy:
    """Tunable thresholds and multipliers for the director."""

    peak_threshold: float = 0.75
    relax_floor: float = 0.3
    min_peak_time: float = 5.0
    relax_duration: float = 20.0
    base_spawn_density: float = 1.0
    base_loot_multiplier: float = 1.0
    peak_spawn_factor: float = 0.5
    relax_loot_factor: float = 1.5
    max_spawn_density: float = 3.0
    archetype_bias: Mapping[str, Tuple[float, float]] = field(
        default_factory=_default_bias
    )

    def __post_init__(self) -> None:
        if not 0.0 <= self.relax_floor < self.peak_threshold <= 1.0:
            raise ValueError(
                "expected 0 <= relax_floor < peak_threshold <= 1, got "
                f"relax_floor={self.relax_floor}, "
                f"peak_threshold={self.peak_threshold}"
            )
        for name in ("min_peak_time", "relax_duration"):
            if getattr(self, name) < 0.0:
                raise ValueError(f"{name} must be non-negative")
        for name in (
            "base_spawn_density",
            "base_loot_multiplier",
            "peak_spawn_factor",
            "relax_loot_factor",
            "max_spawn_density",
        ):
            if getattr(self, name) < 0.0:
                raise ValueError(f"{name} must be non-negative")


@dataclass(frozen=True)
class DirectorState:
    """Immutable snapshot of the pacing state machine."""

    phase: Phase = Phase.BUILD_UP
    time_in_phase: float = 0.0


@dataclass(frozen=True)
class DirectorDecision:
    """Content knobs consumed by spawners, loot tables and set pieces."""

    phase: Phase
    spawn_density: float
    loot_multiplier: float
    allow_set_pieces: bool


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def next_state(
    state: DirectorState, tension: float, dt: float, policy: DirectorPolicy
) -> DirectorState:
    """Advance the pacing state machine by ``dt`` seconds."""
    if dt < 0.0:
        raise ValueError("dt must be non-negative")
    tension = _clamp01(tension)
    elapsed = state.time_in_phase + dt

    if state.phase is Phase.BUILD_UP:
        if tension >= policy.peak_threshold:
            return DirectorState(Phase.PEAK, 0.0)
    elif state.phase is Phase.PEAK:
        if elapsed >= policy.min_peak_time and tension < policy.peak_threshold:
            return DirectorState(Phase.RELAX, 0.0)
    elif state.phase is Phase.RELAX:
        if elapsed >= policy.relax_duration and tension <= policy.relax_floor:
            return DirectorState(Phase.BUILD_UP, 0.0)

    return replace(state, time_in_phase=elapsed)


def archetype_bias(
    weights: Mapping[str, float], policy: DirectorPolicy
) -> Tuple[float, float]:
    """Blend per-archetype multipliers by normalized confidence weights.

    Archetypes missing from the policy contribute a neutral ``1.0``.
    Empty or all-zero weights yield ``(1.0, 1.0)``.
    """
    positive = {k: w for k, w in weights.items() if w > 0.0}
    total = sum(positive.values())
    if total <= 0.0:
        return 1.0, 1.0

    spawn = 0.0
    loot = 0.0
    for name, weight in positive.items():
        s, l = policy.archetype_bias.get(name, (1.0, 1.0))
        share = weight / total
        spawn += share * s
        loot += share * l
    return spawn, loot


def decide(
    state: DirectorState,
    tension: float,
    weights: Mapping[str, float],
    policy: DirectorPolicy,
) -> DirectorDecision:
    """Compute content knobs for the given state and signals."""
    tension = _clamp01(tension)
    spawn_bias, loot_bias = archetype_bias(weights, policy)
    base_spawn = policy.base_spawn_density * spawn_bias
    base_loot = policy.base_loot_multiplier * loot_bias

    if state.phase is Phase.BUILD_UP:
        # Quieter moments get more pressure; ramps down as tension rises.
        spawn = base_spawn * (0.5 + (1.0 - tension))
        loot = base_loot
        set_pieces = tension < policy.relax_floor
    elif state.phase is Phase.PEAK:
        spawn = base_spawn * policy.peak_spawn_factor
        loot = base_loot
        set_pieces = False
    else:
        spawn = 0.0
        loot = base_loot * policy.relax_loot_factor
        set_pieces = False

    return DirectorDecision(
        phase=state.phase,
        spawn_density=min(spawn, policy.max_spawn_density),
        loot_multiplier=loot,
        allow_set_pieces=set_pieces,
    )


class _NeutralArchetypes:
    def weights(self) -> Mapping[str, float]:
        return {}


class Director:
    """Stateful wrapper that polls signal sources and applies the policy."""

    def __init__(
        self,
        tension_source: TensionSource,
        archetype_source: Optional[ArchetypeSource] = None,
        policy: Optional[DirectorPolicy] = None,
    ) -> None:
        self._tension = tension_source
        self._archetypes: ArchetypeSource = archetype_source or _NeutralArchetypes()
        self.policy = policy or DirectorPolicy()
        self._state = DirectorState()
        self._last: Optional[DirectorDecision] = None

    @property
    def state(self) -> DirectorState:
        return self._state

    @property
    def phase(self) -> Phase:
        return self._state.phase

    @property
    def last_decision(self) -> Optional[DirectorDecision]:
        return self._last

    def update(self, dt: float) -> DirectorDecision:
        """Advance by ``dt`` seconds and return the fresh decision."""
        tension = self._tension.current()
        self._state = next_state(self._state, tension, dt, self.policy)
        self._last = decide(
            self._state, tension, self._archetypes.weights(), self.policy
        )
        return self._last

    def reset(self) -> None:
        """Return to the initial build-up phase (e.g. on floor change)."""
        self._state = DirectorState()
        self._last = None
