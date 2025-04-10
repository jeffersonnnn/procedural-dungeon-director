# procedural-dungeon-director

An adaptive roguelike engine where an AI director reshapes dungeons, encounters, and narrative pacing as you play. It models player behavior in real time. Instead of a fixed difficulty curve, each run is steered toward a target engagement curve of build-up, peak, and relief.

## Status

This is an early scaffold. It currently includes:

- `dungeon_director.ecs`: a data-oriented entity-component-system with archetype storage and a deterministic, seedable simulation loop. It can produce state hashes for replays.
- `dungeon_director.director`: a tension-curve AI director. It turns player stress signals into spawn density, loot, and pacing decisions.

Planned modules:

- Hybrid WFC and graph-grammar level generator
- Lazy chunk regeneration
- Player archetype classifier
- Emergent narrative layer
- Headless bot simulation with heatmaps
- curses and pygame renderers
- Hot-reloadable YAML mod packs

## Installation

```bash
git clone https://github.com/your-org/procedural-dungeon-director.git
cd procedural-dungeon-director
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .            # core install
pip install -e ".[pygame]"  # optional tile renderer backend
```

Requires Python 3.10+.

## Usage

Run the headless director demo. It simulates a scripted player reacting to the director:

```bash
python -m dungeon_director.director --seed 42 --ticks 300
```

Use the ECS in your own code:

```python
from dataclasses import dataclass
from dungeon_director.ecs import World

@dataclass
class Position:
    x: int
    y: int

@dataclass
class Velocity:
    dx: int
    dy: int

world = World(seed=1234)
world.spawn(Position(0, 0), Velocity(1, 0))

def movement(w: World, dt: float) -> None:
    for _, pos, vel in w.query(Position, Velocity):
        pos.x += vel.dx
        pos.y += vel.dy

world.add_system(movement)
world.run(100)
print(world.tick, world.state_hash())  # identical for identical seeds and inputs
```

Drive the director from your game loop:

```python
from dungeon_director.director import TensionDirector, StressSignals

director = TensionDirector()
decision = director.observe(StressSignals(health_delta=0.12, retreated=True,
                                          resources_held=6, resources_used=0,
                                          enemies_engaged=3))
print(decision.phase, decision.spawn_density, decision.loot_multiplier)
```

## Running tests

```bash
pytest
```

## License

MIT
