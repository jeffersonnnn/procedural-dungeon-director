"""Deterministic, seedable random number streams.

Every subsystem draws randomness from a named substream forked off the
root simulation seed. Substreams are derived purely from the parent seed
and the fork labels. They never depend on how many values the parent
has consumed. This lets lazily regenerated dungeon chunks reproduce the
same content no matter when they are generated.

Seed derivation uses BLAKE2b rather than ``hash()``. The built-in
function is salted per process for ``str``/``bytes`` (see
``PYTHONHASHSEED``), which would make replays non-reproducible across
runs.
"""

from __future__ import annotations

import hashlib
import random
import struct
from typing import Any, Hashable, MutableSequence, Sequence, Tuple, TypeVar

T = TypeVar("T")

_MASK64 = (1 << 64) - 1
_PERSON = b"dd-rng-v2"


def _encode_label(label: Hashable) -> bytes:
    """Encode a fork label into an unambiguous, process-independent byte string."""
    # bool must be checked before int because bool is a subclass of int.
    if label is None:
        return b"N"
    if isinstance(label, bool):
        return b"B1" if label else b"B0"
    if isinstance(label, int):
        return b"I" + str(label).encode("ascii")
    if isinstance(label, str):
        return b"S" + label.encode("utf-8")
    if isinstance(label, bytes):
        return b"Y" + label
    if isinstance(label, tuple):
        parts = [_encode_label(item) for item in label]
        out = bytearray(b"T")
        out += struct.pack("<I", len(parts))
        for part in parts:
            out += struct.pack("<I", len(part))
            out += part
        return bytes(out)
    raise TypeError(
        f"unsupported RNG fork label type {type(label).__name__!r}; "
        "use str, int, bytes, bool, None or tuples of those"
    )


def derive_seed(parent_seed: int, *labels: Hashable) -> int:
    """Derive a 64-bit child seed from ``parent_seed`` and ``labels``.

    Each label is length-prefixed. This keeps ``("a", "bc")`` and
    ``("ab", "c")`` from producing the same stream.
    """
    h = hashlib.blake2b(digest_size=8, person=_PERSON)
    h.update(struct.pack("<Q", parent_seed & _MASK64))
    h.update(struct.pack("<I", len(labels)))
    for label in labels:
        encoded = _encode_label(label)
        h.update(struct.pack("<I", len(encoded)))
        h.update(encoded)
    return int.from_bytes(h.digest(), "little")


class DeterministicRNG:
    """A seedable random stream that can fork reproducible child streams."""

    __slots__ = ("_seed", "_path", "_random")

    def __init__(self, seed: int, *, path: Tuple[Hashable, ...] = ()) -> None:
        if not isinstance(seed, int) or isinstance(seed, bool):
            raise TypeError(f"seed must be an int, got {type(seed).__name__}")
        self._seed = seed & _MASK64
        self._path = tuple(path)
        self._random = random.Random(self._seed)

    # -- identity -------------------------------------------------------
    @property
    def seed(self) -> int:
        return self._seed

    @property
    def path(self) -> Tuple[Hashable, ...]:
        return self._path

    def fork(self, *labels: Hashable) -> "DeterministicRNG":
        """Return an independent child stream identified by ``labels``.

        Forking does not advance this stream. The same labels always
        yield the same child, regardless of prior draws.
        """
        if not labels:
            raise ValueError("fork() requires at least one label")
        return DeterministicRNG(
            derive_seed(self._seed, *labels), path=self._path + labels
        )

    # -- draws ----------------------------------------------------------
    def random(self) -> float:
        return self._random.random()

    def uniform(self, low: float, high: float) -> float:
        return self._random.uniform(low, high)

    def randint(self, low: int, high: int) -> int:
        """Inclusive on both ends, like :func:`random.randint`."""
        if low > high:
            raise ValueError(f"randint low ({low}) > high ({high})")
        return self._random.randint(low, high)

    def chance(self, probability: float) -> bool:
        if probability <= 0.0:
            return False
        if probability >= 1.0:
            return True
        return self._random.random() < probability

    def choice(self, seq: Sequence[T]) -> T:
        if not seq:
            raise IndexError("cannot choose from an empty sequence")
        return seq[self._random.randrange(len(seq))]

    def weighted_choice(self, items: Sequence[T], weights: Sequence[float]) -> T:
        if len(items) != len(weights):
            raise ValueError("items and weights must have the same length")
        if not items:
            raise IndexError("cannot choose from an empty sequence")
        total = 0.0
        for w in weights:
            if w < 0:
                raise ValueError("weights must be non-negative")
            total += w
        if total <= 0.0:
            raise ValueError("at least one weight must be positive")
        threshold = self._random.random() * total
        acc = 0.0
        for item, w in zip(items, weights):
            acc += w
            if threshold < acc:
                return item
        # Floating point slack: fall back to the last positively weighted item.
        for item, w in zip(reversed(items), reversed(weights)):
            if w > 0:
                return item
        raise AssertionError("unreachable")

    def shuffle(self, seq: MutableSequence[Any]) -> None:
        # Explicit Fisher-Yates so behaviour cannot drift between Python versions.
        for i in range(len(seq) - 1, 0, -1):
            j = self._random.randrange(i + 1)
            seq[i], seq[j] = seq[j], seq[i]

    def sample(self, seq: Sequence[T], k: int) -> list:
        if k < 0 or k > len(seq):
            raise ValueError(f"sample size {k} out of range for {len(seq)} items")
        pool = list(seq)
        self.shuffle(pool)
        return pool[:k]

    # -- state ----------------------------------------------------------
    def getstate(self) -> Any:
        return self._random.getstate()

    def setstate(self, state: Any) -> None:
        self._random.setstate(state)

    def __repr__(self) -> str:
        path = "/".join(str(p) for p in self._path) or "<root>"
        return f"DeterministicRNG(seed={self._seed:#018x}, path={path})"


# Short alias used throughout the codebase.
RNG = DeterministicRNG

__all__ = ["DeterministicRNG", "RNG", "derive_seed"]
