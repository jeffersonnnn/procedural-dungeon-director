import pytest

from dungeon_director.telemetry import (
    EventKind,
    StressSignals,
    TelemetryTracker,
)


def test_empty_tracker_returns_zero_signals():
    tracker = TelemetryTracker()
    signals = tracker.signals()
    assert signals == StressSignals()


def test_invalid_construction():
    with pytest.raises(ValueError):
        TelemetryTracker(window_ticks=0)
    with pytest.raises(ValueError):
        TelemetryTracker(max_health=0)


def test_early_game_rate_uses_elapsed_ticks():
    tracker = TelemetryTracker(window_ticks=600, max_health=100)
    tracker.record(EventKind.DAMAGE_TAKEN, tick=0, value=10)
    tracker.advance(19)
    signals = tracker.signals()
    assert signals.sample_ticks == 20
    assert signals.health_delta_rate == pytest.approx(0.1)


def test_healing_produces_negative_rate():
    tracker = TelemetryTracker(window_ticks=600, max_health=100)
    tracker.record(EventKind.DAMAGE_TAKEN, tick=0, value=5)
    tracker.record(EventKind.HEALED, tick=19, value=25)
    assert tracker.signals().health_delta_rate == pytest.approx(-0.2)


def test_window_boundary_is_inclusive():
    tracker = TelemetryTracker(window_ticks=10)
    tracker.record(EventKind.RETREAT, tick=0)
    tracker.advance(9)
    assert len(tracker) == 1
    assert tracker.signals().retreat_frequency == pytest.approx(1.0)

    tracker.advance(10)
    assert len(tracker) == 0
    assert tracker.signals().retreat_frequency == 0.0


def test_sample_ticks_capped_at_window():
    tracker = TelemetryTracker(window_ticks=10)
    tracker.record(EventKind.ADVANCE, tick=0)
    tracker.record(EventKind.ADVANCE, tick=50)
    assert tracker.signals().sample_ticks == 10


def test_retreat_frequency_mixed_movement():
    tracker = TelemetryTracker()
    for tick in range(3):
        tracker.record(EventKind.ADVANCE, tick=tick)
    tracker.record("retreat", tick=3)
    assert tracker.signals().retreat_frequency == pytest.approx(0.25)


def test_hoarding_without_pickups_does_not_divide_by_zero():
    tracker = TelemetryTracker()
    tracker.record(EventKind.ITEM_USED, tick=0)
    assert tracker.signals().hoarding_ratio == 0.0


def test_hoarding_ratio():
    tracker = TelemetryTracker()
    for tick in range(4):
        tracker.record(EventKind.ITEM_PICKED, tick=tick)
    tracker.record(EventKind.ITEM_USED, tick=4)
    assert tracker.signals().hoarding_ratio == pytest.approx(0.75)


def test_out_of_order_ticks_rejected():
    tracker = TelemetryTracker()
    tracker.record(EventKind.ROOM_ENTERED, tick=5)
    with pytest.raises(ValueError):
        tracker.record(EventKind.ROOM_ENTERED, tick=4)
    with pytest.raises(ValueError):
        tracker.advance(3)


def test_reset_clears_state():
    tracker = TelemetryTracker()
    tracker.record(EventKind.DAMAGE_TAKEN, tick=10, value=50)
    tracker.reset()
    assert len(tracker) == 0
    assert tracker.current_tick == 0
    tracker.record(EventKind.DAMAGE_TAKEN, tick=0, value=1)
    assert tracker.signals().sample_ticks == 1
