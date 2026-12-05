from __future__ import annotations

import json

import pytest

from listing_intel.topology import Connection, Room, Topology, contact_length, overlap_area


def sample() -> Topology:
    return Topology(
        rooms=[
            Room(id="living", type="living_room", x=0, y=0, w=5, h=4),
            Room(id="kitchen", type="kitchen", x=5, y=0, w=3, h=4),
            Room(id="terrace", type="balcony", x=0, y=-2, w=3, h=2, is_living_space=False),
        ],
        connections=[
            Connection(from_room_id="living", to_room_id="kitchen", wall="E", connection_type="open"),
            Connection(from_room_id="living", to_room_id="terrace", wall="N", connection_type="sliding_door"),
        ],
    )


def test_contact_length_vertical() -> None:
    topology = sample()
    living, kitchen = topology.by_id("living"), topology.by_id("kitchen")
    assert contact_length(living, kitchen) == 4


def test_contact_length_zero_when_apart() -> None:
    first = Room(id="a", type="bedroom", x=0, y=0, w=2, h=2)
    second = Room(id="b", type="bedroom", x=3, y=0, w=2, h=2)
    assert contact_length(first, second) == 0


def test_overlap_area() -> None:
    first = Room(id="a", type="bedroom", x=0, y=0, w=3, h=3)
    second = Room(id="b", type="bedroom", x=2, y=2, w=3, h=3)
    assert overlap_area(first, second) == pytest.approx(1.0)


def test_bbox_excludes_terrace() -> None:
    topology = sample()
    assert topology.width_m == 8
    assert topology.depth_m == 4
    assert topology.outline_m2 == 32


def test_room_sum_and_terrace() -> None:
    topology = sample()
    assert topology.room_sum_m2 == 32
    assert topology.terrace_m2 == 6


def test_scaled_to_hits_target() -> None:
    topology = sample().scaled_to(40)
    assert topology.outline_m2 == pytest.approx(40, abs=0.01)
    assert topology.rooms[0].w == pytest.approx(5 * (40 / 32) ** 0.5)


def test_roundtrip_preserves_geometry() -> None:
    original = sample()
    restored = Topology.from_dict(json.loads(json.dumps(original.to_dict())))
    assert restored.outline_m2 == pytest.approx(original.outline_m2)
    assert [room.id for room in restored.rooms] == ["living", "kitchen", "terrace"]
    assert restored.connections[0].connection_type == "open"


def test_to_dict_reports_unallocated() -> None:
    topology = Topology(
        rooms=[
            Room(id="a", type="bedroom", x=0, y=0, w=4, h=4),
            Room(id="b", type="bedroom", x=4, y=0, w=4, h=4),
        ]
    )
    areas = topology.to_dict()["areas"]
    assert areas.get("gross_outline_m2", areas.get("outline_m2")) == 32
    assert areas["unallocated_m2"] == 0
