import pytest

from dungeon_director.rng import RNG, DeterministicRNG, derive_seed, make_rng


def draws(rng, n=10):
    return [rng.random() for _ in range(n)]


def test_same_seed_same_sequence():
    assert draws(RNG(42)) == draws(RNG(42))


def test_different_seeds_diverge():
    assert draws(RNG(1)) != draws(RNG(2))


def test_derive_seed_is_stable_and_order_sensitive():
    assert derive_seed(7, "a", "b") == derive_seed(7, "a", "b")
    assert derive_seed(7, "a", "b") != derive_seed(7, "b", "a")
    assert derive_seed(7, "ab") != derive_seed(7, "a", "b")
    assert 0 <= derive_seed(7, "x") < 2**64


def test_stream_is_cached_and_isolated_from_parent():
    root = RNG(99)
    wfc = root.stream("wfc")
    assert root.stream("wfc") is wfc
    expected = draws(RNG(99).stream("wfc"))

    other = RNG(99)
    other.random()  # consuming the parent must not affect the substream
    other.stream("director").random()
    assert draws(other.stream("wfc")) == expected


def test_fork_is_reproducible_and_uncached():
    root = RNG(5)
    a = root.fork("chunk", 3, 4)
    b = root.fork("chunk", 3, 4)
    assert a is not b
    assert draws(a) == draws(b)
    assert a.path == ("chunk", "3", "4")
    assert draws(root.fork("chunk", 4, 3)) != draws(root.fork("chunk", 3, 4))


def test_fork_requires_label():
    with pytest.raises(ValueError):
        RNG(1).fork()


def test_weighted_choice_respects_zero_weights():
    rng = RNG(3)
    for _ in range(200):
        assert rng.weighted_choice(["a", "b", "c"], [0, 1, 0]) == "b"


def test_weighted_choice_validation():
    rng = RNG(3)
    with pytest.raises(ValueError):
        rng.weighted_choice(["a"], [1, 2])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a", "b"], [0, 0])
    with pytest.raises(ValueError):
        rng.weighted_choice(["a", "b"], [-1, 2])
    with pytest.raises(IndexError):
        rng.weighted_choice([], [])


def test_choice_empty_raises():
    with pytest.raises(IndexError):
        RNG(0).choice([])


def test_chance_edges():
    rng = RNG(0)
    assert rng.chance(1.0) is True
    assert rng.chance(0.0) is False


def test_snapshot_restore_includes_substreams():
    root = make_rng(1234)
    root.random()
    root.stream("loot").random()
    snap = root.snapshot()

    expected_root = draws(root)
    expected_loot = draws(root.stream("loot"))

    restored = make_rng(1234)
    restored.restore(snap)
    assert draws(restored) == expected_root
    assert draws(restored.stream("loot")) == expected_loot


def test_restore_rejects_mismatched_seed():
    snap = RNG(1).snapshot()
    with pytest.raises(ValueError):
        RNG(2).restore(snap)


def test_legacy_alias():
    assert DeterministicRNG is RNG
