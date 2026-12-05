"""Constraint projection for rectangular floor plans, standard library only.

The pilot could not depend on ``scipy.optimize``: heavy numeric stacks pull a
compiled toolchain into an otherwise stdlib-only package. So this module
implements the same idea in a deterministic, dependency-free way:

* rooms stay axis-aligned rectangles on a shared coordinate grid;
* a *uniform* scale first fixes the gross living area exactly;
* coordinate descent then moves internal walls to hit per-room area targets,
  rejecting any move that creates an overlap, collapses a room, or destroys a
  declared connection.

No randomness, no linear algebra, bounded work: ``O(passes * walls * steps * rooms^2)``.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field

from .topology import Connection, Room, Topology


@dataclass
class SolveReport:
    target_m2: float
    before_area_error_pct: float
    after_area_error_pct: float
    gross_before_m2: float
    gross_after_m2: float
    iterations: int
    accepted_moves: int
    feasible: bool = True
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "target_m2": round(self.target_m2, 2),
            "before_area_error_pct": round(self.before_area_error_pct, 2),
            "after_area_error_pct": round(self.after_area_error_pct, 2),
            "gross_before_m2": round(self.gross_before_m2, 2),
            "gross_after_m2": round(self.gross_after_m2, 2),
            "iterations": self.iterations,
            "accepted_moves": self.accepted_moves,
            "feasible": self.feasible,
            "notes": self.notes,
        }


@dataclass
class _Grid:
    xs: list[float]
    ys: list[float]
    cells: list[tuple[int, int, int, int]]
    room_ids: list[str]

    @classmethod
    def build(cls, rooms: list[Room]) -> _Grid:
        xs = _merge(sorted([r.x for r in rooms] + [r.x2 for r in rooms]))
        ys = _merge(sorted([r.y for r in rooms] + [r.y2 for r in rooms]))
        cells = [
            (
                _locate(xs, room.x),
                _locate(xs, room.x2),
                _locate(ys, room.y),
                _locate(ys, room.y2),
            )
            for room in rooms
        ]
        return cls(xs=xs, ys=ys, cells=cells, room_ids=[room.id for room in rooms])

    def rect(self, index: int) -> tuple[float, float, float, float]:
        i0, i1, j0, j1 = self.cells[index]
        return self.xs[i0], self.ys[j0], self.xs[i1], self.ys[j1]

    def areas(self) -> list[float]:
        return [
            max(self.xs[i1] - self.xs[i0], 0.0) * max(self.ys[j1] - self.ys[j0], 0.0)
            for i0, i1, j0, j1 in self.cells
        ]


def _merge(values: list[float], tolerance: float = 1e-3) -> list[float]:
    merged: list[float] = []
    for value in values:
        if not merged or abs(value - merged[-1]) > tolerance:
            merged.append(value)
    return merged


def _locate(values: list[float], target: float) -> int:
    index = bisect_left(values, target - 1e-6)
    if index >= len(values):
        return len(values) - 1
    return index


def _contact(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    if abs(ax1 - bx0) <= 1e-6 or abs(bx1 - ax0) <= 1e-6:
        return max(min(ay1, by1) - max(ay0, by0), 0.0)
    if abs(ay1 - by0) <= 1e-6 or abs(by1 - ay0) <= 1e-6:
        return max(min(ax1, bx1) - max(ax0, bx0), 0.0)
    return 0.0


def _overlaps(rects: list[tuple[float, float, float, float]]) -> float:
    total = 0.0
    for index, first in enumerate(rects):
        for second in rects[index + 1:]:
            width = min(first[2], second[2]) - max(first[0], second[0])
            height = min(first[3], second[3]) - max(first[1], second[1])
            if width > 1e-6 and height > 1e-6:
                total += width * height
    return total


def solve(
    topology: Topology,
    target_m2: float | None = None,
    room_targets: dict[str, float] | None = None,
    max_passes: int = 12,
    min_side: float = 0.55,
    min_contact: float = 0.35,
    gross_weight: float = 4.0,
) -> tuple[Topology, SolveReport]:
    """Fit ``topology`` to ``target_m2`` and optional per-room targets.

    ``target_m2`` is the living outline (terrace excluded). When it is given the
    topology is uniformly scaled first, so the gross area matches exactly and
    only the internal distribution is left to the descent.
    """
    working = topology.normalized()
    notes: list[str] = []
    if not room_targets:
        notes.append("no per-room targets: only the uniform scale is applied")
    if target_m2 and working.outline_m2 > 0:
        working = working.scaled_to(target_m2)

    rooms = working.rooms
    if len(rooms) < 2:
        report = SolveReport(
            target_m2=target_m2 or working.outline_m2,
            before_area_error_pct=0.0,
            after_area_error_pct=0.0,
            gross_before_m2=working.outline_m2,
            gross_after_m2=working.outline_m2,
            iterations=0,
            accepted_moves=0,
            notes=["single-room topology: nothing to project"],
        )
        return working, report

    grid = _Grid.build(rooms)
    balconies = [index for index, room in enumerate(rooms) if room.is_balcony]
    living = [index for index, room in enumerate(rooms) if not room.is_balcony and room.is_living_space]
    if not living:
        living = [index for index in range(len(rooms)) if index not in balconies]

    baseline = {index: grid.areas()[index] for index in living + balconies}
    targets = {
        index: float((room_targets or {}).get(rooms[index].id, baseline[index]))
        for index in living + balconies
    }
    error_indices = list(targets)
    weights = {index: (4.0 if index in balconies else 1.0) for index in error_indices}

    before_error = _area_error(grid.areas(), targets, error_indices, weights)

    initial_rects = [grid.rect(index) for index in range(len(rooms))]
    overlap_budget = _overlaps(initial_rects) + 1e-9
    smallest = min(
        min(grid.xs[i1] - grid.xs[i0], grid.ys[j1] - grid.ys[j0])
        for i0, i1, j0, j1 in grid.cells
    )
    limit_side = min(min_side, max(smallest * 0.9, 0.2))

    required_contact: dict[tuple[str, str], float] = {}
    id_index = {room.id: index for index, room in enumerate(rooms)}
    for connection in working.connections:
        first, second = id_index.get(connection.from_room_id), id_index.get(connection.to_room_id)
        if first is None or second is None:
            continue
        observed = _contact(initial_rects[first], initial_rects[second])
        if observed > 1e-6:
            required_contact[(connection.from_room_id, connection.to_room_id)] = min(observed, min_contact)

    gross_target = sum(targets[index] for index in living)

    def feasible() -> bool:
        rects = [grid.rect(index) for index in range(len(rooms))]
        for rect in rects:
            if rect[2] - rect[0] < limit_side - 1e-9 or rect[3] - rect[1] < limit_side - 1e-9:
                return False
        if _overlaps(rects) > overlap_budget + 1e-6:
            return False
        for (first_id, second_id), needed in required_contact.items():
            if _contact(rects[id_index[first_id]], rects[id_index[second_id]]) < needed - 1e-6:
                return False
        return True

    def objective() -> float:
        areas = grid.areas()
        value = _area_error(areas, targets, error_indices, weights)
        gross = sum(areas[index] for index in living)
        if gross_target > 0:
            value += gross_weight * ((gross - gross_target) / gross_target) ** 2
        return value

    if not feasible():
        notes.append("input topology already violates a constraint; descent runs with that budget")
        overlap_budget = _overlaps([grid.rect(i) for i in range(len(rooms))])

    best = objective()
    moves = 0
    iterations = 0

    for _ in range(max_passes):
        iterations += 1
        improved = False
        for axis in (0, 1):
            coords = grid.xs if axis == 0 else grid.ys
            for k in range(1, len(coords) - 1):
                current = coords[k]
                low = coords[k - 1] + limit_side
                high = coords[k + 1] - limit_side
                if high - low < 1e-3:
                    continue
                best_position = current
                for step in range(1, 10):
                    candidate = low + (high - low) * step / 10
                    if abs(candidate - current) < 1e-4:
                        continue
                    coords[k] = candidate
                    if not feasible():
                        continue
                    value = objective()
                    if value < best - 1e-9:
                        best = value
                        best_position = candidate
                        improved = True
                coords[k] = best_position
                if abs(best_position - current) > 1e-4:
                    moves += 1
        if not improved:
            break

    after_error = _area_error(grid.areas(), targets, error_indices, weights)
    solved_rooms = [
        Room(
            id=room.id,
            type=room.type,
            x=grid.xs[grid.cells[index][0]],
            y=grid.ys[grid.cells[index][2]],
            w=grid.xs[grid.cells[index][1]] - grid.xs[grid.cells[index][0]],
            h=grid.ys[grid.cells[index][3]] - grid.ys[grid.cells[index][2]],
            label=room.label,
            is_living_space=room.is_living_space,
            confidence=room.confidence,
            source_photo_indices=list(room.source_photo_indices),
            note=room.note,
        )
        for index, room in enumerate(rooms)
    ]
    connections = [
        Connection(
            from_room_id=c.from_room_id,
            to_room_id=c.to_room_id,
            wall=c.wall,
            connection_type=c.connection_type,
            position_ratio=c.position_ratio,
        )
        for c in working.connections
    ]
    result = Topology(rooms=solved_rooms, connections=connections, meta=dict(working.meta))
    result.meta["solver"] = {
        "target_m2": round(gross_target, 2),
        "before_area_error_pct": round(before_error, 2),
        "after_area_error_pct": round(after_error, 2),
    }

    report = SolveReport(
        target_m2=gross_target,
        before_area_error_pct=before_error,
        after_area_error_pct=after_error,
        gross_before_m2=working.outline_m2,
        gross_after_m2=result.outline_m2,
        iterations=iterations,
        accepted_moves=moves,
        feasible=feasible(),
        notes=notes,
    )
    return result, report


def _area_error(
    areas: list[float],
    targets: dict[int, float],
    indices: list[int],
    weights: dict[int, float] | None = None,
) -> float:
    """Weighted RMS relative error over targeted rooms, in percent."""
    considered = [index for index in indices if targets.get(index, 0.0) > 0]
    if not considered:
        return 0.0
    weights = weights or {}
    total = 0.0
    weight_sum = 0.0
    for index in considered:
        weight = weights.get(index, 1.0)
        target = targets[index]
        total += weight * ((areas[index] - target) / target) ** 2
        weight_sum += weight
    return math.sqrt(total / weight_sum) * 100.0
