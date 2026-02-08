"""Deterministic, seedable random streams for the simulation loop.

Every subsystem (layout, WFC, director, spawns) gets its own named child
stream forked from the root seed. That way adding a random call to one
system does not shift the sequence another system sees. It keeps replays
and bug reproductions stable while the code changes.

Child seeds used to come from the builtin ``hash()`` on the label string.
String hashing is salted per process (``PYTHONHASHSEED``), so the same root
seed produced different dungeons on every run. Seeds are now derived with a
keyed BLAKE2b digest, which is stable across processes, platforms and Python
versions.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any, MutableSequence, Sequence, TypeVar

T = TypeVar("T")

_MASK64 = (1 << 64) - 1
_PERSONALIZATION = b"dd-rng-v1"


def derive_seed(parent: int, label: str) -> int:
    """Derive a stable 64-bit child seed from ``parent`` and ``label``.

    The result depends only on its inputs. It does not depend on the
    interpreter's hash randomization.
    """
    if not isinstance(label, str):
        raise TypeError(f"RNG fork label must be str, got {type(label).__name__}")
    digest = hashlib.blake2b(digest_size=8, person=_PERSONALIZATION)
    digest.update((parent & _MASK64).to_bytes(8, "little"))
    digest.update(label.encode("utf-8"))
    return int.from_bytes(digest.digest(), "little")


class RNG:
    """A thin, explicitly seeded wrapper around :class:`random.Random`."""

    __slots__ = ("seed", "_rand")

    def __init__(self, seed: int) -> None:
        self.seed = int(seed) & _MASK64
        self._rand = random.Random(self.seed)

    def __repr__(self) -> str:
        return f"RNG(seed={self.seed:#018x})"

    # -- stream management -------------------------------------------------

    def fork(self, label: str) -> "RNG":
        """Return an independent child stream identified by ``label``.

        Forking does not consume values from this stream. The child is a
        pure function of ``(self.seed, label)``.
        """
        return RNG(derive_seed(self.seed, label))

    def getstate(self) -> Any:
        return self._rand.getstate()

    def setstate(self, state: Any) -> None:
        self._rand.setstate(state)

    # -- primitives --------------------------------------------------------

    def random(self) -> float:
        return self._rand.random()

    def randint(self, low: int, high: int) -> int:
        """Inclusive on both ends, like :func:`random.randint`."""
        return self._rand.randint(low, high)

    def uniform(self, low: float, high: float) -> float:
        return self._rand.uniform(low, high)

    def chance(self, probability: float) -> bool:
        if probability <= 0.0:
            return False
        if probability >= 1.0:
            return True
        return self._rand.random() < probability

    def choice(self, items: Sequence[T]) -> T:
        if not items:
            raise IndexError("cannot choose from an empty sequence")
        return items[self._rand.randrange(len(items))]

    def shuffle(self, items: MutableSequence[T]) -> None:
        self._rand.shuffle(items)

    def weighted_choice(self, items: Sequence[T], weights: Sequence[float]) -> T:
        """Pick one item with probability proportional to its weight.

        Zero-weight items are never selected. Floating-point drift can let the
        roll land past the end of the cumulative sum. In that case the last
        item with positive weight is returned instead of falling through.
        """
        if len(items) != len(weights):
            raise ValueError("items and weights must have the same length")
        if any(w < 0 for w in weights):
            raise ValueError("weights must be non-negative")
        total = float(sum(weights))
        if total <= 0.0:
            raise ValueError("at least one weight must be positive")

        roll = self._rand.random() * total
        cumulative = 0.0
        last_positive = -1
        for index, weight in enumerate(weights):
            if weight <= 0:
                continue
            last_positive = index
            cumulative += weight
            if roll < cumulative:
                return items[index]
        return items[last_positive]
