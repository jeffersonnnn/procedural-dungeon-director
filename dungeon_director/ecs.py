"""Data-oriented entity-component-system with archetype storage.

Entities that share the same set of component types are stored together in an
``Archetype``, which keeps one column (list) per component type. Queries iterate
matching archetypes column-wise, which keeps hot loops cache-friendly and simple.

The ``World`` owns a seeded RNG and a fixed system order. Identical seeds and
inputs therefore always produce identical simulations, which makes replays and
bug reproduction possible. ``World.state_hash`` gives a cheap way to verify this.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

Entity = int
System = Callable[["World", float], None]
Signature = frozenset


class Archetype:
    """Column storage for all entities sharing an identical component signature."""

    __slots__ = ("signature", "columns", "entities")

    def __init__(self, signature: Signature) -> None:
        self.signature: Signature = signature
        self.columns: Dict[type, List[Any]] = {t: [] for t in signature}
        self.entities: List[Entity] = []

    def __len__(self) -> int:
        return len(self.entities)

    def append(self, entity: Entity, components: Dict[type, Any]) -> int:
        """Store an entity's components and return its row index."""
        for ctype, column in self.columns.items():
            column.append(components[ctype])
        self.entities.append(entity)
        return len(self.entities) - 1

    def swap_remove(self, row: int) -> Tuple[Dict[type, Any], Optional[Entity]]:
        """Remove a row in O(1) by swapping the last row into its slot.

        Returns the removed components and the entity that was moved into
        ``row``. The entity is ``None`` when the removed row was the last one.
        """
        last = len(self.entities) - 1
        removed: Dict[type, Any] = {}
        for ctype, column in self.columns.items():
            removed[ctype] = column[row]
            column[row] = column[last]
            column.pop()
        moved = self.entities[last]
        self.entities[row] = moved
        self.entities.pop()
        return removed, (moved if row != last else None)


class World:
    """Container for entities, archetypes, and an ordered, deterministic system loop."""

    def __init__(self, seed: int = 0) -> None:
        self.seed = seed
        self.rng = random.Random(seed)
        self.tick = 0
        self._next_id: Entity = 1
        self._archetypes: Dict[Signature, Archetype] = {}
        self._locations: Dict[Entity, Tuple[Archetype, int]] = {}
        self._systems: List[Tuple[str, System]] = []

    # ------------------------------------------------------------------ entities
    def spawn(self, *components: Any) -> Entity:
        """Create an entity from component instances (at most one per type)."""
        comps = {type(c): c for c in components}
        if len(comps) != len(components):
            raise ValueError("An entity may hold at most one component of each type")
        entity = self._next_id
        self._next_id += 1
        self._place(entity, comps)
        return entity

    def despawn(self, entity: Entity) -> None:
        self._detach(entity)

    def alive(self, entity: Entity) -> bool:
        return entity in self._locations

    def add_component(self, entity: Entity, component: Any) -> None:
        """Attach or replace a component. The entity migrates to a new archetype."""
        comps = self._detach(entity)
        comps[type(component)] = component
        self._place(entity, comps)

    def remove_component(self, entity: Entity, ctype: type) -> None:
        comps = self._detach(entity)
        comps.pop(ctype, None)
        self._place(entity, comps)

    def get(self, entity: Entity, ctype: type) -> Any:
        """Return the entity's component of ``ctype``, or ``None`` if absent."""
        archetype, row = self._locations[entity]
        column = archetype.columns.get(ctype)
        return None if column is None else column[row]

    def has(self, entity: Entity, ctype: type) -> bool:
        archetype, _ = self._locations[entity]
        return ctype in archetype.signature

    @property
    def entity_count(self) -> int:
        return len(self._locations)

    # ------------------------------------------------------------------- queries
    def query(self, *ctypes: type) -> Iterator[Tuple[Any, ...]]:
        """Yield ``(entity, comp1, comp2, ...)`` for every entity owning all ``ctypes``.

        Each matching archetype is snapshotted before iteration. Systems may
        therefore spawn, despawn, or restructure entities while iterating.
        Entities despawned mid-iteration are skipped.
        """
        required = frozenset(ctypes)
        for archetype in list(self._archetypes.values()):
            if not required <= archetype.signature or not archetype.entities:
                continue
            entities = list(archetype.entities)
            columns = [list(archetype.columns[t]) for t in ctypes]
            for row, entity in enumerate(entities):
                if entity in self._locations:
                    yield (entity, *(col[row] for col in columns))

    # ------------------------------------------------------------------- systems
    def add_system(self, system: System, name: Optional[str] = None) -> None:
        """Register a system. Systems always run in registration order."""
        self._systems.append((name or system.__name__, system))

    def step(self, dt: float = 1.0) -> None:
        for _, system in self._systems:
            system(self, dt)
        self.tick += 1

    def run(self, ticks: int, dt: float = 1.0) -> None:
        for _ in range(ticks):
            self.step(dt)

    def state_hash(self) -> str:
        """Return a stable digest of all entity state, for replay verification.

        Components should have deterministic ``repr`` output (dataclasses do).
        """
        digest = hashlib.sha256()
        digest.update(f"tick={self.tick}".encode())
        for entity in sorted(self._locations):
            archetype, row = self._locations[entity]
            parts = sorted(
                f"{t.__qualname__}={archetype.columns[t][row]!r}" for t in archetype.signature
            )
            digest.update(f"{entity}:{'|'.join(parts)};".encode())
        return digest.hexdigest()

    # ------------------------------------------------------------------ internal
    def _archetype(self, signature: Signature) -> Archetype:
        archetype = self._archetypes.get(signature)
        if archetype is None:
            archetype = Archetype(signature)
            self._archetypes[signature] = archetype
        return archetype

    def _place(self, entity: Entity, comps: Dict[type, Any]) -> None:
        archetype = self._archetype(frozenset(comps))
        row = archetype.append(entity, comps)
        self._locations[entity] = (archetype, row)

    def _detach(self, entity: Entity) -> Dict[type, Any]:
        if entity not in self._locations:
            raise KeyError(f"Entity {entity} does not exist")
        archetype, row = self._locations.pop(entity)
        comps, moved = archetype.swap_remove(row)
        if moved is not None:
            self._locations[moved] = (archetype, row)
        return comps
