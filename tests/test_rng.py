import os
import subprocess
import sys

import pytest

from dungeon_director.rng import RNG, derive_seed


def test_same_seed_same_sequence():
    a, b = RNG(1234), RNG(1234)
    assert [a.randint(0, 1000) for _ in range(50)] == [b.randint(0, 1000) for _ in range(50)]


def test_fork_is_pure_and_does_not_consume_parent():
    root = RNG(42)
    before = root.getstate()
    child_a = root.fork("layout")
    child_b = root.fork("layout")
    assert root.getstate() == before
    assert child_a.seed == child_b.seed
    assert root.fork("layout").seed != root.fork("spawns").seed


def test_derive_seed_handles_negative_parent():
    assert 0 <= derive_seed(-1, "x") < 2**64


def test_derive_seed_rejects_non_string_label():
    with pytest.raises(TypeError):
        derive_seed(1, 7)  # type: ignore[arg-type]


_SNIPPET = (
    "from dungeon_director.rng import RNG;"
    "r = RNG(99).fork('wfc').fork('room-3');"
    "print(r.seed, r.randint(0, 10**9))"
)


def _run_with_hashseed(hashseed: str) -> str:
    env = dict(os.environ, PYTHONHASHSEED=hashseed)
    result = subprocess.run(
        [sys.executable, "-c", _SNIPPET],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return result.stdout.strip()


def test_fork_stable_across_hash_randomization():
    assert _run_with_hashseed("0") == _run_with_hashseed("12345")


def test_weighted_choice_skips_zero_weights():
    rng = RNG(7)
    picks = {rng.weighted_choice(["a", "b", "c"], [0, 1, 0]) for _ in range(200)}
    assert picks == {"b"}


def test_weighted_choice_never_returns_zero_weight_tail():
    class MaxRoll(RNG):
        def random(self):  # pragma: no cover - exercised via override
            return 1.0

    rng = RNG(3)
    rng._rand.random = lambda: 0.9999999999999999
    assert rng.weighted_choice(["a", "b", "c"], [0.1, 0.2, 0.0]) == "b"


def test_weighted_choice_validation():
    rng = RNG(0)
    with pytest.raises(ValueError):
        rng.weighted_choice(["a"], [0])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a", "b"], [1])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a"], [-1])


def test_choice_empty_raises():
    with pytest.raises(IndexError):
        RNG(0).choice([])
