"""Anchor -> plan pipeline.

This is the part the pilot validated: find the plan of a sibling unit on the
same stack, scale it to the target living area, then let the solver redistribute
rooms while keeping every connection on a shared wall.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .anchor import AnchorLibrary, AnchorMatch
from .check import check
from .models import Listing
from .solver import SolveReport, solve
from .topology import Topology
from .units import infer_tower, parse_unit

NO_ANCHOR_HINT = (
    "no anchor plan for this unit. Add one to the library (same tower + stack), "
    "or accept a lower-scoring anchor explicitly with --min-score."
)


class NoAnchorError(LookupError):
    def __init__(self, message: str, candidates: list[AnchorMatch] | None = None) -> None:
        super().__init__(message)
        self.candidates = candidates or []


@dataclass
class PlanResult:
    topology: Topology
    anchor: AnchorMatch | None
    solve: SolveReport | None
    checks: dict[str, Any]
    target_m2: float
    unit: str = ""
    tower: str = ""
    stack: str = ""
    penthouse: bool = False
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "tower": self.tower,
            "stack": self.stack,
            "penthouse": self.penthouse,
            "target_m2": round(self.target_m2, 2),
            "anchor": self.anchor.to_dict() if self.anchor else None,
            "solver": self.solve.to_dict() if self.solve else None,
            "checks": self.checks,
            "notes": self.notes,
            "topology": self.topology.to_dict(),
        }


def build_plan(
    listing: Listing,
    library: AnchorLibrary,
    target_m2: float | None = None,
    room_targets: dict[str, float] | None = None,
    min_score: float = 0.55,
) -> PlanResult:
    info = parse_unit(listing.unit_number)
    tower = info.tower or infer_tower(listing.building_name, listing.subdivision)
    area_sf = listing.living_area_sqft

    match = library.find(
        tower=tower,
        stack=info.stack,
        area_sf=area_sf,
        floor=info.floor,
        penthouse=info.penthouse,
        min_score=min_score,
    )
    if match is None:
        relaxed = library.find(
            tower=tower,
            stack=info.stack,
            area_sf=area_sf,
            floor=info.floor,
            penthouse=info.penthouse,
            min_score=0.0,
        )
        raise NoAnchorError(NO_ANCHOR_HINT, [relaxed] if relaxed else [])

    anchor_topology = library.topology(match.entry).normalized()
    target = target_m2 or listing.living_area_m2 or anchor_topology.outline_m2
    solved, report = solve(anchor_topology, target_m2=target, room_targets=room_targets)
    checks = check(solved)

    notes: list[str] = []
    if match.entry.living_area_sf and area_sf:
        delta = (area_sf - match.entry.living_area_sf) / match.entry.living_area_sf
        if abs(delta) >= 0.03:
            notes.append(
                f"anchor is {match.entry.living_area_sf:.0f} SF, target is {area_sf:.0f} SF "
                f"({delta:+.1%}); room proportions were scaled, topology was not re-inferred"
            )
    if not checks["ok"]:
        notes.extend(checks["issues"])

    return PlanResult(
        topology=solved,
        anchor=match,
        solve=report,
        checks=checks,
        target_m2=target,
        unit=listing.unit_number,
        tower=tower,
        stack=info.stack,
        penthouse=info.penthouse,
        notes=notes,
    )
