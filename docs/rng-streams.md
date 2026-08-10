# Deterministic RNG Streams

The whole simulation can be reproduced from a single integer seed. This is
what makes replays, bot-driven balance runs, and bug reports reliable.
`dungeon_director/rng.py` turns that root seed into independent, named
streams.

## Why separate streams?

If every system shared one generator, a small change in one place would
shift the random sequence for everything after it. For example, one extra
loot roll would make the next room's WFC solve come out completely
different. Named streams keep each system's randomness separate:

| Stream     | Consumer                                   |
|------------|--------------------------------------------|
| `mission`  | Graph-grammar rule selection               |
| `wfc`      | Entropy tie-breaks and tile choices        |
| `spawn`    | Director-driven encounter spawning         |
| `loot`     | Drop tables                                |
| `ai`       | Monster and bot agent decisions            |
| `narrative`| Factions, rumors and NPC grudges           |

## Derivation

Each stream seed is computed by hashing the root seed together with the
stream name. A stream can also be split into child streams, for example one
per room or one per dungeon chunk. A child seed is derived from its parent
seed plus a stable key, such as the chunk coordinates. Because of this, a
chunk that gets regenerated lazily always gets the same seed for the same
coordinates, no matter which chunks were generated before it.

## Rules for contributors

- Never use the `random` module or `numpy.random` directly inside
  simulation code. Always request a stream from the registry.
- Never iterate over a `set` or an unordered `dict` view while drawing
  random numbers. Sort the items first.
- Add a new named stream for a new system instead of borrowing an existing
  one.
- Rendering code may use non-deterministic randomness for cosmetic effects,
  but it must never feed back into the simulation.

`tests/test_rng_streams.py` checks that streams are independent and that
child derivation is stable. Please add a regression case there whenever a
new stream is introduced.
