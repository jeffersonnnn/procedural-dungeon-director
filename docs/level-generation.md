# Level Generation Pipeline

The dungeon is built in two layers that run in a fixed order:

1. **Mission structure** (`dungeon_director/mission.py`): a graph grammar
   produces an abstract mission graph of rooms, locks, keys and goals.
2. **Room interiors** (`dungeon_director/wfc.py`): wave function collapse
   fills each room's footprint with tiles that respect adjacency rules.

`dungeon_director/layout.py` connects the two layers. It assigns mission
nodes to grid positions, carves corridors along mission edges, and calls the
WFC solver once per room.

Keeping topology separate from tile detail means progression is checked
before any tiles are placed. A failed WFC solve can never break the
lock-and-key ordering.

## 1. Mission graphs

A mission graph is a directed graph. Each node has a *kind*:

| Kind       | Meaning                                         |
|------------|-------------------------------------------------|
| `start`    | Player entry point. There is exactly one.       |
| `goal`     | Level exit or boss room. There is exactly one.  |
| `room`     | Generic traversable space.                      |
| `key`      | Room containing a key item with a given id.     |
| `lock`     | Room gated by the key with the matching id.     |
| `secret`   | Optional branch, never on the critical path.    |

Generation starts from the axiom `start -> goal`. Rewrite rules are then
applied until a node budget is reached. Each rule has a left-hand pattern,
a right-hand replacement and a weight. Rules are picked with the `mission`
RNG stream, so a seed always yields the same graph.

The main rules are:

- **Extend**: `A -> B` becomes `A -> room -> B`.
- **Branch**: adds a dead-end side room off an existing room.
- **Lock-and-key**: `A -> B` becomes `A -> lock(k) -> B` and puts
  `key(k)` on a branch that can be reached from `A` without going
  through `lock(k)`.
- **Secret**: attaches a `secret` node that later gets bonus loot.

### Solvability guarantee

The lock-and-key rule never places a key behind its own lock. After
generation, `validate_mission` also runs a reachability sweep:

1. Start with the set of rooms reachable from `start` while treating every
   `lock` as impassable.
2. Collect every key found in that set.
3. Open the matching locks and repeat until nothing new is found.

The graph is solvable only if `goal` ends up reachable. When validation
fails, the generator discards the graph and retries with the next
sub-seed. The tests in `tests/test_mission.py` cover these retries.

## 2. Room interiors with WFC

Each room gets a rectangular footprint. Its size depends on the node kind
and on the active archetype bias (see below). The WFC solver works on a
grid of cells. Each cell starts with every tile still possible.

- **Tiles and adjacency** come from the active content pack
  (`dungeon_director/data/default.yaml`, `wfc.tiles` section). Every tile
  lists the neighbours it allows in each of the four directions, plus a
  weight.
- **Observation** collapses the cell with the lowest Shannon entropy. Ties
  are broken with the `wfc` RNG stream, so results are deterministic.
- **Propagation** removes neighbour options that are no longer compatible,
  using a work queue.
- **Contradictions** happen when a cell has no options left. The solver
  restarts the room with a new sub-seed, up to `wfc.max_attempts`. If every
  attempt fails, it falls back to a plain floor-and-wall template so that
  generation always finishes.

Door cells are pinned *before* the solve starts. The solver sees doors as
fixed constraints, which keeps every room connected to its corridors.

## 3. Director and archetype influence

The generators know nothing about the AI director. Instead, they accept a
`GenerationBias` object built from the tension model and the archetype
classifier:

| Bias field          | Effect                                            |
|---------------------|---------------------------------------------------|
| `branch_weight`     | Scales the Branch and Secret rule weights.        |
| `lock_density`      | Caps how many lock-and-key pairs can be applied.  |
| `room_scale`        | Multiplies room footprint sizes.                  |
| `tile_weight_mods`  | Per-tile WFC weight multipliers.                  |

As a rough guide:

- **Explorers** get a higher `branch_weight` and more secrets.
- **Speedrunners** get longer critical paths with fewer branches.
- **Tacticians** get larger rooms with more cover tiles.
- **Hoarders** get more lock-and-key pairs to spend resources on.

When tension is high, the director lowers `lock_density` for chunks that
have not been generated yet. This gives the player a breather without
changing anything they have already seen.

## 4. Debugging a layout

Every generation step logs the sub-seed it used. To reproduce a broken
room, re-run `layout.generate_level(seed, bias)` with the same seed and
bias, then inspect the mission graph with `MissionGraph.to_dot()` before
any interiors are solved.
