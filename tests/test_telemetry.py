import pytest

from dungeon_director.telemetry import (
    EventKind,
    StressWeights,
    TelemetryEvent,
    TelemetryRecorder,
)


def ev(tick, kind, value=1.0):
    return TelemetryEvent(tick=tick, kind=kind, value=value)


def test_idle_player_has_no_stress():
    rec = TelemetryRecorder()
    snap = rec.snapshot(tick=100)
    assert snap.composite == 0.0
    assert snap.smoothed == 0.0


def test_damage_raises_health_pressure_and_heal_offsets():
    rec = TelemetryRecorder(max_health=100)
    rec.record(ev(1, EventKind.DAMAGE_TAKEN, 40))
    hurt = rec.snapshot(tick=2).health_pressure
    rec.record(ev(3, EventKind.HEALED, 40))
    healed = rec.snapshot(tick=4).health_pressure
    assert hurt == pytest.approx(0.4)
    assert healed == pytest.approx(0.0)


def test_low_health_persists_after_window_expires():
    rec = TelemetryRecorder(max_health=100, window_ticks=10)
    rec.record(ev(1, EventKind.DAMAGE_TAKEN, 90))
    snap = rec.snapshot(tick=50)
    assert snap.health_pressure == pytest.approx(0.81)
    assert snap.combat_intensity == 0.0


def test_retreat_only_counts_engaged_moves():
    rec = TelemetryRecorder(engagement_ticks=5)
    rec.record(ev(1, EventKind.MOVED, 1.0))  # not engaged, ignored
    rec.record(ev(2, EventKind.ENEMY_SIGHTED))
    rec.record(ev(3, EventKind.MOVED, 1.0))  # retreat
    rec.record(ev(4, EventKind.MOVED, -1.0))  # advance
    rec.record(ev(5, EventKind.MOVED, 1.0))  # retreat
    rec.record(ev(20, EventKind.MOVED, 1.0))  # engagement expired
    assert rec.snapshot().retreat_rate == pytest.approx(2 / 3)


def test_hoarding_scales_with_injury():
    healthy = TelemetryRecorder()
    injured = TelemetryRecorder()
    for rec in (healthy, injured):
        rec.record_many(ev(t, EventKind.ITEM_PICKED) for t in range(1, 5))
    injured.set_health(10)
    assert healthy.snapshot().hoarding == pytest.approx(0.5)
    assert injured.snapshot().hoarding > healthy.snapshot().hoarding


def test_smoothing_moves_toward_composite():
    rec = TelemetryRecorder(smoothing=0.5)
    rec.record(ev(1, EventKind.DAMAGE_TAKEN, 100))
    first = rec.snapshot()
    second = rec.snapshot()
    assert first.smoothed == pytest.approx(first.composite * 0.5)
    assert first.smoothed < second.smoothed <= second.composite


def test_events_must_be_ordered():
    rec = TelemetryRecorder()
    rec.record(ev(10, EventKind.KILL))
    with pytest.raises(ValueError):
        rec.record(ev(5, EventKind.KILL))


def test_invalid_configuration_rejected():
    with pytest.raises(ValueError):
        TelemetryRecorder(max_health=0)
    with pytest.raises(ValueError):
        TelemetryRecorder(smoothing=0.0)
    with pytest.raises(ValueError):
        TelemetryRecorder(weights=StressWeights(0, 0, 0, 0))


def test_reset_clears_state():
    rec = TelemetryRecorder()
    rec.record(ev(1, EventKind.DAMAGE_TAKEN, 50))
    rec.snapshot()
    rec.reset()
    assert rec.current_health == rec.max_health
    assert rec.snapshot(tick=0).composite == 0.0
