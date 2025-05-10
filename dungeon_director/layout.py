"""Chunked dungeon layout model.

The dungeon is partitioned into fixed-size square chunks. Chunks the player
has visited are *locked* and never regenerated, preserving continuity. Chunks
that remain unexplored may be invalidated by the director and regenerated
lazily the next time they are requested.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Callable, Iterator, NamedTuple, Optional

from .rng import RNGStream

CHUNK_SIZE = 16


class Tile(IntEnum):
    VOID = 0
    FLOOR = 1
    WALL = 2
    DOOR = 3
    LOCKED_DOOR = 4
    STAIRS_DOWN = 5
    STAIRS_UP = 6


class ChunkCoord(NamedTuple):
    cx: int
    cy: int

    @classmethod
    def from_world(cls, x: int, y: int) -> "ChunkCoord":
        return cls(x // CHUNK_SIZE, y // CHUNK_SIZE)

    def seed_key(self) -> str:
        return f"chunk:{self.cx}:{self.cy}"


@dataclass
class Chunk:
    coord: ChunkCoord
    tiles: list[list[Tile]] = field(
        default_factory=lambda: [[Tile.VOID] * CHUNK_SIZE for _ in range(CHUNK_SIZE)]
    )
    visited: bool = False
    generation: int = 0

    def get(self, lx: int, ly: int) -> Tile:
        return self.tiles[ly][lx]

    def set(self, lx: int, ly: int, tile: Tile) -> None:
        self.tiles[ly][lx] = tile


ChunkGenerator = Callable[[Chunk, RNGStream], None]


def _empty_generator(chunk: Chunk, rng: RNGStream) -> None:
    """Placeholder generator: walls around the edge, floor inside."""
    last = CHUNK_SIZE - 1
    for ly in range(CHUNK_SIZE):
        for lx in range(CHUNK_SIZE):
            edge = lx in (0, last) or ly in (0, last)
            chunk.set(lx, ly, Tile.WALL if edge else Tile.FLOOR)


class DungeonLayout:
    """Lazily materialised grid of chunks with visit tracking."""

    def __init__(self, rng: RNGStream, generator: Optional[ChunkGenerator] = None) -> None:
        self._rng = rng.fork("layout")
        self._generator: ChunkGenerator = generator or _empty_generator
        self._chunks: dict[ChunkCoord, Chunk] = {}
        self._dirty: set[ChunkCoord] = set()

    def set_generator(self, generator: ChunkGenerator) -> None:
        self._generator = generator

    def chunk(self, coord: ChunkCoord) -> Chunk:
        existing = self._chunks.get(coord)
        if existing is not None and coord not in self._dirty:
            return existing
        generation = existing.generation + 1 if existing is not None else 0
        chunk = Chunk(coord=coord, generation=generation)
        stream = self._rng.fresh(f"{coord.seed_key()}:g{generation}")
        self._generator(chunk, stream)
        self._chunks[coord] = chunk
        self._dirty.discard(coord)
        return chunk

    def tile_at(self, x: int, y: int) -> Tile:
        coord = ChunkCoord.from_world(x, y)
        return self.chunk(coord).get(x % CHUNK_SIZE, y % CHUNK_SIZE)

    def mark_visited(self, x: int, y: int) -> None:
        self.chunk(ChunkCoord.from_world(x, y)).visited = True

    def invalidate(self, coord: ChunkCoord) -> bool:
        """Flag an unexplored chunk for regeneration on next access.

        Returns ``False`` if the chunk has been visited and is therefore locked.
        """
        existing = self._chunks.get(coord)
        if existing is not None and existing.visited:
            return False
        if existing is not None:
            self._dirty.add(coord)
        return True

    def loaded_chunks(self) -> Iterator[Chunk]:
        return iter(self._chunks.values())

    def is_visited(self, coord: ChunkCoord) -> bool:
        existing = self._chunks.get(coord)
        return existing is not None and existing.visited
