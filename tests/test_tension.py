import pytest

from dungeon_director.director import Director, DirectorConfig
from dungeon_director.tension import (
    PacingPhase,
    StressSignals,
    StressWeights,
    TensionCurve,
)


def test_stress_score_is_clamped():
    weights = StressWeights()
    heavy = StressSignals(health_delta=-1.0, retreats=10, hoard_ratio=1.0)
    assert weights.score(heavy) == 1.0
    assert weights.score(StressSignals()) == 0.0


def test_healing_does_not_add_stress():
    weights = StressWeights()
    assert weights.score(StressSignals(health_delta=0.5)) == 0.0


def test_invalid_signals_rejected():
    with pytest.raises(ValueError):
        StressSignals(retreats=-1)
    with pytest.raises(ValueError):
        StressSignals(hoard_ratio=1.5)


def test_curve_rises_faster_than_it_decays():
    curve = TensionCurve(attack=0.5, decay=0.1)
    up = curve.update(StressSignals(health_delta=-0.5))
    down_curve = TensionCurve(attack=0.5, decay=0.1)
    down_curve._value = up  # start from the same point
    down = down_curve.update(StressSignals())
    assert up > 0.0
    assert up - 0.0 > up - down


def test_phase_cycle_build_peak_relax_build():
    curve = TensionCurve(peak_duration=2, relax_duration=2, relax_floor=0.3)
    stress = StressSignals(health_delta=-1.0)
    while curve.phase is PacingPhase.BUILD_UP:
        curve.update(stress)
    assert curve.phase is PacingPhase.PEAK
    curve.update(stress)
    curve.update(stress)
    assert curve.phase is PacingPhase.RELAX
    for _ in range(100):
        curve.update(StressSignals())
        if curve.phase is PacingPhase.BUILD_UP:
            break
    assert curve.phase is PacingPhase.BUILD_UP
    assert curve.value <= 0.3


def test_director_relax_phase_reduces_spawns_and_boosts_loot():
    director = Director(DirectorConfig(peak_duration=1))
    stress = StressSignals(health_delta=-1.0)
    decision = director.observe(stress)
    while decision.phase is not PacingPhase.RELAX:
        decision = director.observe(stress)
    cfg = director.config
    assert decision.spawn_density == cfg.min_spawn_density
    assert decision.loot_multiplier > cfg.base_loot_multiplier


def test_director_is_deterministic_and_resettable():
    seq = [StressSignals(health_delta=-0.2 * (i % 3), retreats=i % 2) for i in range(20)]
    a, b = Director(), Director()
    out_a = [a.observe(s) for s in seq]
    out_b = [b.observe(s) for s in seq]
    assert out_a == out_b
    a.reset()
    assert a.history == ()
    assert a.tension == 0.0
    assert [a.observe(s) for s in seq] == out_a


def test_config_from_mapping_ignores_unknown_keys():
    cfg = DirectorConfig.from_mapping({"attack": 0.3, "bogus": 1})
    assert cfg.attack == 0.3
