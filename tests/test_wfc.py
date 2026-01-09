import random

import pytest

from dungeon_director.wfc import (
    DEFAULT_TILESET,
    DIRECTIONS,
    DOOR,
    WALL,
    RoomGenerationError,
    RoomSpec,
    TileSet,
    WaveFunction,
    WFCContradiction,
    _reachable,
    generate_room,
)


def _spec():
    return RoomSpec(width=10, height=7, doors=((0, 3), (9, 2), (4, 0)))


def test_same_seed_produces_identical_room():
    a = generate_room(_spec(), random.Random(1234))
    b = generate_room(_spec(), random.Random(1234))
    assert a == b


def test_different_seeds_usually_differ():
    rooms = {generate_room(_spec(), random.Random(seed)).rows for seed in range(8)}
    assert len(rooms) > 1


def test_perimeter_is_walls_and_doors():
    spec = _spec()
    room = generate_room(spec, random.Random(7))
    for (x, y), tile in room.cells():
        if spec.is_perimeter(x, y):
            expected = DOOR if (x, y) in spec.doors else WALL
            assert tile == expected
        else:
            assert tile != DOOR


def test_adjacency_rules_hold_everywhere():
    room = generate_room(_spec(), random.Random(99))
    for (x, y), tile in room.cells():
        for dx, dy in DIRECTIONS:
            nx, ny = x + dx, y + dy
            if 0 <= nx < room.width and 0 <= ny < room.height:
                assert DEFAULT_TILESET.compatible(tile, room.tile_at(nx, ny))


def test_all_doors_are_connected():
    spec = _spec()
    for seed in range(5):
        room = generate_room(spec, random.Random(seed))
        region = _reachable(room.rows, spec.doors[0])
        assert all(door in region for door in spec.doors)


def test_zero_bias_removes_tiles():
    bias = {"~": 0.0, "o": 0.0, "^": 0.0}
    room = generate_room(_spec(), random.Random(5), bias=bias)
    used = {tile for _, tile in room.cells()}
    assert used <= {".", WALL, DOOR}


def test_bias_rejects_unknown_tile():
    with pytest.raises(ValueError):
        generate_room(_spec(), random.Random(0), bias={"?": 2.0})


@pytest.mark.parametrize("door", [(0, 0), (3, 3), (12, 0)])
def test_invalid_door_positions_rejected(door):
    with pytest.raises(ValueError):
        RoomSpec(width=8, height=6, doors=(door,))


def test_tileset_rejects_unknown_pair():
    with pytest.raises(ValueError):
        TileSet.from_pairs({"#": 1.0}, [("#", ".")])


def test_contradiction_on_incompatible_fixed_cells():
    wave = WaveFunction(3, 1, DEFAULT_TILESET)
    with pytest.raises(WFCContradiction):
        wave.fix({(0, 0): "~", (1, 0): "^"})


def test_unsatisfiable_room_raises_after_attempts():
    sealed = TileSet.from_pairs({"#": 1.0, ".": 1.0}, [("#", "#"), (".", ".")])
    with pytest.raises(RoomGenerationError):
        generate_room(RoomSpec(6, 6), random.Random(0), tileset=sealed, attempts=3)
