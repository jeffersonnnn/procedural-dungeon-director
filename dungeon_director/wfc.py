"""Wave function collapse (WFC) solver for room interiors.

The mission graph decides *which* rooms exist and how they connect; this
module decides what the inside of a single room looks like. Each room is a
small grid whose perimeter is fixed (walls plus door openings) and whose
interior is filled by repeatedly collapsing the lowest-entropy cell and
propagating adjacency constraints to its neighbours.

The solver is deterministic for a given random source, so rooms can be
regenerated exactly from a seed. That is required by replays and by
lazy chunk regeneration. Weights can be biased per call, which lets the
director skew rooms toward a detected player archetype (more cover for
tacticians, more open floor for speedrunners) without touching the
underlying rules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import (
    Dict,
    FrozenSet,
    Iterable,
    Iterator,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
)

Coord = Tuple[int, int]

DIRECTIONS: Tuple[Coord, ...] = ((0, -1), (1, 0), (0, 1), (-1, 0))

WALL = "#"
FLOOR = "."
DOOR = "D"
WALKABLE: FrozenSet[str] = frozenset({FLOOR, "^", DOOR})


class RandomSource(Protocol):
    """Minimal interface required from a random generator."""

    def random(self) -> float:  # pragma: no cover - protocol definition
        ...


class RoomGenerationError(RuntimeError):
    """Raised when no acceptable room could be produced."""


class WFCContradiction(RoomGenerationError):
    """Raised when constraint propagation leaves a cell with no options."""


@dataclass(frozen=True)
class TileSet:
    """Tiles, their base selection weights and symmetric adjacency rules.

    Tiles with a weight of zero are never chosen freely by the solver but may
    still be placed as fixed constraints (doors are the typical example).
    """

    weights: Mapping[str, float]
    adjacency: Mapping[str, FrozenSet[str]]

    @classmethod
    def from_pairs(
        cls,
        weights: Mapping[str, float],
        pairs: Iterable[Tuple[str, str]],
    ) -> "TileSet":
        adjacency: Dict[str, Set[str]] = {tile: set() for tile in weights}
        for tile, weight in weights.items():
            if weight < 0:
                raise ValueError(f"tile {tile!r} has negative weight {weight}")
        for a, b in pairs:
            if a not in adjacency or b not in adjacency:
                raise ValueError(f"adjacency pair ({a!r}, {b!r}) references unknown tile")
            adjacency[a].add(b)
            adjacency[b].add(a)
        return cls(
            weights=dict(weights),
            adjacency={tile: frozenset(n) for tile, n in adjacency.items()},
        )

    def compatible(self, a: str, b: str) -> bool:
        return b in self.adjacency.get(a, frozenset())


DEFAULT_TILESET = TileSet.from_pairs(
    weights={
        FLOOR: 6.0,
        WALL: 0.6,  # interior rubble
        "o": 0.4,  # pillar
        "~": 0.8,  # water
        "^": 0.25,  # trap
        DOOR: 0.0,  # only ever placed as a fixed constraint
    },
    pairs=[
        (FLOOR, FLOOR),
        (FLOOR, WALL),
        (FLOOR, "o"),
        (FLOOR, "~"),
        (FLOOR, "^"),
        (WALL, WALL),
        (WALL, "o"),
        (WALL, "~"),
        (WALL, "^"),
        ("~", "~"),
        (DOOR, FLOOR),
        (DOOR, WALL),
    ],
)


@dataclass(frozen=True)
class RoomSpec:
    """Shape of a room: outer dimensions and door positions on the perimeter."""

    width: int
    height: int
    doors: Tuple[Coord, ...] = ()

    def __post_init__(self) -> None:
        if self.width < 3 or self.height < 3:
            raise ValueError("rooms must be at least 3x3 to have an interior")
        for x, y in self.doors:
            if not (0 <= x < self.width and 0 <= y < self.height):
                raise ValueError(f"door {(x, y)} is outside the room")
            on_x_edge = x in (0, self.width - 1)
            on_y_edge = y in (0, self.height - 1)
            if on_x_edge == on_y_edge:
                raise ValueError(f"door {(x, y)} must lie on a wall, not a corner or the interior")

    def is_perimeter(self, x: int, y: int) -> bool:
        return x in (0, self.width - 1) or y in (0, self.height - 1)

    def inward(self, door: Coord) -> Coord:
        """Interior cell directly inside a door."""
        x, y = door
        if x == 0:
            return (1, y)
        if x == self.width - 1:
            return (x - 1, y)
        if y == 0:
            return (x, 1)
        return (x, y - 1)


@dataclass(frozen=True)
class Room:
    width: int
    height: int
    rows: Tuple[str, ...]

    def tile_at(self, x: int, y: int) -> str:
        return self.rows[y][x]

    def cells(self) -> Iterator[Tuple[Coord, str]]:
        for y, row in enumerate(self.rows):
            for x, tile in enumerate(row):
                yield (x, y), tile

    def walkable(self) -> List[Coord]:
        return [coord for coord, tile in self.cells() if tile in WALKABLE]

    def render(self) -> str:
        return "\n".join(self.rows)


class WaveFunction:
    """Grid of superposed cells solved by entropy-ordered collapse."""

    def __init__(
        self,
        width: int,
        height: int,
        tileset: TileSet,
        weights: Optional[Mapping[str, float]] = None,
    ) -> None:
        self.width = width
        self.height = height
        self.tileset = tileset
        self.weights: Dict[str, float] = dict(weights if weights is not None else tileset.weights)
        free = frozenset(t for t, w in self.weights.items() if w > 0)
        if not free:
            raise ValueError("tileset has no freely placeable tiles")
        self.cells: List[Set[str]] = [set(free) for _ in range(width * height)]

    def _index(self, x: int, y: int) -> int:
        return y * self.width + x

    def _neighbors(self, idx: int) -> Iterator[int]:
        x, y = idx % self.width, idx // self.width
        for dx, dy in DIRECTIONS:
            nx, ny = x + dx, y + dy
            if 0 <= nx < self.width and 0 <= ny < self.height:
                yield ny * self.width + nx

    def fix(self, constraints: Mapping[Coord, str]) -> None:
        """Force cells to specific tiles, then propagate all of them at once.

        Fixed tiles bypass the free-tile set, so zero-weight tiles such as
        doors can be placed here.
        """
        touched = []
        for (x, y), tile in sorted(constraints.items(), key=lambda item: (item[0][1], item[0][0])):
            if tile not in self.tileset.adjacency:
                raise ValueError(f"unknown tile {tile!r}")
            idx = self._index(x, y)
            self.cells[idx] = {tile}
            touched.append(idx)
        self.propagate(touched)

    def restrict(self, coord: Coord, options: Iterable[str]) -> None:
        idx = self._index(*coord)
        reduced = self.cells[idx] & set(options)
        if not reduced:
            raise WFCContradiction(f"cell {coord} cannot satisfy {sorted(options)}")
        if reduced != self.cells[idx]:
            self.cells[idx] = reduced
            self.propagate([idx])

    def propagate(self, start: Sequence[int]) -> None:
        stack = list(start)
        while stack:
            idx = stack.pop()
            allowed: Set[str] = set()
            for tile in self.cells[idx]:
                allowed |= self.tileset.adjacency[tile]
            for n in self._neighbors(idx):
                current = self.cells[n]
                reduced = current & allowed
                if reduced != current:
                    if not reduced:
                        x, y = n % self.width, n // self.width
                        raise WFCContradiction(f"cell {(x, y)} has no remaining options")
                    self.cells[n] = reduced
                    stack.append(n)

    def entropy(self, idx: int) -> float:
        ws = [self.weights[t] for t in self.cells[idx]]
        total = sum(ws)
        return math.log(total) - sum(w * math.log(w) for w in ws) / total

    def collapse_next(self, rng: RandomSource) -> bool:
        best: Optional[int] = None
        best_entropy = math.inf
        for idx, options in enumerate(self.cells):
            if len(options) <= 1:
                continue
            # Tiny noise breaks ties without biasing toward the grid origin.
            e = self.entropy(idx) + rng.random() * 1e-6
            if e < best_entropy:
                best, best_entropy = idx, e
        if best is None:
            return False

        options = sorted(self.cells[best])
        total = sum(self.weights[t] for t in options)
        roll = rng.random() * total
        choice = options[-1]
        for tile in options:
            roll -= self.weights[tile]
            if roll < 0:
                choice = tile
                break
        self.cells[best] = {choice}
        self.propagate([best])
        return True

    def solve(self, rng: RandomSource) -> List[str]:
        while self.collapse_next(rng):
            pass
        rows = []
        for y in range(self.height):
            rows.append("".join(next(iter(self.cells[self._index(x, y)])) for x in range(self.width)))
        return rows


def _biased_weights(tileset: TileSet, bias: Optional[Mapping[str, float]]) -> Dict[str, float]:
    weights = dict(tileset.weights)
    if bias:
        for tile, factor in bias.items():
            if tile not in weights:
                raise ValueError(f"bias references unknown tile {tile!r}")
            if factor < 0:
                raise ValueError(f"bias for {tile!r} must be non-negative")
            weights[tile] *= factor
    return weights


def _reachable(rows: Sequence[str], start: Coord) -> Set[Coord]:
    height, width = len(rows), len(rows[0])
    seen = {start}
    stack = [start]
    while stack:
        x, y = stack.pop()
        for dx, dy in DIRECTIONS:
            nx, ny = x + dx, y + dy
            if 0 <= nx < width and 0 <= ny < height and (nx, ny) not in seen:
                if rows[ny][nx] in WALKABLE:
                    seen.add((nx, ny))
                    stack.append((nx, ny))
    return seen


def _acceptable(spec: RoomSpec, rows: Sequence[str], min_open: float) -> bool:
    interior = (spec.width - 2) * (spec.height - 2)
    if spec.doors:
        start = spec.doors[0]
    else:
        start = next(
            ((x, y) for y, row in enumerate(rows) for x, t in enumerate(row) if t in WALKABLE),
            None,
        )
        if start is None:
            return min_open <= 0
    region = _reachable(rows, start)
    if any(door not in region for door in spec.doors):
        return False
    open_interior = sum(1 for (x, y) in region if not spec.is_perimeter(x, y))
    return open_interior >= min_open * interior


def generate_room(
    spec: RoomSpec,
    rng: RandomSource,
    tileset: TileSet = DEFAULT_TILESET,
    bias: Optional[Mapping[str, float]] = None,
    attempts: int = 10,
    min_open: float = 0.35,
) -> Room:
    """Generate a room interior satisfying the spec.

    The perimeter is walls except for doors, the cell inside each door is
    forced to floor, and every door must be mutually reachable. At least
    ``min_open`` of the interior has to be reachable walkable space. Failed
    attempts are retried with fresh draws from ``rng``; the sequence of draws
    stays deterministic for a seeded generator.
    """
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    if spec.doors and DOOR not in tileset.adjacency:
        raise ValueError("tileset has no door tile but the room spec has doors")

    weights = _biased_weights(tileset, bias)
    doors = set(spec.doors)
    fixed: Dict[Coord, str] = {}
    for y in range(spec.height):
        for x in range(spec.width):
            if spec.is_perimeter(x, y):
                fixed[(x, y)] = DOOR if (x, y) in doors else WALL

    last_error: Optional[Exception] = None
    for _ in range(attempts):
        wave = WaveFunction(spec.width, spec.height, tileset, weights)
        try:
            wave.fix(fixed)
            for door in spec.doors:
                wave.restrict(spec.inward(door), [FLOOR])
            rows = wave.solve(rng)
        except WFCContradiction as exc:
            last_error = exc
            continue
        if _acceptable(spec, rows, min_open):
            return Room(spec.width, spec.height, tuple(rows))

    detail = f": {last_error}" if last_error else ""
    raise RoomGenerationError(f"no valid room after {attempts} attempts{detail}")
