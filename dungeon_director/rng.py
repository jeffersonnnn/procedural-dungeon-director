"""Deterministic, seedable random streams for the simulation loop.

Every subsystem (layout, director, spawns, narrative) pulls randomness from
its own named stream forked off a single root seed. That keeps one
subsystem's draws from shifting another's, which replays and bug
reproduction depend on.

Child seeds used to come from ``hash((seed, name))``. String hashing is
salted per interpreter process (``PYTHONHASHSEED``), so forked streams, and
every dungeon built from them, differed between runs that shared a seed.
Child seeds now come from a BLAKE2b digest, which is stable across processes,
platforms and Python versions.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any, MutableSequence, Sequence, TypeVar

T = TypeVar("T")

_MASK64 = (1 << 64) - 1


def derive_seed(parent_seed: int, name: str) -> int:
    """Return a stable 64-bit seed for the child stream ``name``.

    The result depends only on ``parent_seed`` and ``name``. It does not
    depend on interpreter state such as hash randomisation.
    """
    if not isinstance(name, str):
        raise TypeError(f"stream name must be str, got {type(name).__name__}")
    payload = f"{parent_seed & _MASK64}:{name}".encode("utf-8")
    digest = hashlib.blake2b(payload, digest_size=8).digest()
    return int.from_bytes(digest, "big")


class RNG:
    """A named, seedable random stream that can fork child streams."""

    __slots__ = ("seed", "name", "_random", "_children")

    def __init__(self, seed: int, name: str = "root") -> None:
        self.seed = int(seed) & _MASK64
        self.name = name
        self._random = random.Random(self.seed)
        self._children: dict[str, RNG] = {}

    def __repr__(self) -> str:
        return f"RNG(name={self.name!r}, seed={self.seed:#018x})"

    # ------------------------------------------------------------------
    # Stream management
    # ------------------------------------------------------------------
    def fork(self, name: str) -> "RNG":
        """Return the child stream called ``name``.

        Forking does not consume values from this stream. Repeated calls
        with the same name return the same child object, so subsystems that
        share a name also share one sequence.
        """
        child = self._children.get(name)
        if child is None:
            child = RNG(derive_seed(self.seed, name), name=f"{self.name}/{name}")
            self._children[name] = child
        return child

    def getstate(self) -> tuple[Any, ...]:
        return self._random.getstate()

    def setstate(self, state: tuple[Any, ...]) -> None:
        self._random.setstate(state)

    # ------------------------------------------------------------------
    # Draws
    # ------------------------------------------------------------------
    def random(self) -> float:
        return self._random.random()

    def uniform(self, low: float, high: float) -> float:
        return self._random.uniform(low, high)

    def randint(self, low: int, high: int) -> int:
        """Return an integer in ``[low, high]`` (inclusive)."""
        return self._random.randint(low, high)

    def chance(self, probability: float) -> bool:
        if probability <= 0.0:
            return False
        if probability >= 1.0:
            return True
        return self._random.random() < probability

    def choice(self, items: Sequence[T]) -> T:
        if not items:
            raise IndexError(f"cannot choose from an empty sequence ({self.name})")
        return items[self._random.randrange(len(items))]

    def weighted_choice(self, items: Sequence[T], weights: Sequence[float]) -> T:
        if len(items) != len(weights):
            raise ValueError("items and weights must have the same length")
        if not items:
            raise IndexError(f"cannot choose from an empty sequence ({self.name})")
        if any(w < 0 for w in weights):
            raise ValueError("weights must be non-negative")
        total = float(sum(weights))
        if total <= 0.0:
            raise ValueError("at least one weight must be positive")
        target = self._random.random() * total
        cumulative = 0.0
        for item, weight in zip(items, weights):
            cumulative += weight
            if target < cumulative:
                return item
        # Floating-point rounding can leave target at or just past the total.
        # Fall back to the last item that has a positive weight.
        for item, weight in zip(reversed(items), reversed(weights)):
            if weight > 0:
                return item
        raise AssertionError("unreachable")  # pragma: no cover

    def shuffle(self, items: MutableSequence[Any]) -> None:
        self._random.shuffle(items)

    def sample(self, items: Sequence[T], k: int) -> list[T]:
        return self._random.sample(list(items), k)
