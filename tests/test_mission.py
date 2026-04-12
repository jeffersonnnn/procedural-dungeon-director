import random

import pytest

from dungeon_director.mission import (
    MissionGrammar,
    MissionGraph,
    NodeKind,
    is_solvable,
    solve,
)


def _generate(seed: int, **kwargs) -> MissionGraph:
    return MissionGrammar(**kwargs).generate(random.Random(seed))


def test_generation_is_deterministic_for_seed():
    assert _generate(42).to_dict() == _generate(42).to_dict()


def test_different_seeds_produce_different_missions():
    dicts = {repr(_generate(seed).to_dict()) for seed in range(10)}
    assert len(dicts) > 1


@pytest.mark.parametrize("seed", range(50))
def test_generated_missions_are_solvable(seed):
    graph = _generate(seed)
    assert is_solvable(graph)
    assert not graph.nodes_of_kind(NodeKind.TASK)


@pytest.mark.parametrize("seed", range(20))
def test_every_lock_has_exactly_one_matching_key(seed):
    graph = _generate(seed)
    key_ids = [graph.nodes[k].key_id for k in graph.nodes_of_kind(NodeKind.KEY)]
    lock_ids = [graph.nodes[l].key_id for l in graph.nodes_of_kind(NodeKind.LOCK)]
    assert sorted(key_ids) == sorted(lock_ids)
    assert len(set(key_ids)) == len(key_ids)


@pytest.mark.parametrize("seed", range(20))
def test_keys_are_reached_before_their_locks(seed):
    graph = _generate(seed)
    order = solve(graph)
    assert order is not None
    position = {node: i for i, node in enumerate(order)}
    for lock in graph.nodes_of_kind(NodeKind.LOCK):
        key_id = graph.nodes[lock].key_id
        key = next(k for k in graph.nodes_of_kind(NodeKind.KEY) if graph.nodes[k].key_id == key_id)
        assert position[key] < position[lock]


def test_max_locks_is_respected():
    for seed in range(20):
        graph = _generate(seed, target_size=80, max_locks=2)
        assert len(graph.nodes_of_kind(NodeKind.LOCK)) <= 2


def test_critical_path_runs_from_start_to_goal_through_boss():
    graph = _generate(7)
    path = graph.critical_path()
    assert path[0] == graph.start
    assert path[-1] == graph.goal
    assert graph.nodes[path[-2]].kind is NodeKind.BOSS


def test_solver_detects_key_behind_its_own_lock():
    graph = MissionGraph()
    start = graph.add_node(NodeKind.START)
    key_id = graph.new_key_id()
    lock = graph.add_node(NodeKind.LOCK, key_id)
    key = graph.add_node(NodeKind.KEY, key_id)
    goal = graph.add_node(NodeKind.GOAL)
    graph.connect(start, lock)
    graph.connect(lock, key)
    graph.connect(key, goal)
    graph.start, graph.goal = start, goal
    assert solve(graph) is None


def test_depths_increase_along_critical_path():
    graph = _generate(3)
    depths = [graph.nodes[n].depth for n in graph.critical_path()]
    assert depths == sorted(depths)
    assert depths[0] == 0
