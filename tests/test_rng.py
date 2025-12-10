import os
import subprocess
import sys
from pathlib import Path

import pytest

from dungeon_director.rng import RNG, derive_seed

REPO_ROOT = Path(__file__).resolve().parents[1]

_SNIPPET = (
    "from dungeon_director.rng import RNG;"
    "r = RNG(1234).fork('layout').fork('room-7');"
    "print(r.seed, [r.randint(0, 999) for _ in range(5)])"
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


def test_forked_streams_stable_across_processes():
    outputs = {_run_with_hashseed(seed) for seed in ("0", "1", "4242")}
    assert len(outputs) == 1


def test_derive_seed_is_deterministic_and_name_sensitive():
    assert derive_seed(99, "spawns") == derive_seed(99, "spawns")
    assert derive_seed(99, "spawns") != derive_seed(99, "loot")
    assert derive_seed(99, "spawns") != derive_seed(100, "spawns")


def test_derive_seed_rejects_non_string_names():
    with pytest.raises(TypeError):
        derive_seed(1, 5)  # type: ignore[arg-type]


def test_fork_does_not_advance_parent():
    a = RNG(7)
    b = RNG(7)
    a.fork("narrative")
    assert [a.random() for _ in range(3)] == [b.random() for _ in range(3)]


def test_fork_returns_cached_child():
    root = RNG(7)
    assert root.fork("director") is root.fork("director")


def test_weighted_choice_validation():
    rng = RNG(3)
    with pytest.raises(ValueError):
        rng.weighted_choice(["a", "b"], [0, 0])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a", "b"], [1])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a"], [-1])
    with pytest.raises(IndexError):
        rng.weighted_choice([], [])


def test_weighted_choice_skips_zero_weight_items():
    rng = RNG(11)
    picks = {rng.weighted_choice(["never", "always"], [0.0, 1.0]) for _ in range(200)}
    assert picks == {"always"}


def test_state_roundtrip():
    rng = RNG(55)
    state = rng.getstate()
    first = [rng.randint(0, 100) for _ in range(10)]
    rng.setstate(state)
    assert [rng.randint(0, 100) for _ in range(10)] == first
