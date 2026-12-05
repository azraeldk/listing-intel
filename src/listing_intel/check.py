"""Deterministic diagnostics for a topology: overlaps, broken links, area closure."""

from __future__ import annotations

from typing import Any

from .topology import Topology, contact_length, overlap_area


def check(topology: Topology, tolerance: float = 1e-6, min_contact: float = 0.05) -> dict[str, Any]:
    overlaps: list[dict[str, Any]] = []
    for index, first in enumerate(topology.rooms):
        for second in topology.rooms[index + 1:]:
            area = overlap_area(first, second)
            if area > tolerance:
                overlaps.append(
                    {
                        "a": first.id,
                        "b": second.id,
                        "area_m2": round(area, 3),
                    }
                )

    broken: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for connection in topology.connections:
        first = topology.by_id(connection.from_room_id)
        second = topology.by_id(connection.to_room_id)
        if first is None or second is None:
            unknown.append(
                {
                    "from": connection.from_room_id,
                    "to": connection.to_room_id,
                }
            )
            continue
        pair = tuple(sorted((first.id, second.id)))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        contact = contact_length(first, second)
        if contact < min_contact:
            broken.append(
                {
                    "from": first.id,
                    "to": second.id,
                    "type": connection.connection_type,
                    "contact_m": round(contact, 3),
                }
            )

    outline = topology.outline_m2
    room_sum = topology.room_sum_m2
    unallocated = round(max(outline - room_sum, 0.0), 2)
    issues: list[str] = []
    warnings: list[str] = []

    if overlaps:
        issues.append(f"{len(overlaps)} overlapping room pair(s)")
    if broken:
        issues.append(f"{len(broken)} connection(s) without a shared wall")
    if unknown:
        issues.append(f"{len(unknown)} connection(s) reference unknown rooms")
    if not topology.rooms:
        issues.append("topology has no rooms")

    if outline > 0 and unallocated / outline > 0.25:
        warnings.append(f"{unallocated / outline:.0%} of the outline is not allocated to rooms")
    if room_sum > outline + 0.02:
        issues.append("room area exceeds the outline")

    return {
        "ok": not issues,
        "rooms": len(topology.rooms),
        "connections": len(topology.connections),
        "outline_m2": outline,
        "room_sum_m2": room_sum,
        "terrace_m2": topology.terrace_m2,
        "unallocated_m2": unallocated,
        "unallocated_pct": round(unallocated / outline * 100, 1) if outline else 0.0,
        "overlaps": overlaps,
        "broken_connections": broken,
        "unknown_rooms": unknown,
        "issues": issues,
        "warnings": warnings,
    }
