from __future__ import annotations

import json
from pathlib import Path

import pytest

from listing_intel.anchor import AnchorLibrary
from listing_intel.models import Address, Listing
from listing_intel.planner import NoAnchorError, build_plan
from listing_intel.topology import Connection, Room, Topology


@pytest.fixture()
def library(tmp_path: Path) -> AnchorLibrary:
    topology = Topology(
        rooms=[
            Room(id="living", type="living_room", x=0, y=0, w=6, h=5),
            Room(id="bed", type="bedroom", x=6, y=0, w=4, h=5),
        ],
        connections=[Connection(from_room_id="living", to_room_id="bed", wall="E")],
    )
    topology.save(tmp_path / "plan.json")
    payload = {
        "version": 1,
        "units": [
            {
                "anchor_id": "north-06-0806",
                "tower": "North",
                "stack": "06",
                "unit": "0806",
                "living_area_sf": 1245,
                "terrace_sf": 155,
                "floors": [6, 19],
                "topology": "plan.json",
            },
            {
                "anchor_id": "south-14-1204",
                "tower": "South",
                "stack": "14",
                "unit": "1204",
                "living_area_sf": 900,
                "topology": "plan.json",
            },
        ],
    }
    (tmp_path / "anchors.json").write_text(json.dumps(payload), encoding="utf-8")
    return AnchorLibrary.load(tmp_path / "anchors.json")


def test_load_and_len(library: AnchorLibrary) -> None:
    assert len(library) == 2


def test_find_same_stack(library: AnchorLibrary) -> None:
    match = library.find(tower="North", stack="06", area_sf=1245, floor=10)
    assert match is not None
    assert match.entry.unit == "0806"
    assert match.score > 0.9


def test_find_rejects_other_stack(library: AnchorLibrary) -> None:
    assert library.find(tower="North", stack="07", area_sf=1245) is None


def test_area_mismatch_lowers_score(library: AnchorLibrary) -> None:
    close = library.find(tower="North", stack="06", area_sf=1245)
    far = library.find(tower="North", stack="06", area_sf=2600)
    assert close is not None and far is not None
    assert close.score > far.score


def test_floor_outside_range_not_credited(library: AnchorLibrary) -> None:
    inside = library.find(tower="North", stack="06", area_sf=1245, floor=10)
    outside = library.find(tower="North", stack="06", area_sf=1245, floor=40)
    assert inside is not None and outside is not None
    assert inside.score > outside.score


def test_build_plan_uses_anchor(library: AnchorLibrary) -> None:
    listing = Listing(
        unit="1206",
        address=Address(street_number="7600", street_name="Bayline Dr", unit="1206"),
        building_name="Bayline Tower North",
        living_area_sf=1245,
    )
    result = build_plan(listing, library)
    assert result.anchor is not None
    assert result.anchor.entry.unit == "0806"
    assert result.topology.outline_m2 == pytest.approx(115.7, abs=1.0)
    assert result.checks["ok"]


def test_build_plan_raises_without_anchor(library: AnchorLibrary) -> None:
    listing = Listing(unit="1407", living_area_sf=1000)
    with pytest.raises(NoAnchorError):
        build_plan(listing, library)


def test_empty_stack_matches_nothing(library: AnchorLibrary) -> None:
    # With no stack in the listing there is no evidence of a shared floor plan.
    assert library.find(tower="North", stack="", area_sf=1245) is None
    assert library.find(stack="") is None


def test_stack_comparison_ignores_padding(tmp_path: Path) -> None:
    topology = Topology(rooms=[Room(id="living", type="living_room", x=0, y=0, w=6, h=5)])
    topology.save(tmp_path / "plan.json")
    payload = {
        "version": 1,
        "units": [
            {"anchor_id": "a", "tower": "North", "stack": "06", "topology": "plan.json"}
        ],
    }
    (tmp_path / "anchors.json").write_text(json.dumps(payload), encoding="utf-8")
    library = AnchorLibrary.load(tmp_path / "anchors.json")
    assert library.find(tower="North", stack="6") is not None
    assert library.find(tower="North", stack="006") is not None


def test_topology_path_cannot_escape_the_library(tmp_path: Path) -> None:
    payload = {
        "version": 1,
        "units": [{"anchor_id": "evil", "stack": "06", "topology": "../outside.json"}],
    }
    (tmp_path / "anchors.json").write_text(json.dumps(payload), encoding="utf-8")
    library = AnchorLibrary.load(tmp_path / "anchors.json")
    with pytest.raises(ValueError, match="escapes the library directory"):
        library.topology(library.entries[0])


def test_absolute_topology_path_needs_an_explicit_opt_in(tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere" / "plan.json"
    outside.parent.mkdir()
    Topology(rooms=[Room(id="living", type="living_room", x=0, y=0, w=6, h=5)]).save(outside)
    payload = {
        "version": 1,
        "units": [{"anchor_id": "abs", "stack": "06", "topology": str(outside)}],
    }
    (tmp_path / "anchors.json").write_text(json.dumps(payload), encoding="utf-8")
    library = AnchorLibrary.load(tmp_path / "anchors.json")
    with pytest.raises(ValueError, match="absolute path"):
        library.topology(library.entries[0])
    loaded = library.topology(library.entries[0], allow_absolute=True)
    assert loaded.rooms[0].id == "living"
