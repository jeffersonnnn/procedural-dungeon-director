# The AI Director

The director is the component that turns raw player telemetry into concrete
decisions about what the dungeon does next. It lives in
`dungeon_director/director.py` and sits between three other subsystems:

- **Telemetry** (`telemetry.py`) records per-tick observations such as health
  deltas, retreats, and resource pickups.
- **Tension model** (`tension.py`) folds those observations into a smoothed
  stress estimate and compares it against a target pacing curve.
- **Archetype classifier** (`archetype.py`) estimates which play style the
  player is currently exhibiting.

The director reads from all three and emits *directives*: small, declarative
adjustments that the generators and spawners consume.

## Update loop

The director runs once per simulation tick, after systems have been updated
and before the next frame of content is generated:

```text
 tick N
   |-- ECS systems run (movement, combat, pickups)
   |-- telemetry.record(...)        # raw signals for this tick
   |-- tension.update(telemetry)    # smoothed stress + curve target
   |-- archetype.update(telemetry)  # style probabilities
   `-- director.step(...)           # produce directives for tick N+1
```

Because the director only consumes data produced earlier in the same tick, its
output is a pure function of simulation state and the seeded RNG streams. This
is what makes replays deterministic: given the same seed and the same input
log, the director produces identical directives on every run.

## Phases

The director moves between four pacing phases, borrowed from the classic
build-up / peak / relax structure:

| Phase      | Entered when                                   | Typical effect                         |
|------------|------------------------------------------------|----------------------------------------|
| `build_up` | stress is below target and rising slowly        | gradually raise spawn density           |
| `peak`     | stress crosses the configured peak threshold    | hold density, suppress healing drops    |
| `relax`    | peak has lasted long enough or health is low    | cut spawns, bias loot toward recovery   |
| `calm`     | stress has decayed back near the floor          | favor exploration rewards and narrative |

Phase transitions use hysteresis so that noisy signals near a threshold do not
cause the director to flicker between phases. Minimum dwell times for each
phase are set in the `director` section of the content pack (see
`dungeon_director/data/default.yaml`).

## Directives

A directive is a plain data record describing an adjustment, not an action.
The director never spawns an entity or edits a room directly. Instead,
downstream systems read the current directives and decide how to honor them.
The main knobs are:

- **spawn_density** - multiplier applied to encounter budgets in chunks that
  have not been generated yet.
- **loot_bias** - weights shifting drop tables between offensive items,
  recovery items, and keys or progression rewards.
- **pacing_hint** - consumed by the layout generator to prefer longer
  corridors (slower pacing) or denser room clusters (faster pacing).

Keeping directives declarative has two benefits. First, mods can override how
a directive is interpreted without touching the director itself. Second, the
headless balance runner can log directives alongside telemetry and plot them
as a timeline next to the measured stress curve.

## Interaction with lazy regeneration

Directives only ever affect content the player has not seen. Visited chunks
are frozen once they enter the player's field of view, so a sudden spike in
`spawn_density` will never cause enemies to appear in a room the player has
already cleared. The tradeoff is latency: the director's influence is felt
one or two chunks ahead of the player rather than immediately. In practice
this is desirable, since it hides the adaptation from the player.

## Archetype biasing

The archetype classifier produces a probability distribution rather than a
single label. The director blends per-archetype adjustment profiles using
those probabilities, so a player who is 60 percent explorer and 40 percent
hoarder receives a proportional mix of both profiles. See
[player-archetypes.md](player-archetypes.md) for details on the classifier.

## Tuning tips

- Start by adjusting the target tension curve in the content pack; most
  pacing complaints are curve problems, not director problems.
- If phases flicker, increase the hysteresis band before touching dwell
  times.
- Use the headless runner with a fixed seed when comparing tuning changes so
  that differences come from configuration, not randomness.

## Related documents

- [tension-model.md](tension-model.md) - how stress is estimated
- [level-generation.md](level-generation.md) - how directives shape layout
- [rng-streams.md](rng-streams.md) - why the director has its own RNG stream
