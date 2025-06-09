"""Typed configuration loading for the dungeon director engine.

Configuration is resolved in three layers, later layers winning:

1. Packaged defaults (``dungeon_director/data/default.yaml``)
2. An optional user YAML file passed to :func:`load_config`
3. Environment variables prefixed with ``DUNGEON_DIRECTOR_``
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping

DEFAULT_CONFIG_PATH = Path(__file__).parent / "data" / "default.yaml"
ENV_PREFIX = "DUNGEON_DIRECTOR_"

VALID_BACKENDS = ("curses", "pygame", "none")


class ConfigError(ValueError):
    """Raised when configuration values are missing or invalid."""


@dataclass
class SimulationConfig:
    seed: int = 1337
    tick_rate: int = 20
    headless: bool = False
    max_ticks: int = 0

    def validate(self) -> None:
        if self.tick_rate <= 0:
            raise ConfigError("simulation.tick_rate must be positive")
        if self.max_ticks < 0:
            raise ConfigError("simulation.max_ticks must be >= 0")


@dataclass
class StressWeights:
    health_delta: float = 0.5
    retreat_frequency: float = 0.3
    resource_hoarding: float = 0.2

    def normalized(self) -> "StressWeights":
        total = self.health_delta + self.retreat_frequency + self.resource_hoarding
        if total <= 0:
            raise ConfigError("director.stress_weights must sum to a positive value")
        return StressWeights(
            self.health_delta / total,
            self.retreat_frequency / total,
            self.resource_hoarding / total,
        )


@dataclass
class DirectorConfig:
    target_tension_low: float = 0.25
    target_tension_high: float = 0.85
    build_up_ticks: int = 600
    peak_hold_ticks: int = 120
    relax_ticks: int = 400
    decay_per_tick: float = 0.002
    stress_weights: StressWeights = field(default_factory=StressWeights)
    spawn_density_range: tuple[float, float] = (0.2, 1.5)
    loot_multiplier_range: tuple[float, float] = (0.5, 2.0)

    def validate(self) -> None:
        if not 0.0 <= self.target_tension_low < self.target_tension_high <= 1.0:
            raise ConfigError(
                "director tension targets must satisfy 0 <= low < high <= 1"
            )
        for name in ("build_up_ticks", "peak_hold_ticks", "relax_ticks"):
            if getattr(self, name) < 0:
                raise ConfigError(f"director.{name} must be >= 0")
        if self.decay_per_tick < 0:
            raise ConfigError("director.decay_per_tick must be >= 0")
        for name in ("spawn_density_range", "loot_multiplier_range"):
            lo, hi = getattr(self, name)
            if lo < 0 or lo > hi:
                raise ConfigError(f"director.{name} must be a non-negative [min, max] pair")
        self.stress_weights = self.stress_weights.normalized()

    @property
    def cycle_length(self) -> int:
        return self.build_up_ticks + self.peak_hold_ticks + self.relax_ticks


@dataclass
class GeneratorConfig:
    chunk_size: int = 32
    min_rooms: int = 6
    max_rooms: int = 18
    wfc_max_retries: int = 8
    lock_key_depth: int = 3
    lazy_regen_radius: int = 2

    def validate(self) -> None:
        if self.chunk_size < 8:
            raise ConfigError("generator.chunk_size must be at least 8")
        if not 1 <= self.min_rooms <= self.max_rooms:
            raise ConfigError("generator room bounds must satisfy 1 <= min <= max")
        if self.wfc_max_retries < 1:
            raise ConfigError("generator.wfc_max_retries must be >= 1")
        if self.lock_key_depth < 0:
            raise ConfigError("generator.lock_key_depth must be >= 0")
        if self.lazy_regen_radius < 1:
            raise ConfigError("generator.lazy_regen_radius must be >= 1")


@dataclass
class RenderingConfig:
    backend: str = "curses"
    tile_size: int = 16

    def validate(self) -> None:
        if self.backend not in VALID_BACKENDS:
            raise ConfigError(
                f"rendering.backend must be one of {VALID_BACKENDS}, got {self.backend!r}"
            )
        if self.tile_size <= 0:
            raise ConfigError("rendering.tile_size must be positive")


@dataclass
class EngineConfig:
    simulation: SimulationConfig = field(default_factory=SimulationConfig)
    director: DirectorConfig = field(default_factory=DirectorConfig)
    generator: GeneratorConfig = field(default_factory=GeneratorConfig)
    rendering: RenderingConfig = field(default_factory=RenderingConfig)

    def validate(self) -> "EngineConfig":
        self.simulation.validate()
        self.director.validate()
        self.generator.validate()
        self.rendering.validate()
        if self.simulation.headless:
            self.rendering.backend = "none"
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - dependency declared in pyproject
        raise ConfigError("PyYAML is required to load configuration files") from exc

    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"top-level config in {path} must be a mapping")
    return data


def _deep_merge(base: dict[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _coerce_env(raw: str) -> Any:
    lowered = raw.strip().lower()
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    for cast in (int, float):
        try:
            return cast(raw)
        except ValueError:
            continue
    return raw


def _env_overrides(environ: Mapping[str, str]) -> dict[str, Any]:
    """Translate ``DUNGEON_DIRECTOR_SECTION__KEY=value`` into nested dicts."""
    overrides: dict[str, Any] = {}
    for name, raw in environ.items():
        if not name.startswith(ENV_PREFIX):
            continue
        parts = name[len(ENV_PREFIX):].lower().split("__")
        if len(parts) < 2 or not all(parts):
            continue
        cursor = overrides
        for part in parts[:-1]:
            cursor = cursor.setdefault(part, {})
        cursor[parts[-1]] = _coerce_env(raw)
    return overrides


def _build_section(cls: type, data: Mapping[str, Any], section: str) -> Any:
    known = {f.name for f in fields(cls)}
    unknown = set(data) - known
    if unknown:
        raise ConfigError(f"unknown keys in [{section}]: {sorted(unknown)}")
    return cls(**data)


def config_from_dict(data: Mapping[str, Any]) -> EngineConfig:
    """Build and validate an :class:`EngineConfig` from a plain mapping."""
    sections = {"simulation", "director", "generator", "rendering"}
    unknown = set(data) - sections
    if unknown:
        raise ConfigError(f"unknown config sections: {sorted(unknown)}")

    director_data = dict(data.get("director", {}))
    weights = director_data.pop("stress_weights", {})
    for key in ("spawn_density_range", "loot_multiplier_range"):
        if key in director_data:
            value = director_data[key]
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise ConfigError(f"director.{key} must be a two-element list")
            director_data[key] = (float(value[0]), float(value[1]))

    director = _build_section(DirectorConfig, director_data, "director")
    director.stress_weights = _build_section(
        StressWeights, weights, "director.stress_weights"
    )

    config = EngineConfig(
        simulation=_build_section(SimulationConfig, data.get("simulation", {}), "simulation"),
        director=director,
        generator=_build_section(GeneratorConfig, data.get("generator", {}), "generator"),
        rendering=_build_section(RenderingConfig, data.get("rendering", {}), "rendering"),
    )
    return config.validate()


def load_config(
    path: str | os.PathLike[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    use_defaults: bool = True,
) -> EngineConfig:
    """Load engine configuration from defaults, an optional file, and the environment."""
    data: dict[str, Any] = _read_yaml(DEFAULT_CONFIG_PATH) if use_defaults else {}
    if path is not None:
        data = _deep_merge(data, _read_yaml(Path(path)))
    env = os.environ if environ is None else environ
    data = _deep_merge(data, _env_overrides(env))
    return config_from_dict(data)


__all__ = [
    "ConfigError",
    "DirectorConfig",
    "EngineConfig",
    "GeneratorConfig",
    "RenderingConfig",
    "SimulationConfig",
    "StressWeights",
    "config_from_dict",
    "load_config",
]
