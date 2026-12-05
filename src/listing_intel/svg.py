"""Standalone SVG renderer for a topology.

Pure string building: no cairo, no matplotlib. The output is a single SVG file
that opens in any browser and can be embedded in a report or a README.
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from .topology import Connection, Room, Topology

SCALE = 70  # pixels per metre
PADDING = 56
HEADER = 78

FILLS = {
    "living_room": "#f6efe3",
    "bedroom": "#e8eef7",
    "kitchen": "#f3e6d8",
    "dining": "#f7f0e0",
    "bathroom": "#dfeef0",
    "hallway": "#f0f0ec",
    "closet": "#eae4f2",
    "balcony": "#e6f0e2",
    "utility": "#eeeeee",
    "den": "#eef3e8",
}
DEFAULT_FILL = "#f2f2f2"
SHORT = {
    "living_room": "Living",
    "bedroom": "Bedroom",
    "kitchen": "Kitchen",
    "dining": "Dining",
    "bathroom": "Bath",
    "hallway": "Hall",
    "closet": "Closet",
    "balcony": "Terrace",
    "utility": "Utility",
    "den": "Den",
}


def _px(value: float) -> float:
    return round(value * SCALE, 2)


def _shared_edge(first: Room, second: Room, tolerance: float = 1e-3) -> tuple[str, float, float, float]:
    """Return (orientation, fixed, start, end) of the shared wall, if any."""
    if abs(first.x2 - second.x) <= tolerance or abs(second.x2 - first.x) <= tolerance:
        fixed = first.x2 if abs(first.x2 - second.x) <= tolerance else second.x2
        start, end = max(first.y, second.y), min(first.y2, second.y2)
        if end - start > 0:
            return "v", fixed, start, end
    if abs(first.y2 - second.y) <= tolerance or abs(second.y2 - first.y) <= tolerance:
        fixed = first.y2 if abs(first.y2 - second.y) <= tolerance else second.y2
        start, end = max(first.x, second.x), min(first.x2, second.x2)
        if end - start > 0:
            return "h", fixed, start, end
    return "", 0.0, 0.0, 0.0


def _opening(connection: Connection, first: Room, second: Room) -> str:
    orientation, fixed, start, end = _shared_edge(first, second)
    if not orientation or connection.connection_type == "shared_wall_no_door":
        return ""
    span = end - start
    if span <= 0.05:
        return ""
    length = min(1.0, span * 0.55)
    center = start + span * min(max(connection.position_ratio, 0.0), 1.0)
    low = max(start + length / 2, start)
    high = min(end - length / 2, end)
    center = min(max(center, low), high)

    if orientation == "v":
        x = _px(fixed)
        y0 = _px(center - length / 2)
        height = _px(length)
        gap = f'<rect x="{x - 3.5}" y="{y0}" width="7" height="{height}" fill="#ffffff"/>'
        if connection.connection_type == "door":
            hinge_y = y0
            leaf = (
                f'<path d="M {x} {hinge_y} L {x + _px(length)} {hinge_y} '
                f'A {_px(length)} {_px(length)} 0 0 1 {x} {hinge_y + _px(length)}" '
                f'fill="none" stroke="#8a8a8a" stroke-width="1.4"/>'
            )
            return gap + leaf
        if connection.connection_type == "sliding_door":
            return gap + (
                f'<line x1="{x - 2}" y1="{y0}" x2="{x - 2}" y2="{y0 + height}" stroke="#8a8a8a" stroke-width="1.4"/>'
                f'<line x1="{x + 2}" y1="{y0 + height * 0.15}" x2="{x + 2}" y2="{y0 + height}" stroke="#8a8a8a" stroke-width="1.4"/>'
            )
        return gap
    if orientation == "h":
        y = _px(fixed)
        x0 = _px(center - length / 2)
        width = _px(length)
        gap = f'<rect x="{x0}" y="{y - 3.5}" width="{width}" height="7" fill="#ffffff"/>'
        if connection.connection_type == "door":
            hinge_x = x0
            leaf = (
                f'<path d="M {hinge_x} {y} L {hinge_x} {y + _px(length)} '
                f'A {_px(length)} {_px(length)} 0 0 1 {hinge_x + _px(length)} {y}" '
                f'fill="none" stroke="#8a8a8a" stroke-width="1.4"/>'
            )
            return gap + leaf
        if connection.connection_type == "sliding_door":
            return gap + (
                f'<line x1="{x0}" y1="{y - 2}" x2="{x0 + width}" y2="{y - 2}" stroke="#8a8a8a" stroke-width="1.4"/>'
                f'<line x1="{x0 + width * 0.15}" y1="{y + 2}" x2="{x0 + width}" y2="{y + 2}" stroke="#8a8a8a" stroke-width="1.4"/>'
            )
        return gap
    return ""


def render(
    topology: Topology,
    title: str = "",
    subtitle: str = "",
    show_areas: bool = True,
    north: bool = True,
) -> str:
    x0, y0, x1, y1 = topology.bbox(include_balcony=True)
    lx0, ly0, lx1, ly1 = topology.bbox()  # living outline, used for dimensions
    width_m = max(x1 - x0, 0.1)
    depth_m = max(y1 - y0, 0.1)
    living_w = lx1 - lx0
    living_d = ly1 - ly0

    width = _px(width_m) + PADDING * 2 + 24
    height = _px(depth_m) + PADDING * 2 + HEADER + 24

    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
            f'viewBox="0 0 {width:.0f} {height:.0f}" font-family="Inter, Segoe UI, Arial, sans-serif">'
        ),
        f'<rect width="{width:.0f}" height="{height:.0f}" fill="#ffffff"/>',
    ]

    if title:
        parts.append(
            f'<text x="{PADDING}" y="34" font-size="17" font-weight="700" fill="#1d1d1d">{escape(title)}</text>'
        )
    if subtitle:
        parts.append(
            f'<text x="{PADDING}" y="56" font-size="11" fill="#666666">{escape(subtitle)}</text>'
        )

    parts.append(
        f'<g transform="translate({PADDING - _px(x0)}, {HEADER + PADDING - _px(y0)})">'
    )

    for room in topology.rooms:
        fill = FILLS.get(room.type, DEFAULT_FILL)
        opacity = "0.55" if room.is_balcony else "1"
        parts.append(
            f'<rect x="{_px(room.x):.2f}" y="{_px(room.y):.2f}" width="{_px(room.w):.2f}" '
            f'height="{_px(room.h):.2f}" fill="{fill}" fill-opacity="{opacity}" '
            f'stroke="#2b2b2b" stroke-width="1.6"/>'
        )

    for index, room in enumerate(topology.rooms):
        label = room.label or SHORT.get(room.type, room.type.replace("_", " ").title())
        area = f"{room.area:.1f} m²" if show_areas else ""
        cx = _px(room.x + room.w / 2)
        cy = _px(room.y + room.h / 2)
        smallest = min(_px(room.w), _px(room.h))
        if smallest < 34:
            continue
        font = max(8.0, min(12.5, smallest * 0.16))
        parts.append(
            f'<text x="{cx:.2f}" y="{cy - 2:.2f}" font-size="{font:.1f}" text-anchor="middle" fill="#333333">'
            f"{escape(label)}</text>"
        )
        if area and smallest > 46:
            parts.append(
                f'<text x="{cx:.2f}" y="{cy + font + 1:.2f}" font-size="{font * 0.82:.1f}" '
                f'text-anchor="middle" fill="#777777">{escape(area)}</text>'
            )

    for connection in topology.connections:
        first = topology.by_id(connection.from_room_id)
        second = topology.by_id(connection.to_room_id)
        if first is None or second is None:
            continue
        parts.append(_opening(connection, first, second))

    # Dimensions of the living outline (terrace excluded, it is drawn separately).
    parts.append(
        f'<line x1="{_px(lx0)}" y1="{_px(ly1) + 28}" x2="{_px(lx1)}" y2="{_px(ly1) + 28}" '
        f'stroke="#999999" stroke-width="1"/>'
        f'<text x="{_px(lx0 + living_w / 2)}" y="{_px(ly1) + 45}" font-size="11" text-anchor="middle" fill="#666666">'
        f"{living_w:.2f} m</text>"
    )
    parts.append(
        f'<line x1="{_px(lx1) + 28}" y1="{_px(ly0)}" x2="{_px(lx1) + 28}" y2="{_px(ly1)}" '
        f'stroke="#999999" stroke-width="1"/>'
        f'<text x="{_px(lx1) + 42}" y="{_px(ly0 + living_d / 2)}" font-size="11" text-anchor="middle" '
        f'fill="#666666" transform="rotate(90 {_px(lx1) + 42} {_px(ly0 + living_d / 2)})">'
        f"{living_d:.2f} m</text>"
    )

    # Scale bar: 5 m, or 1 m for tiny plans.
    bar = 5.0 if width_m >= 6 else 1.0
    bar_px = _px(bar)
    bar_y = _px(y0) - 26
    parts.append(
        f'<line x1="{_px(x0)}" y1="{bar_y}" x2="{_px(x0) + bar_px}" y2="{bar_y}" stroke="#2b2b2b" stroke-width="2"/>'
        f'<line x1="{_px(x0)}" y1="{bar_y - 4}" x2="{_px(x0)}" y2="{bar_y + 4}" stroke="#2b2b2b" stroke-width="2"/>'
        f'<line x1="{_px(x0) + bar_px}" y1="{bar_y - 4}" x2="{_px(x0) + bar_px}" y2="{bar_y + 4}" stroke="#2b2b2b" stroke-width="2"/>'
        f'<text x="{_px(x0) + bar_px / 2}" y="{bar_y - 8}" font-size="10" text-anchor="middle" fill="#666666">{bar:g} m</text>'
    )

    parts.append("</g>")

    if north:
        nx, ny = width - PADDING - 10, HEADER + 6
        parts.append(
            f'<g transform="translate({nx}, {ny})">'
            f'<path d="M 0 30 L 8 0 L 16 30 L 8 24 Z" fill="#2b2b2b"/>'
            f'<text x="8" y="-6" font-size="11" text-anchor="middle" fill="#2b2b2b">N</text></g>'
        )

    parts.append("</svg>")
    return "\n".join(parts)


def save(topology: Topology, path: str | Path, **kwargs) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(topology, **kwargs), encoding="utf-8")
    return target
