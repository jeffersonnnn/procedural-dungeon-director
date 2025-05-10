"""procedural-dungeon-director: an adaptive roguelike engine.

The package is organised around a small set of core modules:

- ``ecs``: data-oriented entity-component-system storage.
- ``director``: the tension-curve AI director.
- ``rng``: deterministic, forkable random streams for replayable runs.
- ``layout``: chunked dungeon layout model that supports lazy regeneration.
"""

from . import director, ecs, layout, rng
from .layout import ChunkCoord, DungeonLayout, Tile
from .rng import RNGStream

__version__ = "0.1.0"

__all__ = [
    "ChunkCoord",
    "DungeonLayout",
    "RNGStream",
    "Tile",
    "__version__",
    "director",
    "ecs",
    "layout",
    "rng",
]
