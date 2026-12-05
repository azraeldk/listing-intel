from __future__ import annotations

import pytest

from listing_intel.check import check
from listing_intel.solver import solve
from listing_intel.topology import Connection, Room, Topology


def row() -> Topology:
    return Topology(
        rooms=[
            Room(id="a", type="living_room", x=0, y=0, w=5, h=4),
            Room(id="b", type="kitchen", x=5, y=0, w=3, h=4),
            Room(id="c", type="bedroom", x=8, y=0, w=4, h=4),
        ],
        connections=[
            Connection(from_room_id="a", to_room_id="b", wall="E", connection_type="open"),
            Connection(from_room_id="b", to_room_id="c", wall="E", connection_type="door"),
        ],
    )


def test_solve_reduces_area_error() -> None:
    _solved, report = solve(row(), target_m2=48, room_targets={"a": 22, "b": 11, "c": 15})
    assert report.after_area_error_pct < report.before_area_error_pct
    assert report.after_area_error_pct < 6.0


def test_solve_keeps_outline() -> None:
    solved, _ = solve(row(), target_m2=48)
    assert solved.outline_m2 == pytest.approx(48, abs=0.5)


def test_solve_keeps_connections() -> None:
    solved, _ = solve(row(), target_m2=48, room_targets={"a": 22, "b": 11, "c": 15})
    assert check(solved)["broken_connections"] == []


def test_solve_has_no_overlaps() -> None:
    solved, _ = solve(row(), target_m2=48, room_targets={"a": 22, "b": 11, "c": 15})
    assert check(solved)["overlaps"] == []


def test_solve_is_deterministic() -> None:
    first, _ = solve(row(), target_m2=48, room_targets={"a": 22, "b": 11, "c": 15})
    second, _ = solve(row(), target_m2=48, room_targets={"a": 22, "b": 11, "c": 15})
    assert [round(room.w, 6) for room in first.rooms] == [round(room.w, 6) for room in second.rooms]


def test_solve_keeps_terrace_area() -> None:
    topology = row()
    topology.rooms.append(Room(id="t", type="balcony", x=0, y=-2, w=5, h=2, is_living_space=False))
    topology.connections.append(
        Connection(from_room_id="a", to_room_id="t", wall="N", connection_type="sliding_door")
    )
    solved, _ = solve(topology, target_m2=48, room_targets={"a": 20, "b": 13, "c": 15})
    terrace = solved.by_id("t")
    assert terrace is not None
    assert terrace.area == pytest.approx(10, abs=0.6)


def test_single_room_is_a_noop() -> None:
    topology = Topology(rooms=[Room(id="a", type="living_room", x=0, y=0, w=4, h=4)])
    solved, report = solve(topology, target_m2=25)
    assert solved.outline_m2 == pytest.approx(25, abs=0.1)
    assert report.accepted_moves == 0


def test_invalid_scale_raises() -> None:
    with pytest.raises(ValueError):
        Topology(rooms=[Room(id="a", type="living_room", x=0, y=0, w=0, h=0)]).scaled_to(10)
