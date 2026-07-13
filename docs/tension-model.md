# Tension model

The director's core job is to keep the player inside a target band of
engagement: stressed enough to feel challenged, but not so stressed that they
quit. This document explains how stress is measured and how the director
responds.

## Signals

Telemetry produces a set of raw per-tick signals. The tension model currently
consumes three of them:

- **Health delta**: recent damage taken, normalized by maximum health. Sudden
  large drops weigh more than slow attrition.
- **Retreat frequency**: how often the player moves away from nearby hostiles
  within a sliding window. Frequent retreats indicate the player feels
  outmatched.
- **Resource hoarding**: the ratio of consumables held to consumables used.
  A player sitting on many potions while taking damage is anxious about the
  future, which is itself a stress signal.

Each signal is clamped to `[0, 1]` before weighting so that a single extreme
value cannot dominate the result.

## Combining signals

The instantaneous stress value is a weighted sum of the normalized signals.
Weights are configured in `data/default.yaml` and should sum to 1.0.

Raw stress is noisy, so it is passed through an exponential moving average to
produce the **tension** value the director actually reads. The smoothing factor
trades responsiveness for stability:

- a high factor reacts quickly but can cause pacing to oscillate;
- a low factor feels steadier but may lag behind a sudden ambush.

## Pacing phases

The director interprets tension relative to a target curve rather than as an
absolute value. Play alternates between phases:

1. **Build-up**: tension is allowed to rise; spawn density increases gradually.
2. **Peak**: tension is at or above the upper threshold; the director stops
   adding pressure and holds briefly.
3. **Relax**: spawns are suppressed and loot drops become more generous until
   tension falls below the lower threshold.

This mirrors the familiar build/peak/relax rhythm from adaptive-director games
and prevents relentless difficulty escalation.

## Interaction with archetypes

The archetype classifier biases how the director spends its budget, not how
tension is measured:

- **Explorers** receive more optional side rooms during relax phases.
- **Speedrunners** get shorter relax phases, since long lulls feel like
  padding to them.
- **Tacticians** see fewer but stronger encounters at the same tension level.
- **Hoarders** have their hoarding weight slightly reduced, so their normal
  play style is not misread as panic.

## Determinism

The tension model itself is purely functional over its inputs. Any randomness
in the director's response (which enemy type to spawn, which loot table to
roll) is drawn from the director's dedicated RNG stream, so replays with the
same seed and input log reproduce identical pacing decisions.

## Tuning tips

- Change one weight at a time and rerun the test suite; tension tests assert
  monotonic behavior that is easy to break with extreme weights.
- If pacing feels twitchy, lower the smoothing factor before touching the
  phase thresholds.
- Keep the gap between the upper and lower thresholds wide enough to avoid
  rapid phase flapping.
