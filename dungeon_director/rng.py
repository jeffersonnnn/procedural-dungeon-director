"""Deterministic, seedable random number streams.

All randomness in the engine flows through :class:`RNG` instances, so a
single root seed reproduces an entire run. Subsystems such as the level
generator, the director and the narrative layer each draw from their own
*named substream*. Adding a random call in one subsystem therefore no longer
shifts the sequence seen by every other subsystem. That shift used to make
replays drift after unrelated code changes.

Substream seeds come from the parent seed and a label through a stable
hash (BLAKE2b). They are identical across Python versions and processes,
unlike the builtin ``hash`` which is salted per interpreter.
"""

from __future__ import annotations

import hashlib
import random
from bisect import bisect_right
from itertools import accumulate
from typing import Any, Dict, MutableSequence, Sequence, Tuple, TypeVar, Union

T = TypeVar("T")
Label = Union[str, int]

_MASK64 = (1 << 64) - 1


def derive_seed(parent_seed: int, *labels: Label) -> int:
    """Return a stable 64-bit seed derived from ``parent_seed`` and ``labels``.

    The derivation is order-sensitive. ``derive_seed(s, "a", "b")`` differs
    from ``derive_seed(s, "b", "a")``. A separator byte keeps
    ``("ab",)`` distinct from ``("a", "b")``.
    """
    digest = hashlib.blake2b(digest_size=8, person=b"dd-rng-v1")
    digest.update((int(parent_seed) & _MASK64).to_bytes(8, "little"))
    for label in labels:
        digest.update(b"\x1f")
        digest.update(str(label).encode("utf-8"))
    return int.from_bytes(digest.digest(), "little")


class RNG:
    """A seedable random stream that can spawn independent named children."""

    __slots__ = ("seed", "path", "_random", "_children")

    def __init__(self, seed: int = 0, *, path: Tuple[str, ...] = ()) -> None:
        self.seed: int = int(seed) & _MASK64
        self.path: Tuple[str, ...] = tuple(path)
        self._random = random.Random(self.seed)
        self._children: Dict[str, RNG] = {}

    def __repr__(self) -> str:
        name = "/".join(self.path) or "<root>"
        return f"RNG(seed={self.seed:#018x}, path={name!r})"

    # ------------------------------------------------------------------
    # Substreams
    # ------------------------------------------------------------------
    def stream(self, label: Label) -> "RNG":
        """Return the cached child stream for ``label``. It is created on first use.

        Repeated calls with the same label return the same object. A
        subsystem can call ``rng.stream("wfc")`` wherever it needs and keep
        drawing from one continuous sequence.
        """
        key = str(label)
        child = self._children.get(key)
        if child is None:
            child = RNG(derive_seed(self.seed, key), path=self.path + (key,))
            self._children[key] = child
        return child

    def fork(self, *labels: Label) -> "RNG":
        """Return a fresh, uncached stream derived from this stream's seed.

        Use this for short-lived generators, such as one per dungeon chunk
        (``rng.fork("chunk", x, y)``). Regenerating the same chunk then
        always starts from the same state.
        """
        if not labels:
            raise ValueError("fork() requires at least one label")
        names = tuple(str(label) for label in labels)
        return RNG(derive_seed(self.seed, *names), path=self.path + names)

    # ------------------------------------------------------------------
    # Draws
    # ------------------------------------------------------------------
    def random(self) -> float:
        return self._random.random()

    def uniform(self, low: float, high: float) -> float:
        return self._random.uniform(low, high)

    def randint(self, low: int, high: int) -> int:
        """Inclusive on both ends, matching :func:`random.randint`."""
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

    def weighted_choice(self, items: Sequence[T], weights: Sequence[float]) -> T:
        """Pick one item with probability proportional to its weight.

        Uses exactly one underlying draw, so the stream advances the same
        way regardless of how many items are supplied.
        """
        if len(items) != len(weights):
            raise ValueError("items and weights must have the same length")
        if not items:
            raise IndexError("cannot choose from an empty sequence")
        if any(w < 0 for w in weights):
            raise ValueError("weights must be non-negative")
        cumulative = list(accumulate(weights))
        total = cumulative[-1]
        if total <= 0:
            raise ValueError("at least one weight must be positive")
        index = bisect_right(cumulative, self._random.random() * total)
        return items[min(index, len(items) - 1)]

    def shuffle(self, items: MutableSequence[Any]) -> None:
        self._random.shuffle(items)

    def sample(self, items: Sequence[T], k: int) -> list:
        return self._random.sample(list(items), k)

    # ------------------------------------------------------------------
    # Snapshots (replays / bug reproduction)
    # ------------------------------------------------------------------
    def snapshot(self) -> Dict[str, Any]:
        """Capture this stream and every cached substream."""
        return {
            "seed": self.seed,
            "state": self._random.getstate(),
            "children": {k: c.snapshot() for k, c in self._children.items()},
        }

    def restore(self, snap: Dict[str, Any]) -> None:
        """Restore a state previously produced by :meth:`snapshot`."""
        if snap["seed"] != self.seed:
            raise ValueError(
                f"snapshot seed {snap['seed']:#x} does not match stream seed {self.seed:#x}"
            )
        self._random.setstate(snap["state"])
        for key, child_snap in snap["children"].items():
            self.stream(key).restore(child_snap)


# Backwards-compatible alias for code written against the old single-stream API.
DeterministicRNG = RNG


def make_rng(seed: int) -> RNG:
    """Create a root stream for a run."""
    return RNG(seed)
