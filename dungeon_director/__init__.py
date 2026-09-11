"""procedural-dungeon-director: an adaptive roguelike engine.

An AI director reshapes dungeons, encounters and narrative pacing based on
real-time modelling of player behaviour. The package is organised into a
handful of focused submodules:

``ecs``
    Data-oriented entity-component-system core with archetype storage.
``rng``
    Seedable, named random streams for deterministic simulation.
``wfc`` / ``mission`` / ``layout``
    Hybrid level generation: wave function collapse for room interiors,
    graph grammars for lock-and-key mission structure, and layout glue.
``telemetry`` / ``archetype``
    Behavioural signal capture and player-style classification.
``tension`` / ``director``
    Tension-curve modelling and the director that acts on it.
``config``
    Loading and validation of YAML content packs and engine settings.

Submodules are imported lazily on first attribute access, so
``import dungeon_director`` stays cheap for headless tooling and scripts
that only need a single component.
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import TYPE_CHECKING

try:
    from importlib.metadata import PackageNotFoundError, version as _pkg_version
except ImportError:  # pragma: no cover - Python < 3.8 is unsupported anyway
    PackageNotFoundError = Exception  # type: ignore[assignment,misc]
    _pkg_version = None  # type: ignore[assignment]


def _resolve_version() -> str:
    """Return the installed distribution version, or a dev placeholder."""
    if _pkg_version is None:  # pragma: no cover
        return "0.0.0+unknown"
    try:
        return _pkg_version("procedural-dungeon-director")
    except PackageNotFoundError:
        # Running from a source checkout without an editable install.
        return "0.0.0+dev"


__version__: str = _resolve_version()

_SUBMODULES: frozenset[str] = frozenset(
    {
        "archetype",
        "config",
        "director",
        "ecs",
        "layout",
        "mission",
        "rng",
        "telemetry",
        "tension",
        "wfc",
    }
)

__all__ = ["__version__", *sorted(_SUBMODULES)]

if TYPE_CHECKING:  # pragma: no cover - static analysis only
    from . import (  # noqa: F401
        archetype,
        config,
        director,
        ecs,
        layout,
        mission,
        rng,
        telemetry,
        tension,
        wfc,
    )


def __getattr__(name: str) -> ModuleType:
    """Import known submodules on demand (PEP 562)."""
    if name in _SUBMODULES:
        module = importlib.import_module(f".{name}", __name__)
        globals()[name] = module
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _SUBMODULES)
