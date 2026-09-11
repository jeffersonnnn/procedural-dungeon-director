"""Smoke tests for the package root."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

import dungeon_director


def test_version_is_non_empty_string() -> None:
    assert isinstance(dungeon_director.__version__, str)
    assert dungeon_director.__version__


def test_all_lists_version_and_submodules() -> None:
    assert "__version__" in dungeon_director.__all__
    for name in ("ecs", "rng", "tension", "director", "wfc", "mission"):
        assert name in dungeon_director.__all__


@pytest.mark.parametrize("name", ["rng", "tension", "wfc", "mission", "telemetry"])
def test_submodules_resolve_lazily(name: str) -> None:
    module = getattr(dungeon_director, name)
    assert module is sys.modules[f"dungeon_director.{name}"]
    # Second access hits the cached global rather than re-importing.
    assert getattr(dungeon_director, name) is module


def test_unknown_attribute_raises() -> None:
    with pytest.raises(AttributeError, match="no attribute 'not_a_module'"):
        dungeon_director.not_a_module  # noqa: B018


def test_dir_includes_lazy_submodules() -> None:
    listing = dir(dungeon_director)
    assert "archetype" in listing
    assert "__version__" in listing


def test_reload_is_idempotent() -> None:
    reloaded = importlib.reload(dungeon_director)
    assert reloaded.__version__ == dungeon_director.__version__


def test_py_typed_marker_present() -> None:
    package_dir = Path(dungeon_director.__file__).parent
    assert (package_dir / "py.typed").is_file()
