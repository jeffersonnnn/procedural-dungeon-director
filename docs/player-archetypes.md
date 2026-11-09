# Player Archetype Classifier

The classifier in `dungeon_director/archetype.py` estimates how the player
prefers to play, so that the director can bias content generation toward that
style without the player ever selecting a difficulty or mode.

## Archetypes

| Archetype     | Behavioral signature                                              |
|---------------|-------------------------------------------------------------------|
| `explorer`    | high ratio of tiles revealed to tiles needed, revisits dead ends  |
| `speedrunner` | low time per room, skips optional loot, short path to exit       |
| `tactician`   | frequent retreats to chokepoints, low damage taken per kill       |
| `hoarder`     | consumables picked up but rarely used, high inventory fill level  |

These are not exclusive categories. Most players are a blend, and the
classifier reports a probability for each archetype that sums to one.

## Features

The classifier works on aggregate features computed from telemetry over a
sliding window, never on individual events. This keeps it robust to one-off
anomalies like an accidental retreat or a single skipped chest. Features
include:

- exploration ratio (revealed tiles divided by tiles on the critical path)
- mean seconds spent per room
- retreat frequency per encounter
- damage taken per enemy defeated
- consumable use rate relative to pickup rate

All features are normalized to the 0 to 1 range before scoring so that no
single signal dominates because of its units.

## Scoring and smoothing

Each archetype has a weight vector over the features. The raw scores are
passed through a softmax to produce probabilities, then blended with the
previous estimate using an exponential moving average. The smoothing factor
controls how quickly the classifier changes its mind; lower values make the
estimate more stable at the cost of reacting slowly when a player changes
style mid-run.

During the first few rooms of a run there is not enough data for a confident
estimate. Until the configured warm-up window is filled, the classifier
returns a uniform distribution, and the director applies no archetype bias.

## How the director uses the estimate

Each archetype maps to an adjustment profile in the content pack. For
example, the explorer profile increases the chance of optional side rooms and
lore objects, while the speedrunner profile shortens corridors and moves
rewards onto the critical path. The director blends profiles weighted by the
probabilities, as described in [director.md](director.md).

The bias is intentionally gentle. The goal is to lean into the player's
preferences, not to remove variety, so every profile caps how far it can push
any single generation parameter.

## Testing

`tests/test_archetype.py` drives the classifier with synthetic telemetry
streams for each archetype and checks that the expected label becomes the most
probable one after the warm-up window. When adding a feature or changing
weights, add a synthetic stream that exercises it so regressions are caught
without needing a full simulation run.

## Extending

Mods can register additional archetypes by supplying a name, a feature weight
vector, and an adjustment profile in a YAML content pack. Custom archetypes
participate in the same softmax as the built-in ones, so adding a new style
slightly lowers the probability mass available to the others; keep this in
mind when tuning weights.
