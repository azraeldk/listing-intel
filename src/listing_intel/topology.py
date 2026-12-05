"""Floor-plan topology: rooms as axis-aligned rectangles plus typed connections.

The JSON shape is the one used by the pilot, so existing artefacts load
unchanged:

.. code-block:: json

    {
      "rooms": [{"id": "living_1", "type": "living_room", "x": 0, "y": 0,
                 "w": 5.6, "h": 5.2, "area_m2": 29.1}],
      "connections": [{"from_room_id": "living_1", "to_room_id": "kitchen_1",
                       "wall_on_from_room": "E", "connection_type": "open",
                       "position_ratio": 0.5}]
    }
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOM_TYPES = (
    "living_room",
    "bedroom",
    "kitchen",
    "dining",
    "bathroom",
    "hallway",
    "closet",
    "balcony",
    "utility",
    "den",
)
CONNECTION_TYPES = ("door", "open", "sliding_door", "shared_wall_no_door")
WALLS = ("N", "S", "E", "W")


@dataclass(slots=True)
class Room:
    id: str
    type: str
    x: float
    y: float
    w: float
    h: float
    label: str = ""
    is_living_space: bool = True
    confidence: float = 1.0
    source_photo_indices: list[int] = field(default_factory=list)
    note: str = ""

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def area(self) -> float:
        return round(self.w * self.h, 3)

    @property
    def is_balcony(self) -> bool:
        return self.type == "balcony"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "label": self.label or self.id,
            "is_living_space": self.is_living_space and not self.is_balcony,
            "x": round(self.x, 3),
            "y": round(self.y, 3),
            "w": round(self.w, 3),
            "h": round(self.h, 3),
            "area_m2": self.area,
            "confidence": self.confidence,
            "source_photo_indices": list(self.source_photo_indices),
            "note": self.note,
        }


@dataclass(slots=True)
class Connection:
    from_room_id: str
    to_room_id: str
    wall: str = ""
    connection_type: str = "door"
    position_ratio: float = 0.5

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_room_id": self.from_room_id,
            "to_room_id": self.to_room_id,
            "wall_on_from_room": self.wall,
            "connection_type": self.connection_type,
            "position_ratio": round(self.position_ratio, 3),
        }


@dataclass
class Topology:
    rooms: list[Room] = field(default_factory=list)
    connections: list[Connection] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    # ----- queries ------------------------------------------------------

    def by_id(self, room_id: str) -> Room | None:
        return next((room for room in self.rooms if room.id == room_id), None)

    @property
    def living_rooms(self) -> list[Room]:
        return [room for room in self.rooms if not room.is_balcony and room.is_living_space]

    def bbox(self, include_balcony: bool = False) -> tuple[float, float, float, float]:
        rooms = [r for r in self.rooms if include_balcony or not r.is_balcony]
        if not rooms:
            return (0.0, 0.0, 0.0, 0.0)
        return (
            min(r.x for r in rooms),
            min(r.y for r in rooms),
            max(r.x2 for r in rooms),
            max(r.y2 for r in rooms),
        )

    @property
    def width_m(self) -> float:
        x0, _, x1, _ = self.bbox()
        return x1 - x0

    @property
    def depth_m(self) -> float:
        _, y0, _, y1 = self.bbox()
        return y1 - y0

    @property
    def outline_m2(self) -> float:
        return round(self.width_m * self.depth_m, 4)

    @property
    def room_sum_m2(self) -> float:
        return round(sum(room.area for room in self.living_rooms), 2)

    @property
    def terrace_m2(self) -> float:
        return round(sum(room.area for room in self.rooms if room.is_balcony), 2)

    def adjacency(self) -> list[tuple[str, str, float]]:
        """All touching pairs with their contact length in metres."""
        pairs: list[tuple[str, str, float]] = []
        for index, first in enumerate(self.rooms):
            for second in self.rooms[index + 1:]:
                contact = contact_length(first, second)
                if contact > 0:
                    pairs.append((first.id, second.id, round(contact, 3)))
        return pairs

    # ----- geometry -----------------------------------------------------

    def scaled_to(self, target_m2: float) -> Topology:
        """Uniform scale so the living outline equals ``target_m2``."""
        current = self.outline_m2
        if current <= 0 or target_m2 <= 0:
            raise ValueError("cannot scale a topology with zero area")
        factor = math.sqrt(target_m2 / current)
        rooms = [
            Room(
                id=room.id,
                type=room.type,
                x=room.x * factor,
                y=room.y * factor,
                w=room.w * factor,
                h=room.h * factor,
                label=room.label,
                is_living_space=room.is_living_space,
                confidence=room.confidence,
                source_photo_indices=list(room.source_photo_indices),
                note=room.note,
            )
            for room in self.rooms
        ]
        meta = dict(self.meta)
        meta["scale_factor"] = round(factor, 4)
        connections = [
            Connection(
                from_room_id=c.from_room_id,
                to_room_id=c.to_room_id,
                wall=c.wall,
                connection_type=c.connection_type,
                position_ratio=c.position_ratio,
            )
            for c in self.connections
        ]
        return Topology(rooms=rooms, connections=connections, meta=meta)

    def normalized(self) -> Topology:
        x0, y0, _, _ = self.bbox(include_balcony=True)
        rooms = []
        for room in self.rooms:
            rooms.append(
                Room(
                    id=room.id,
                    type=room.type,
                    x=room.x - x0,
                    y=room.y - y0,
                    w=room.w,
                    h=room.h,
                    label=room.label,
                    is_living_space=room.is_living_space,
                    confidence=room.confidence,
                    source_photo_indices=list(room.source_photo_indices),
                    note=room.note,
                )
            )
        return Topology(rooms=rooms, connections=list(self.connections), meta=dict(self.meta))

    # ----- (de)serialization -------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        living_sum = self.room_sum_m2
        outline = self.outline_m2
        areas = dict(self.meta.get("areas", {}))
        areas.setdefault("gross_outline_m2", outline)
        areas.setdefault("room_sum_m2", living_sum)
        areas["unallocated_m2"] = round(max(outline - living_sum, 0.0), 2)
        areas["unallocated_pct"] = round(areas["unallocated_m2"] / outline * 100, 1) if outline else 0.0
        if self.terrace_m2:
            areas["terrace_m2"] = round(self.terrace_m2, 2)
        payload = {
            "rooms": [room.to_dict() for room in self.rooms],
            "connections": [connection.to_dict() for connection in self.connections],
            "areas": areas,
        }
        for key, value in self.meta.items():
            payload.setdefault(key, value)
        payload["areas"] = areas
        payload["width_m"] = round(self.width_m, 2)
        payload["depth_m"] = round(self.depth_m, 2)
        return payload

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Topology:
        meta = {key: value for key, value in data.items() if key not in {"rooms", "connections", "areas"}}
        meta["areas"] = dict(data.get("areas", {}))
        rooms = [
            Room(
                id=str(item["id"]),
                type=str(item.get("type", "room")),
                x=float(item.get("x", 0.0)),
                y=float(item.get("y", 0.0)),
                w=float(item.get("w", 0.0)),
                h=float(item.get("h", 0.0)),
                label=str(item.get("label", "")),
                is_living_space=bool(item.get("is_living_space", True)),
                confidence=float(item.get("confidence", 1.0)),
                source_photo_indices=[int(value) for value in item.get("source_photo_indices", [])],
                note=str(item.get("note", "")),
            )
            for item in data.get("rooms", [])
        ]
        connections = [
            Connection(
                from_room_id=str(item["from_room_id"]),
                to_room_id=str(item["to_room_id"]),
                wall=str(item.get("wall_on_from_room", item.get("wall", ""))),
                connection_type=str(item.get("connection_type", "door")),
                position_ratio=float(item.get("position_ratio", 0.5)),
            )
            for item in data.get("connections", [])
        ]
        return cls(rooms=rooms, connections=connections, meta=meta)

    @classmethod
    def load(cls, path: str | Path) -> Topology:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def contact_length(first: Room, second: Room, tolerance: float = 1e-4) -> float:
    """Length of the shared edge between two axis-aligned rectangles."""
    vertical = (
        abs(first.x2 - second.x) <= tolerance or abs(second.x2 - first.x) <= tolerance
    )
    if vertical:
        overlap = min(first.y2, second.y2) - max(first.y, second.y)
        return max(overlap, 0.0)
    horizontal = (
        abs(first.y2 - second.y) <= tolerance or abs(second.y2 - first.y) <= tolerance
    )
    if horizontal:
        overlap = min(first.x2, second.x2) - max(first.x, second.x)
        return max(overlap, 0.0)
    return 0.0


def overlap_area(first: Room, second: Room) -> float:
    width = min(first.x2, second.x2) - max(first.x, second.x)
    height = min(first.y2, second.y2) - max(first.y, second.y)
    if width <= 0 or height <= 0:
        return 0.0
    return width * height
