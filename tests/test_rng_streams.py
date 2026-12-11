import os
import subprocess
import sys
from pathlib import Path

import pytest

from dungeon_director.rng import RNG, derive_seed, normalize_seed

PROJECT_ROOT = Path(__file__).resolve().parent.parent

SCRIPT = (
    "from dungeon_director.rng import RNG; "
    "r = RNG(1234); "
    "print([r.stream('loot').stream('chest').randint(0, 10**9) for _ in range(5)], "
    "r.stream('spawns').random())"
)


def _expected_output() -> str:
    r = RNG(1234)
    loot = [r.stream("loot").stream("chest").randint(0, 10**9) for _ in range(5)]
    spawn = r.stream("spawns").random()
    return f"{loot} {spawn}"


def _run_with_hashseed(hashseed: str) -> str:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = hashseed
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(PROJECT_ROOT) + (os.pathsep + existing if existing else "")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_streams_are_stable_across_processes():
    expected = _expected_output()
    outputs = {_run_with_hashseed(seed) for seed in ("0", "1", "12345")}
    assert outputs == {expected}


def test_derive_seed_is_pure():
    assert derive_seed(42, "layout") == derive_seed(42, "layout")
    assert derive_seed(42, "layout") != derive_seed(43, "layout")
    assert derive_seed(42, "layout") != derive_seed(42, "loot")


def test_derive_seed_rejects_bad_names():
    with pytest.raises(TypeError):
        derive_seed(1, 5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        derive_seed(1, "")


def test_negative_seeds_are_normalized():
    assert normalize_seed(-1) == (1 << 64) - 1
    assert RNG(-1).stream("a").random() == RNG((1 << 64) - 1).stream("a").random()


def test_bool_seed_rejected():
    with pytest.raises(TypeError):
        RNG(True)  # type: ignore[arg-type]


def test_streams_independent_of_sibling_draw_order():
    a = RNG(7)
    b = RNG(7)
    for _ in range(100):
        a.stream("spawns").random()
    assert a.stream("loot").random() == b.stream("loot").random()


def test_fork_starts_fresh_but_matches_stream_seed():
    root = RNG(99)
    first = root.stream("narrative").random()
    root.stream("narrative").random()
    assert root.fork("narrative").random() == first
    assert root.fork("narrative").seed == root.stream("narrative").seed


def test_snapshot_roundtrip_includes_substreams():
    root = RNG(2024)
    root.stream("wfc").random()
    snap = root.getstate()
    expected = (root.random(), root.stream("wfc").random())

    restored = RNG(2024)
    restored.setstate(snap)
    assert (restored.random(), restored.stream("wfc").random()) == expected


def test_snapshot_seed_mismatch_rejected():
    with pytest.raises(ValueError):
        RNG(2).setstate(RNG(1).getstate())


def test_weighted_choice_never_returns_zero_weight_item():
    rng = RNG(5)
    for _ in range(2000):
        assert rng.weighted_choice(["a", "b", "c"], [1.0, 2.0, 0.0]) != "c"


def test_weighted_choice_validates_inputs():
    rng = RNG(5)
    with pytest.raises(ValueError):
        rng.weighted_choice(["a"], [1.0, 2.0])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a", "b"], [0.0, 0.0])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a", "b"], [1.0, -1.0])
