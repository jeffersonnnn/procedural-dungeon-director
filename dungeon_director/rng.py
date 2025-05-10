"""Deterministic random number streams.

Every subsystem (level generation, spawning, loot, narrative) draws from its
own named sub-stream forked from a single root seed. Forking is derived from a
stable hash of the parent seed and the stream name, so adding a new consumer
in one subsystem never perturbs the sequence observed by another. This is what
makes replays and bug reproduction reliable.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any, MutableSequence, Sequence, TypeVar

T = TypeVar("T")

_SEED_BYTES = 8


def derive_seed(parent_seed: int, name: str) -> int:
    """Derive a child seed from ``parent_seed`` and a stream ``name``.

    Uses BLAKE2b rather than ``hash()`` because the builtin is salted per
    process and would break cross-run determinism.
    """
    digest = hashlib.blake2b(
        f"{parent_seed}:{name}".encode("utf-8"), digest_size=_SEED_BYTES
    ).digest()
    return int.from_bytes(digest, "big")


class RNGStream:
    """A named, seedable random stream that can fork child streams."""

    __slots__ = ("seed", "name", "_rng", "_children")

    def __init__(self, seed: int, name: str = "root") -> None:
        self.seed = int(seed)
        self.name = name
        self._rng = random.Random(self.seed)
        self._children: dict[str, RNGStream] = {}

    def fork(self, name: str) -> "RNGStream":
        """Return the child stream called ``name``, creating it on first use.

        Repeated calls with the same name return the same stream object so
        that state is preserved across calls within a run.
        """
        child = self._children.get(name)
        if child is None:
            child = RNGStream(derive_seed(self.seed, name), f"{self.name}/{name}")
            self._children[name] = child
        return child

    def fresh(self, name: str) -> "RNGStream":
        """Return a brand-new stream for ``name`` without caching it.

        Useful for regenerating a chunk from scratch with identical output.
        """
        return RNGStream(derive_seed(self.seed, name), f"{self.name}/{name}")

    def random(self) -> float:
        return self._rng.random()

    def randint(self, low: int, high: int) -> int:
        """Inclusive on both ends, matching :func:`random.randint`."""
        return self._rng.randint(low, high)

    def uniform(self, low: float, high: float) -> float:
        return self._rng.uniform(low, high)

    def chance(self, probability: float) -> bool:
        return self._rng.random() < probability

    def choice(self, items: Sequence[T]) -> T:
        if not items:
            raise IndexError("cannot choose from an empty sequence")
        return items[self._rng.randrange(len(items))]

    def weighted_choice(self, items: Sequence[T], weights: Sequence[float]) -> T:
        if len(items) != len(weights):
            raise ValueError("items and weights must have the same length")
        total = sum(weights)
        if not items or total <= 0:
            raise ValueError("weighted_choice requires positive total weight")
        threshold = self._rng.random() * total
        cumulative = 0.0
        for item, weight in zip(items, weights):
            cumulative += weight
            if threshold < cumulative:
                return item
        return items[-1]

    def shuffle(self, items: MutableSequence[Any]) -> None:
        self._rng.shuffle(items)

    def get_state(self) -> tuple[Any, ...]:
        return self._rng.getstate()

    def set_state(self, state: tuple[Any, ...]) -> None:
        self._rng.setstate(state)

    def __repr__(self) -> str:
        return f"RNGStream(name={self.name!r}, seed={self.seed})"
