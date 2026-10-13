import pytest

from dungeon_director.director import (
    Director,
    DirectorPolicy,
    DirectorState,
    Phase,
    archetype_bias,
    decide,
    next_state,
)


class FakeTension:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def current(self) -> float:
        return self.value


class FakeArchetypes:
    def __init__(self, weights):
        self._weights = weights

    def weights(self):
        return self._weights


POLICY = DirectorPolicy(min_peak_time=2.0, relax_duration=3.0)


def test_policy_rejects_inverted_thresholds():
    with pytest.raises(ValueError):
        DirectorPolicy(peak_threshold=0.2, relax_floor=0.5)


def test_policy_rejects_negative_durations():
    with pytest.raises(ValueError):
        DirectorPolicy(relax_duration=-1.0)


def test_build_up_enters_peak_at_threshold():
    state = next_state(DirectorState(), 0.8, 0.1, POLICY)
    assert state == DirectorState(Phase.PEAK, 0.0)


def test_peak_holds_for_min_time_before_relax():
    state = DirectorState(Phase.PEAK, 0.0)
    state = next_state(state, 0.1, 1.0, POLICY)
    assert state.phase is Phase.PEAK
    state = next_state(state, 0.1, 1.5, POLICY)
    assert state.phase is Phase.RELAX


def test_relax_requires_recovery_and_duration():
    state = DirectorState(Phase.RELAX, 0.0)
    state = next_state(state, 0.5, 5.0, POLICY)
    assert state.phase is Phase.RELAX  # duration met but still stressed
    state = next_state(state, 0.1, 0.1, POLICY)
    assert state.phase is Phase.BUILD_UP


def test_next_state_rejects_negative_dt():
    with pytest.raises(ValueError):
        next_state(DirectorState(), 0.0, -0.1, POLICY)


def test_archetype_bias_neutral_without_weights():
    assert archetype_bias({}, POLICY) == (1.0, 1.0)
    assert archetype_bias({"explorer": 0.0}, POLICY) == (1.0, 1.0)


def test_archetype_bias_blends_normalized_weights():
    spawn, loot = archetype_bias({"speedrunner": 1.0, "unknown": 1.0}, POLICY)
    assert spawn == pytest.approx((1.2 + 1.0) / 2)
    assert loot == pytest.approx((0.8 + 1.0) / 2)


def test_relax_phase_stops_spawns_and_boosts_loot():
    decision = decide(DirectorState(Phase.RELAX), 0.2, {}, POLICY)
    assert decision.spawn_density == 0.0
    assert decision.loot_multiplier == pytest.approx(POLICY.relax_loot_factor)
    assert not decision.allow_set_pieces


def test_build_up_spawns_more_when_calm():
    calm = decide(DirectorState(), 0.0, {}, POLICY)
    tense = decide(DirectorState(), 0.6, {}, POLICY)
    assert calm.spawn_density > tense.spawn_density
    assert calm.allow_set_pieces
    assert not tense.allow_set_pieces


def test_spawn_density_is_capped():
    policy = DirectorPolicy(base_spawn_density=10.0, max_spawn_density=2.0)
    decision = decide(DirectorState(), 0.0, {}, policy)
    assert decision.spawn_density == 2.0


def test_director_runs_full_cycle():
    tension = FakeTension(0.1)
    director = Director(tension, FakeArchetypes({"tactician": 1.0}), POLICY)

    assert director.update(0.5).phase is Phase.BUILD_UP
    tension.value = 0.9
    assert director.update(0.5).phase is Phase.PEAK
    tension.value = 0.4
    director.update(2.5)
    assert director.phase is Phase.RELAX
    tension.value = 0.1
    director.update(3.5)
    assert director.phase is Phase.BUILD_UP


def test_director_reset_clears_state():
    director = Director(FakeTension(0.9), policy=POLICY)
    director.update(0.1)
    assert director.phase is Phase.PEAK
    director.reset()
    assert director.state == DirectorState()
    assert director.last_decision is None
