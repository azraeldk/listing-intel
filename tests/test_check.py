from __future__ import annotations

from listing_intel.check import check
from listing_intel.topology import Connection, Room, Topology


def test_clean_topology_is_ok() -> None:
    topology = Topology(
        rooms=[
            Room(id="a", type="living_room", x=0, y=0, w=4, h=4),
            Room(id="b", type="kitchen", x=4, y=0, w=2, h=4),
        ],
        connections=[Connection(from_room_id="a", to_room_id="b", wall="E", connection_type="open")],
    )
    report = check(topology)
    assert report["ok"]
    assert report["overlaps"] == []
    assert report["broken_connections"] == []


def test_overlap_is_reported() -> None:
    topology = Topology(
        rooms=[
            Room(id="a", type="living_room", x=0, y=0, w=4, h=4),
            Room(id="b", type="kitchen", x=3, y=0, w=2, h=4),
        ]
    )
    report = check(topology)
    assert not report["ok"]
    assert report["overlaps"][0]["area_m2"] == 4


def test_broken_connection_is_reported() -> None:
    topology = Topology(
        rooms=[
            Room(id="a", type="living_room", x=0, y=0, w=4, h=4),
            Room(id="b", type="kitchen", x=10, y=0, w=2, h=4),
        ],
        connections=[Connection(from_room_id="a", to_room_id="b", wall="E", connection_type="door")],
    )
    report = check(topology)
    assert not report["ok"]
    assert report["broken_connections"][0]["contact_m"] == 0


def test_unknown_room_is_reported() -> None:
    topology = Topology(
        rooms=[Room(id="a", type="living_room", x=0, y=0, w=4, h=4)],
        connections=[Connection(from_room_id="a", to_room_id="ghost", wall="E")],
    )
    report = check(topology)
    assert report["unknown_rooms"]


def test_unallocated_warning() -> None:
    topology = Topology(
        rooms=[
            Room(id="a", type="living_room", x=0, y=0, w=2, h=2),
            Room(id="b", type="bedroom", x=8, y=8, w=2, h=2),
        ]
    )
    report = check(topology)
    assert report["warnings"]
