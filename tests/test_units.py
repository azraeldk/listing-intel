from __future__ import annotations

from listing_intel.models import Address, Listing
from listing_intel.units import group_units, infer_tower, parse_unit


def test_parse_four_digit_unit() -> None:
    info = parse_unit("1206")
    assert info.floor == 12
    assert info.stack == "06"
    assert info.parsed


def test_parse_leading_zero_unit() -> None:
    info = parse_unit("0806")
    assert info.floor == 8
    assert info.stack == "06"


def test_parse_penthouse() -> None:
    info = parse_unit("PH2008")
    assert info.penthouse
    assert info.floor == 20
    assert info.stack == "08"


def test_parse_tower_prefix_and_suffix() -> None:
    assert parse_unit("A-1206").tower == "A"
    assert parse_unit("A-1206").stack == "06"
    assert parse_unit("1206A").stack == "06A"


def test_garbage_is_not_parsed_but_kept_as_key() -> None:
    info = parse_unit("LOBBY")
    assert not info.parsed
    assert info.stack == "LOBBY"


def test_single_digit_stack() -> None:
    info = parse_unit("1205", stack_digits=1)
    assert info.floor == 120
    assert info.stack == "5"


def test_infer_tower() -> None:
    assert infer_tower("BAYLINE EAST TOWER") == "East"
    assert infer_tower("", "WEST RESIDENCES") == "West"
    assert infer_tower("Tower B") == "B"
    assert infer_tower("") == ""


def test_group_units_splits_area_variants() -> None:
    listings = [
        Listing(unit="0806", living_area_sf=1245, photos=[]),
        Listing(unit="1506", living_area_sf=1380, photos=[]),
        Listing(unit="0907", living_area_sf=1245, photos=[]),
    ]
    groups = group_units(listings)
    keys = {(group.stack, round(group.living_area_sf or 0)) for group in groups}
    assert ("06", 1245) in keys
    assert ("06", 1380) in keys
    assert ("07", 1245) in keys


def test_group_units_uses_building_tower() -> None:
    listing = Listing(
        unit="1206",
        building_name="Bayline West Tower",
        address=Address(city="Bayline"),
    )
    groups = group_units([listing])
    assert groups[0].tower == "West"
