"""Player archetype classification from behavioral telemetry.

The classifier turns a compact vector of normalized behavioral features into
a probability distribution over four play styles: explorer, speedrunner,
tactician, and hoarder. A linear scoring model feeds a temperature-controlled
softmax. Exponential smoothing keeps the estimate stable across noisy
samples, and a hysteresis margin stops the dominant label from flickering.

The resulting probabilities are blended into a set of generation bias knobs.
The director and level generator consume these knobs to steer content toward
the detected style. Every operation is pure arithmetic in a fixed iteration
order, so classification stays deterministic under seeded replays.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from enum import Enum
from typing import Dict, Mapping, Optional, Tuple


class Archetype(str, Enum):
    EXPLORER = "explorer"
    SPEEDRUNNER = "speedrunner"
    TACTICIAN = "tactician"
    HOARDER = "hoarder"


ARCHETYPE_ORDER: Tuple[Archetype, ...] = (
    Archetype.EXPLORER,
    Archetype.SPEEDRUNNER,
    Archetype.TACTICIAN,
    Archetype.HOARDER,
)


def _clamp01(value: float) -> float:
    if math.isnan(value):
        return 0.0
    return max(0.0, min(1.0, float(value)))


@dataclass(frozen=True)
class BehaviorFeatures:
    """Normalized behavioral signals, each expected in the range [0, 1].

    Attributes:
        exploration_ratio: Fraction of reachable tiles the player has revealed.
        pace: Normalized rate of room progression. 1.0 means very fast.
        retreat_rate: Retreats per engagement.
        hoard_ratio: Unspent consumables divided by consumables collected.
        engagement_rate: Fights initiated divided by encounters seen.
        damage_efficiency: Inverse of normalized damage taken per fight.
    """

    exploration_ratio: float = 0.5
    pace: float = 0.5
    retreat_rate: float = 0.5
    hoard_ratio: float = 0.5
    engagement_rate: float = 0.5
    damage_efficiency: float = 0.5

    def clamped(self) -> "BehaviorFeatures":
        return BehaviorFeatures(
            **{f.name: _clamp01(getattr(self, f.name)) for f in fields(self)}
        )

    def as_dict(self) -> Dict[str, float]:
        return {f.name: float(getattr(self, f.name)) for f in fields(self)}

    @classmethod
    def from_mapping(cls, data: Mapping[str, float]) -> "BehaviorFeatures":
        """Build features from a mapping. Unknown keys are ignored and values are clamped."""
        known = {f.name for f in fields(cls)}
        kwargs = {key: float(value) for key, value in data.items() if key in known}
        return cls(**kwargs).clamped()


# Linear weights applied to features centered at 0.5. A positive weight means
# that a higher-than-neutral value of the feature counts toward the archetype.
DEFAULT_WEIGHTS: Dict[Archetype, Dict[str, float]] = {
    Archetype.EXPLORER: {
        "exploration_ratio": 2.0,
        "pace": -1.0,
    },
    Archetype.SPEEDRUNNER: {
        "pace": 2.0,
        "exploration_ratio": -1.0,
        "engagement_rate": -0.5,
        "hoard_ratio": -0.5,
    },
    Archetype.TACTICIAN: {
        "damage_efficiency": 1.5,
        "retreat_rate": 0.75,
        "engagement_rate": 0.5,
        "pace": -0.25,
    },
    Archetype.HOARDER: {
        "hoard_ratio": 2.0,
        "engagement_rate": -0.5,
        "retreat_rate": 0.5,
    },
}


# Multiplicative generation knobs per archetype. A value of 1.0 is neutral.
GENERATION_BIAS: Dict[Archetype, Dict[str, float]] = {
    Archetype.EXPLORER: {
        "side_room_ratio": 1.4,
        "secret_density": 1.6,
        "shortcut_chance": 0.8,
        "encounter_complexity": 1.0,
        "loot_multiplier": 1.1,
        "consumable_ratio": 1.0,
    },
    Archetype.SPEEDRUNNER: {
        "side_room_ratio": 0.7,
        "secret_density": 0.8,
        "shortcut_chance": 1.6,
        "encounter_complexity": 0.9,
        "loot_multiplier": 0.9,
        "consumable_ratio": 1.0,
    },
    Archetype.TACTICIAN: {
        "side_room_ratio": 1.0,
        "secret_density": 1.0,
        "shortcut_chance": 1.0,
        "encounter_complexity": 1.5,
        "loot_multiplier": 1.0,
        "consumable_ratio": 1.1,
    },
    Archetype.HOARDER: {
        "side_room_ratio": 1.1,
        "secret_density": 1.0,
        "shortcut_chance": 1.0,
        "encounter_complexity": 1.1,
        "loot_multiplier": 0.8,
        "consumable_ratio": 0.7,
    },
}


def score_features(
    features: BehaviorFeatures,
    weights: Optional[Mapping[Archetype, Mapping[str, float]]] = None,
) -> Dict[Archetype, float]:
    """Return the raw linear score for each archetype."""
    weights = weights if weights is not None else DEFAULT_WEIGHTS
    values = features.clamped().as_dict()
    scores: Dict[Archetype, float] = {}
    for archetype in ARCHETYPE_ORDER:
        total = 0.0
        for name, weight in sorted(weights.get(archetype, {}).items()):
            if name not in values:
                raise KeyError(f"unknown behavior feature in weights: {name!r}")
            total += weight * (values[name] - 0.5)
        scores[archetype] = total
    return scores


def softmax(scores: Mapping[Archetype, float], temperature: float = 0.5) -> Dict[Archetype, float]:
    """Convert raw scores into a probability distribution."""
    if temperature <= 0.0:
        raise ValueError("temperature must be positive")
    peak = max(scores[a] for a in ARCHETYPE_ORDER)
    exps = {a: math.exp((scores[a] - peak) / temperature) for a in ARCHETYPE_ORDER}
    total = sum(exps[a] for a in ARCHETYPE_ORDER)
    return {a: exps[a] / total for a in ARCHETYPE_ORDER}


def blend_bias(
    probabilities: Mapping[Archetype, float], strength: float = 1.0
) -> Dict[str, float]:
    """Blend per-archetype generation knobs, weighting each by its probability.

    A strength of 0.0 makes every knob neutral (1.0). A strength of 1.0 applies
    the probability-weighted bias in full.
    """
    strength = _clamp01(strength)
    knob_names = sorted({k for bias in GENERATION_BIAS.values() for k in bias})
    blended: Dict[str, float] = {}
    for knob in knob_names:
        offset = 0.0
        for archetype in ARCHETYPE_ORDER:
            p = probabilities.get(archetype, 0.0)
            offset += p * (GENERATION_BIAS[archetype].get(knob, 1.0) - 1.0)
        blended[knob] = 1.0 + strength * offset
    return blended


@dataclass(frozen=True)
class ArchetypeEstimate:
    dominant: Optional[Archetype]
    probabilities: Dict[Archetype, float]
    confidence: float
    samples: int

    def bias(self, strength: Optional[float] = None) -> Dict[str, float]:
        """Return generation knobs. By default the bias is scaled by confidence."""
        if self.dominant is None:
            return blend_bias(self.probabilities, 0.0)
        return blend_bias(
            self.probabilities, self.confidence if strength is None else strength
        )


class ArchetypeClassifier:
    """Classifier that keeps a smoothed estimate across feature updates.

    Args:
        weights: Per-archetype linear weights over centered features.
        temperature: Softmax temperature. Lower values give sharper distributions.
        smoothing: Weight of each new sample in the exponential moving average.
        switch_margin: Probability lead a challenger needs to replace the
            current dominant archetype.
        min_samples: Number of updates required before a dominant label is
            reported.
    """

    def __init__(
        self,
        weights: Optional[Mapping[Archetype, Mapping[str, float]]] = None,
        temperature: float = 0.5,
        smoothing: float = 0.3,
        switch_margin: float = 0.1,
        min_samples: int = 3,
    ) -> None:
        if not 0.0 < smoothing <= 1.0:
            raise ValueError("smoothing must be in (0, 1]")
        if temperature <= 0.0:
            raise ValueError("temperature must be positive")
        if min_samples < 1:
            raise ValueError("min_samples must be at least 1")
        self.weights = weights if weights is not None else DEFAULT_WEIGHTS
        self.temperature = temperature
        self.smoothing = smoothing
        self.switch_margin = switch_margin
        self.min_samples = min_samples
        self.reset()

    def reset(self) -> None:
        uniform = 1.0 / len(ARCHETYPE_ORDER)
        self._probabilities: Dict[Archetype, float] = {a: uniform for a in ARCHETYPE_ORDER}
        self._dominant: Optional[Archetype] = None
        self._samples = 0

    @property
    def probabilities(self) -> Dict[Archetype, float]:
        return dict(self._probabilities)

    @property
    def dominant(self) -> Optional[Archetype]:
        return self._dominant

    @property
    def samples(self) -> int:
        return self._samples

    def update(self, features: BehaviorFeatures) -> ArchetypeEstimate:
        instant = softmax(score_features(features, self.weights), self.temperature)
        if self._samples == 0:
            self._probabilities = instant
        else:
            s = self.smoothing
            self._probabilities = {
                a: (1.0 - s) * self._probabilities[a] + s * instant[a]
                for a in ARCHETYPE_ORDER
            }
        self._samples += 1
        self._update_dominant()
        return self.estimate()

    def update_from_mapping(self, data: Mapping[str, float]) -> ArchetypeEstimate:
        return self.update(BehaviorFeatures.from_mapping(data))

    def estimate(self) -> ArchetypeEstimate:
        ranked = sorted(
            ARCHETYPE_ORDER,
            key=lambda a: (-self._probabilities[a], ARCHETYPE_ORDER.index(a)),
        )
        if self._dominant is None:
            confidence = 0.0
        else:
            runner_up = max(
                self._probabilities[a] for a in ARCHETYPE_ORDER if a != self._dominant
            )
            confidence = _clamp01(self._probabilities[self._dominant] - runner_up)
        del ranked
        return ArchetypeEstimate(
            dominant=self._dominant,
            probabilities=dict(self._probabilities),
            confidence=confidence,
            samples=self._samples,
        )

    def _update_dominant(self) -> None:
        if self._samples < self.min_samples:
            return
        candidate = max(
            ARCHETYPE_ORDER,
            key=lambda a: (self._probabilities[a], -ARCHETYPE_ORDER.index(a)),
        )
        if self._dominant is None:
            self._dominant = candidate
            return
        if candidate == self._dominant:
            return
        lead = self._probabilities[candidate] - self._probabilities[self._dominant]
        if lead >= self.switch_margin:
            self._dominant = candidate
