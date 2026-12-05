from __future__ import annotations

import xml.etree.ElementTree as ET

from listing_intel.svg import render
from listing_intel.topology import Connection, Room, Topology


def topology() -> Topology:
    return Topology(
        rooms=[
            Room(id="living", type="living_room", x=0, y=0, w=5, h=4),
            Room(id="kitchen", type="kitchen", x=5, y=0, w=3, h=4),
            Room(id="terrace", type="balcony", x=0, y=-2, w=3, h=2, is_living_space=False),
        ],
        connections=[
            Connection(from_room_id="living", to_room_id="kitchen", wall="E", connection_type="door"),
            Connection(from_room_id="living", to_room_id="terrace", wall="N", connection_type="sliding_door"),
        ],
    )


def test_svg_is_valid_xml() -> None:
    svg = render(topology(), title="Unit 1206", subtitle="test")
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")


def test_svg_draws_every_room() -> None:
    svg = render(topology())
    root = ET.fromstring(svg)
    rects = [node for node in root.iter() if node.tag.endswith("rect")]
    # background + three rooms
    assert len(rects) >= 4


def test_svg_has_no_nan() -> None:
    svg = render(topology())
    assert "nan" not in svg.lower()


def test_svg_escapes_title() -> None:
    svg = render(topology(), title="A & B <test>")
    ET.fromstring(svg)
    assert "A &amp; B" in svg


def test_room_label_wins_over_the_type_name() -> None:
    topology_with_labels = Topology(
        rooms=[
            Room(id="bed_1", type="bedroom", label="Bedroom 1", x=0, y=0, w=4, h=4),
            Room(id="bed_2", type="bedroom", label="Bedroom 2", x=4, y=0, w=4, h=4),
            Room(id="bath_1", type="bathroom", label="Bath 1", x=8, y=0, w=3, h=4),
        ]
    )
    svg = render(topology_with_labels)
    assert "Bedroom 1" in svg
    assert "Bedroom 2" in svg
    assert "Bath 1" in svg


def test_room_without_label_falls_back_to_the_type() -> None:
    svg = render(topology())
    assert ">Kitchen<" in svg or "Kitchen" in svg
