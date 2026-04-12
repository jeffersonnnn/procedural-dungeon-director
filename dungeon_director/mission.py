"""Graph-grammar mission structures.

A mission is an abstract directed graph describing *what* the player must do
(find a key, open a lock, defeat the boss) independently of *where* it
happens. The spatial layout and WFC room interiors are later fitted onto this
graph.

Generation starts from the axiom ``START -> TASK -> BOSS -> GOAL`` and
repeatedly rewrites non-terminal ``TASK`` nodes with grammar rules. The
lock-and-key rule always places the key on a side branch that is reachable
*before* the corresponding lock, so every generated mission is solvable by
construction. :func:`solve` verifies this independently and is also used by
the director when it regenerates unexplored parts of a mission.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Iterator


class MissionError(RuntimeError):
    """Raised when a mission graph cannot be generated or is unsolvable."""


class NodeKind(str, Enum):
    START = "start"
    GOAL = "goal"
    TASK = "task"  # non-terminal, rewritten by grammar rules
    ROOM = "room"
    KEY = "key"
    LOCK = "lock"
    TREASURE = "treasure"
    BOSS = "boss"


@dataclass
class MissionNode:
    id: int
    kind: NodeKind
    key_id: int | None = None
    depth: int = 0


class MissionGraph:
    """Directed graph of mission nodes with stable, insertion-ordered ids."""

    def __init__(self) -> None:
        self.nodes: dict[int, MissionNode] = {}
        self._succ: dict[int, list[int]] = {}
        self._pred: dict[int, list[int]] = {}
        self._next_id = 0
        self._next_key = 0
        self.start: int | None = None
        self.goal: int | None = None

    def __len__(self) -> int:
        return len(self.nodes)

    def __iter__(self) -> Iterator[MissionNode]:
        return iter(self.nodes.values())

    def add_node(self, kind: NodeKind, key_id: int | None = None) -> int:
        node_id = self._next_id
        self._next_id += 1
        self.nodes[node_id] = MissionNode(node_id, kind, key_id)
        self._succ[node_id] = []
        self._pred[node_id] = []
        return node_id

    def new_key_id(self) -> int:
        key_id = self._next_key
        self._next_key += 1
        return key_id

    def connect(self, a: int, b: int) -> None:
        if b not in self._succ[a]:
            self._succ[a].append(b)
            self._pred[b].append(a)

    def disconnect(self, a: int, b: int) -> None:
        if b in self._succ[a]:
            self._succ[a].remove(b)
            self._pred[b].remove(a)

    def successors(self, node: int) -> tuple[int, ...]:
        return tuple(self._succ[node])

    def predecessors(self, node: int) -> tuple[int, ...]:
        return tuple(self._pred[node])

    def remove_node(self, node: int) -> None:
        for s in list(self._succ[node]):
            self.disconnect(node, s)
        for p in list(self._pred[node]):
            self.disconnect(p, node)
        del self._succ[node]
        del self._pred[node]
        del self.nodes[node]

    def splice(self, node: int, entry: int, exit_: int) -> None:
        """Replace ``node`` with a subgraph bounded by ``entry`` and ``exit_``."""
        preds = list(self._pred[node])
        succs = list(self._succ[node])
        self.remove_node(node)
        for p in preds:
            self.connect(p, entry)
        for s in succs:
            self.connect(exit_, s)

    def nodes_of_kind(self, kind: NodeKind) -> list[int]:
        return sorted(n.id for n in self.nodes.values() if n.kind is kind)

    def assign_depths(self) -> None:
        """Annotate nodes with their BFS distance from the start node."""
        if self.start is None:
            return
        seen = {self.start}
        self.nodes[self.start].depth = 0
        queue: deque[int] = deque([self.start])
        while queue:
            current = queue.popleft()
            for s in self._succ[current]:
                if s not in seen:
                    seen.add(s)
                    self.nodes[s].depth = self.nodes[current].depth + 1
                    queue.append(s)

    def critical_path(self) -> list[int]:
        """Shortest node path from start to goal, ignoring lock state."""
        if self.start is None or self.goal is None:
            return []
        parents: dict[int, int | None] = {self.start: None}
        queue: deque[int] = deque([self.start])
        while queue:
            current = queue.popleft()
            if current == self.goal:
                break
            for s in self._succ[current]:
                if s not in parents:
                    parents[s] = current
                    queue.append(s)
        if self.goal not in parents:
            return []
        path: list[int] = []
        cursor: int | None = self.goal
        while cursor is not None:
            path.append(cursor)
            cursor = parents[cursor]
        return list(reversed(path))

    def to_dict(self) -> dict:
        return {
            "start": self.start,
            "goal": self.goal,
            "nodes": [
                {"id": n.id, "kind": n.kind.value, "key_id": n.key_id, "depth": n.depth}
                for n in sorted(self.nodes.values(), key=lambda n: n.id)
            ],
            "edges": [[a, b] for a in sorted(self._succ) for b in self._succ[a]],
        }


RuleFn = Callable[[MissionGraph, int, random.Random], None]


@dataclass(frozen=True)
class MissionRule:
    name: str
    apply: RuleFn
    weight: float
    adds_lock: bool = False


def rule_chain(graph: MissionGraph, task: int, rng: random.Random) -> None:
    """TASK -> TASK -> TASK"""
    first = graph.add_node(NodeKind.TASK)
    second = graph.add_node(NodeKind.TASK)
    graph.connect(first, second)
    graph.splice(task, first, second)


def rule_lock_and_key(graph: MissionGraph, task: int, rng: random.Random) -> None:
    """TASK -> hub{ branch TASK -> KEY ; LOCK -> TASK }

    The key hangs off a branch of the hub, so it is always reachable before
    the lock that guards the rest of the mission.
    """
    key_id = graph.new_key_id()
    hub = graph.add_node(NodeKind.ROOM)
    branch = graph.add_node(NodeKind.TASK)
    key = graph.add_node(NodeKind.KEY, key_id)
    lock = graph.add_node(NodeKind.LOCK, key_id)
    after = graph.add_node(NodeKind.TASK)
    graph.connect(hub, branch)
    graph.connect(branch, key)
    graph.connect(hub, lock)
    graph.connect(lock, after)
    graph.splice(task, hub, after)


def rule_side_treasure(graph: MissionGraph, task: int, rng: random.Random) -> None:
    """TASK -> ROOM (+ dead-end TREASURE)"""
    room = graph.add_node(NodeKind.ROOM)
    treasure = graph.add_node(NodeKind.TREASURE)
    graph.connect(room, treasure)
    graph.splice(task, room, room)


def rule_terminal(graph: MissionGraph, task: int, rng: random.Random) -> None:
    """TASK -> ROOM"""
    room = graph.add_node(NodeKind.ROOM)
    graph.splice(task, room, room)


DEFAULT_RULES: tuple[MissionRule, ...] = (
    MissionRule("chain", rule_chain, 3.0),
    MissionRule("lock_and_key", rule_lock_and_key, 2.0, adds_lock=True),
    MissionRule("side_treasure", rule_side_treasure, 1.0),
    MissionRule("terminal", rule_terminal, 0.5),
)


def solve(graph: MissionGraph) -> list[int] | None:
    """Simulate a player exploring the mission and collecting keys.

    Returns the order in which nodes become reachable, or ``None`` if the
    goal can never be reached.
    """
    if graph.start is None or graph.goal is None:
        return None
    keys: set[int] = set()
    visited = {graph.start}
    order = [graph.start]
    changed = True
    while changed:
        changed = False
        for current in list(order):
            for s in graph.successors(current):
                if s in visited:
                    continue
                node = graph.nodes[s]
                if node.kind is NodeKind.LOCK and node.key_id not in keys:
                    continue
                visited.add(s)
                order.append(s)
                changed = True
                if node.kind is NodeKind.KEY and node.key_id is not None:
                    keys.add(node.key_id)
    return order if graph.goal in visited else None


def is_solvable(graph: MissionGraph) -> bool:
    return solve(graph) is not None


class MissionGrammar:
    """Rewrites the mission axiom into a full lock-and-key mission graph."""

    def __init__(
        self,
        rules: tuple[MissionRule, ...] = DEFAULT_RULES,
        target_size: int = 24,
        max_locks: int = 3,
        max_rewrites: int = 256,
    ) -> None:
        if not rules:
            raise ValueError("at least one rule is required")
        self.rules = rules
        self.target_size = target_size
        self.max_locks = max_locks
        self.max_rewrites = max_rewrites

    def _pick_rule(self, graph: MissionGraph, rng: random.Random) -> MissionRule:
        locks = len(graph.nodes_of_kind(NodeKind.LOCK))
        candidates = [
            r for r in self.rules if r.weight > 0 and not (r.adds_lock and locks >= self.max_locks)
        ]
        if not candidates:
            return MissionRule("terminal", rule_terminal, 1.0)
        total = sum(r.weight for r in candidates)
        roll = rng.random() * total
        for rule in candidates:
            roll -= rule.weight
            if roll <= 0:
                return rule
        return candidates[-1]

    def generate(self, rng: random.Random) -> MissionGraph:
        graph = MissionGraph()
        start = graph.add_node(NodeKind.START)
        task = graph.add_node(NodeKind.TASK)
        boss = graph.add_node(NodeKind.BOSS)
        goal = graph.add_node(NodeKind.GOAL)
        graph.connect(start, task)
        graph.connect(task, boss)
        graph.connect(boss, goal)
        graph.start, graph.goal = start, goal

        for _ in range(self.max_rewrites):
            tasks = graph.nodes_of_kind(NodeKind.TASK)
            if not tasks or len(graph) >= self.target_size:
                break
            node = rng.choice(tasks)
            self._pick_rule(graph, rng).apply(graph, node, rng)

        for leftover in graph.nodes_of_kind(NodeKind.TASK):
            rule_terminal(graph, leftover, rng)

        graph.assign_depths()
        if not is_solvable(graph):
            raise MissionError("generated mission is not solvable")
        return graph
