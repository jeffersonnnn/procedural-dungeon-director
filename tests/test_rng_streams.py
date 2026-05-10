"""Regression tests for cross-process determinism of forked RNG streams."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from dungeon_director.rng import RNG, derive_seed

REPO_ROOT = Path(__file__).resolve().parents[1]

_SNIPPET = (
    "from dungeon_director.rng import RNG;"
    "r = RNG(1234).fork('wfc', ('chunk', 3, -2));"
    "print(r.seed, r.randint(0, 10**9))"
)


def _run_with_hashseed(hashseed: str) -> str:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = hashseed
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [sys.executable, "-c", _SNIPPET],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_fork_is_stable_across_hash_seeds():
    outputs = {_run_with_hashseed(s) for s in ("0", "1", "4242")}
    assert len(outputs) == 1


def test_fork_does_not_depend_on_parent_draws():
    a = RNG(99)
    b = RNG(99)
    for _ in range(50):
        b.random()
    assert a.fork("loot").random() == b.fork("loot").random()


def test_label_boundaries_do_not_collide():
    assert derive_seed(7, "a", "bc") != derive_seed(7, "ab", "c")
    assert derive_seed(7, 1) != derive_seed(7, "1")
    assert derive_seed(7, True) != derive_seed(7, 1)


def test_nested_fork_path_is_recorded():
    child = RNG(5).fork("director").fork("spawns", 2)
    assert child.path == ("director", "spawns", 2)


def test_unsupported_label_type_rejected():
    with pytest.raises(TypeError):
        RNG(1).fork(1.5)


def test_choice_rejects_empty():
    with pytest.raises(IndexError):
        RNG(1).choice([])


def test_weighted_choice_rejects_all_zero_weights():
    with pytest.raises(ValueError):
        RNG(1).weighted_choice(["a", "b"], [0.0, 0.0])


def test_weighted_choice_never_picks_zero_weight():
    rng = RNG(3)
    picks = {rng.weighted_choice(["a", "b", "c"], [0.0, 1.0, 0.0]) for _ in range(200)}
    assert picks == {"b"}
