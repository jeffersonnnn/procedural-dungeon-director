"""Deterministic, seedable random number streams.

Every subsystem (layout, WFC, spawns, loot, narrative, ...) draws from its own
named substream. Substreams are derived from the parent seed and the stream
name, so adding draws to one subsystem never perturbs another. This keeps
replays and bug reproductions stable.

Substream seeds were previously derived with ``hash((seed, name))``. Python
salts ``str`` hashes per process (``PYTHONHASHSEED``), so the same root seed
produced different dungeons on every launch, which broke replays and made
headless batch runs irreproducible. Seeds are now derived with keyed BLAKE2b,
which is stable across processes, platforms and Python versions.
"""

from __future__ import annotations

import hashlib
import random
import struct
from typing import Any, Dict, List, MutableSequence, Optional, Sequence, TypeVar

T = TypeVar("T")

_SEED_MASK = (1 << 64) - 1


def normalize_seed(seed: int) -> int:
    """Fold an arbitrary integer (including negatives) into an unsigned 64-bit seed."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"seed must be an int, got {type(seed).__name__}")
    return seed & _SEED_MASK


def derive_seed(parent: int, name: str) -> int:
    """Derive a child seed from ``parent`` and a stream ``name``.

    The result depends only on its inputs, never on interpreter state, so it
    is safe to persist in replay files.
    """
    if not isinstance(name, str):
        raise TypeError(f"stream name must be a str, got {type(name).__name__}")
    if not name:
        raise ValueError("stream name must be non-empty")
    key = struct.pack("<Q", normalize_seed(parent))
    digest = hashlib.blake2b(name.encode("utf-8"), digest_size=8, key=key).digest()
    return int.from_bytes(digest, "little")


class RNG:
    """A seeded random source with lazily created, named substreams."""

    __slots__ = ("_seed", "_path", "_random", "_streams")

    def __init__(self, seed: int, *, path: str = "root") -> None:
        self._seed = normalize_seed(seed)
        self._path = path
        self._random = random.Random(self._seed)
        self._streams: Dict[str, "RNG"] = {}

    # ------------------------------------------------------------------
    # Identity
    # ------------------------------------------------------------------
    @property
    def seed(self) -> int:
        return self._seed

    @property
    def path(self) -> str:
        return self._path

    def __repr__(self) -> str:
        return f"RNG(seed={self._seed:#018x}, path={self._path!r})"

    # ------------------------------------------------------------------
    # Substreams
    # ------------------------------------------------------------------
    def stream(self, name: str) -> "RNG":
        """Return the named substream, creating it on first access."""
        child = self._streams.get(name)
        if child is None:
            child = RNG(derive_seed(self._seed, name), path=f"{self._path}/{name}")
            self._streams[name] = child
        return child

    def fork(self, name: str) -> "RNG":
        """Return a fresh, uncached generator for ``name`` (always starts at draw 0)."""
        return RNG(derive_seed(self._seed, name), path=f"{self._path}/{name}")

    # ------------------------------------------------------------------
    # Draws
    # ------------------------------------------------------------------
    def random(self) -> float:
        return self._random.random()

    def uniform(self, low: float, high: float) -> float:
        return self._random.uniform(low, high)

    def randint(self, low: int, high: int) -> int:
        """Inclusive on both ends, like :func:`random.randint`."""
        return self._random.randint(low, high)

    def chance(self, probability: float) -> bool:
        if probability <= 0.0:
            return False
        if probability >= 1.0:
            return True
        return self._random.random() < probability

    def choice(self, items: Sequence[T]) -> T:
        if not items:
            raise IndexError("cannot choose from an empty sequence")
        return items[self._random.randrange(len(items))]

    def shuffle(self, items: MutableSequence[Any]) -> None:
        self._random.shuffle(items)

    def sample(self, items: Sequence[T], k: int) -> List[T]:
        return self._random.sample(list(items), k)

    def weighted_choice(self, items: Sequence[T], weights: Sequence[float]) -> T:
        if len(items) != len(weights):
            raise ValueError("items and weights must have the same length")
        if not items:
            raise IndexError("cannot choose from an empty sequence")
        if any(w < 0 for w in weights):
            raise ValueError("weights must be non-negative")
        total = float(sum(weights))
        if total <= 0.0:
            raise ValueError("at least one weight must be positive")
        target = self._random.random() * total
        cumulative = 0.0
        last_positive: Optional[T] = None
        for item, weight in zip(items, weights):
            if weight <= 0:
                continue
            last_positive = item
            cumulative += weight
            if target < cumulative:
                return item
        # Floating point rounding can leave target == total; fall back to the
        # last item that could actually be selected.
        assert last_positive is not None
        return last_positive

    # ------------------------------------------------------------------
    # Snapshots (used by replays)
    # ------------------------------------------------------------------
    def getstate(self) -> Dict[str, Any]:
        return {
            "seed": self._seed,
            "state": self._random.getstate(),
            "streams": {name: child.getstate() for name, child in self._streams.items()},
        }

    def setstate(self, snapshot: Dict[str, Any]) -> None:
        if normalize_seed(snapshot["seed"]) != self._seed:
            raise ValueError("snapshot was taken from a generator with a different seed")
        self._random.setstate(snapshot["state"])
        for name, child_state in snapshot.get("streams", {}).items():
            self.stream(name).setstate(child_state)


# Backwards-compatible alias.
DeterministicRNG = RNG

__all__ = ["RNG", "DeterministicRNG", "derive_seed", "normalize_seed"]
