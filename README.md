# procedural-dungeon-director

An adaptive roguelike engine where an AI director dynamically reshapes dungeons,
encounters, and narrative pacing based on real-time player behavior modeling.

> Status: early development. The simulation core, level generation, and
> player-modeling layers are in place. Chunk regeneration, the narrative layer,
> headless bots, and rendering backends are still on the roadmap.

## Goals

- **Tension-curve AI director**: tracks player stress signals (health deltas,
  retreat frequency, resource hoarding) and modulates spawn density, loot
  drops, and pacing in real time.
- **Hybrid level generation**: wave function collapse for room interiors,
  combined with graph-grammar mission structures that guarantee solvable
  lock-and-key progression.
- **Lazy regeneration**: unexplored dungeon chunks adapt to the player without
  breaking continuity of visited areas.
- **Deterministic ECS core**: archetype storage and a seedable simulation loop
  for replays and bug reproduction.
- **Player archetype classifier**: explorer, speedrunner, tactician, and
  hoarder profiles derived from behavioral telemetry.
- **Emergent narrative**: factions, rumors, and NPC grudges stitched into quests
  that react to past player actions.
- **Headless simulation**: scripted bot agents for batch balance testing and
  difficulty heatmaps.
- **Pluggable rendering and mods**: curses and pygame backends, plus
  hot-reloadable YAML content packs.

## Module overview

| Module | Responsibility |
| --- | --- |
| `dungeon_director/ecs.py` | Entity-component-system core with archetype-based storage. |
| `dungeon_director/rng.py` | Seedable RNG with independent named streams, so subsystems never perturb each other's sequences. |
| `dungeon_director/config.py` | Loads and validates configuration, starting from `data/default.yaml`. |
| `dungeon_director/telemetry.py` | Collects per-tick behavioral signals from the player. |
| `dungeon_director/archetype.py` | Classifies play style from aggregated telemetry. |
| `dungeon_director/tension.py` | Converts stress signals into a smoothed tension value. |
| `dungeon_director/director.py` | Consumes tension and archetype data to steer pacing decisions. |
| `dungeon_director/mission.py` | Graph-grammar mission generator with lock-and-key guarantees. |
| `dungeon_director/wfc.py` | Wave function collapse solver for room interiors. |
| `dungeon_director/layout.py` | Maps mission graphs onto spatial room layouts. |

See [`docs/tension-model.md`](docs/tension-model.md) for a deeper explanation
of how the director reads and reacts to player stress.

## Determinism

Every source of randomness flows through `dungeon_director.rng`. Each subsystem
requests its own named stream derived from the master seed, which means:

- the same seed always produces the same dungeon and the same director
  decisions for the same inputs;
- adding draws in one subsystem (e.g. loot) does not shift the output of
  another (e.g. room interiors).

If you add a new subsystem, request a new stream rather than reusing an
existing one. Never call the standard library `random` module directly.

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
pip install -r requirements-dev.txt
```

## Running tests

```bash
python -m pytest
```

Tests are expected to be deterministic. A flaky test is treated as a bug in
seeding, not in the test.

## Configuration

Default tuning values live in `dungeon_director/data/default.yaml`. These
include tension weights, smoothing factors, and archetype thresholds. Override
them by supplying your own YAML file; unknown keys are rejected so typos are
caught early.

## Roadmap

- [x] Deterministic RNG streams
- [x] ECS core
- [x] Telemetry and archetype classification
- [x] Mission graph grammar and WFC room interiors
- [x] Tension model
- [ ] Lazy chunk regeneration
- [ ] Narrative layer (factions, rumors, grudges)
- [ ] Headless bot simulation and heatmaps
- [ ] Curses and pygame renderers
- [ ] Hot-reloadable YAML mod packs

## License

MIT
