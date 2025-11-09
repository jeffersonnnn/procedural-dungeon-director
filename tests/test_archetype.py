import math

import pytest

from dungeon_director.archetype import (
    ARCHETYPE_ORDER,
    Archetype,
    ArchetypeClassifier,
    BehaviorFeatures,
    blend_bias,
    score_features,
    softmax,
)

EXPLORER = BehaviorFeatures(
    exploration_ratio=0.95,
    pace=0.2,
    retreat_rate=0.2,
    hoard_ratio=0.3,
    engagement_rate=0.5,
    damage_efficiency=0.5,
)
SPEEDRUNNER = BehaviorFeatures(
    exploration_ratio=0.2,
    pace=0.95,
    retreat_rate=0.1,
    hoard_ratio=0.1,
    engagement_rate=0.2,
    damage_efficiency=0.5,
)
TACTICIAN = BehaviorFeatures(
    exploration_ratio=0.5,
    pace=0.5,
    retreat_rate=0.7,
    hoard_ratio=0.5,
    engagement_rate=0.8,
    damage_efficiency=0.95,
)
HOARDER = BehaviorFeatures(
    exploration_ratio=0.6,
    pace=0.4,
    retreat_rate=0.6,
    hoard_ratio=0.95,
    engagement_rate=0.2,
    damage_efficiency=0.4,
)


@pytest.mark.parametrize(
    "features, expected",
    [
        (EXPLORER, Archetype.EXPLORER),
        (SPEEDRUNNER, Archetype.SPEEDRUNNER),
        (TACTICIAN, Archetype.TACTICIAN),
        (HOARDER, Archetype.HOARDER),
    ],
)
def test_profiles_classify_as_expected(features, expected):
    clf = ArchetypeClassifier(min_samples=1)
    estimate = clf.update(features)
    assert estimate.dominant is expected
    assert estimate.confidence > 0.0


def test_softmax_is_normalized():
    probs = softmax(score_features(EXPLORER))
    assert math.isclose(sum(probs.values()), 1.0)
    assert set(probs) == set(ARCHETYPE_ORDER)


def test_neutral_features_produce_uniform_distribution():
    probs = softmax(score_features(BehaviorFeatures()))
    for p in probs.values():
        assert math.isclose(p, 0.25)


def test_dominant_withheld_until_min_samples():
    clf = ArchetypeClassifier(min_samples=3)
    assert clf.update(EXPLORER).dominant is None
    assert clf.update(EXPLORER).dominant is None
    assert clf.update(EXPLORER).dominant is Archetype.EXPLORER


def test_single_outlier_does_not_flip_label():
    clf = ArchetypeClassifier(min_samples=3)
    for _ in range(5):
        clf.update(EXPLORER)
    estimate = clf.update(SPEEDRUNNER)
    assert estimate.dominant is Archetype.EXPLORER


def test_sustained_shift_flips_label():
    clf = ArchetypeClassifier(min_samples=3)
    for _ in range(5):
        clf.update(EXPLORER)
    for _ in range(10):
        estimate = clf.update(SPEEDRUNNER)
    assert estimate.dominant is Archetype.SPEEDRUNNER


def test_classification_is_deterministic():
    sequence = [EXPLORER, HOARDER, TACTICIAN, SPEEDRUNNER, HOARDER]
    a, b = ArchetypeClassifier(), ArchetypeClassifier()
    for features in sequence:
        ea, eb = a.update(features), b.update(features)
    assert ea == eb


def test_from_mapping_ignores_unknown_and_clamps():
    features = BehaviorFeatures.from_mapping(
        {"exploration_ratio": 1.7, "pace": -0.3, "bogus": 9.0}
    )
    assert features.exploration_ratio == 1.0
    assert features.pace == 0.0
    assert features.hoard_ratio == 0.5


def test_blend_bias_zero_strength_is_neutral():
    probs = {a: 0.25 for a in ARCHETYPE_ORDER}
    knobs = blend_bias(probs, strength=0.0)
    assert knobs
    assert all(math.isclose(v, 1.0) for v in knobs.values())


def test_explorer_bias_favors_secrets():
    clf = ArchetypeClassifier(min_samples=1)
    for _ in range(4):
        estimate = clf.update(EXPLORER)
    knobs = estimate.bias(strength=1.0)
    assert knobs["secret_density"] > 1.0
    assert knobs["shortcut_chance"] < 1.0


def test_reset_clears_state():
    clf = ArchetypeClassifier(min_samples=1)
    clf.update(HOARDER)
    clf.reset()
    assert clf.dominant is None
    assert clf.samples == 0
    assert all(math.isclose(p, 0.25) for p in clf.probabilities.values())


def test_invalid_parameters_rejected():
    with pytest.raises(ValueError):
        ArchetypeClassifier(smoothing=0.0)
    with pytest.raises(ValueError):
        ArchetypeClassifier(temperature=0.0)
    with pytest.raises(ValueError):
        ArchetypeClassifier(min_samples=0)
