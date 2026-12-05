"""Anchor plans: the plan of a known unit reused for its stack siblings.

The pilot proved this is the load-bearing idea. A blind photo-only run matched
room areas within a few percent but scored a mean shape IoU of 0.23 against the
real plan; the anchor path scored exact topology because the geometry was
transferred, not inferred.

An anchor library is a small JSON file next to the topologies it references.
Nothing here ships real MLS plans: point the file at your own copies.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .topology import Topology


@dataclass(slots=True)
class AnchorEntry:
    anchor_id: str
    tower: str
    stack: str
    unit: str
    living_area_sf: float | None = None
    terrace_sf: float | None = None
    floors: tuple[int, int] | None = None
    topology_path: str = ""
    source: str = ""
    notes: str = ""
    penthouse: bool = False

    @property
    def key(self) -> str:
        return f"{self.tower or '?'}-{self.stack}"

    def covers_floor(self, floor: int | None) -> bool:
        if floor is None or self.floors is None:
            return False
        return self.floors[0] <= floor <= self.floors[1]

    def to_dict(self) -> dict[str, Any]:
        return {
            "anchor_id": self.anchor_id,
            "tower": self.tower,
            "stack": self.stack,
            "unit": self.unit,
            "living_area_sf": self.living_area_sf,
            "terrace_sf": self.terrace_sf,
            "floors": list(self.floors) if self.floors else None,
            "topology": self.topology_path,
            "source": self.source,
            "notes": self.notes,
            "penthouse": self.penthouse,
        }


@dataclass
class AnchorMatch:
    entry: AnchorEntry
    score: float
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "anchor_id": self.entry.anchor_id,
            "unit": self.entry.unit,
            "stack": self.entry.stack,
            "tower": self.entry.tower,
            "living_area_sf": self.entry.living_area_sf,
            "score": round(self.score, 3),
            "reasons": self.reasons,
        }


class AnchorLibrary:
    def __init__(self, entries: list[AnchorEntry], root: Path | None = None) -> None:
        self.entries = list(entries)
        self.root = Path(root) if root else Path(".")

    def __len__(self) -> int:
        return len(self.entries)

    @classmethod
    def load(cls, path: str | Path) -> AnchorLibrary:
        source = Path(path)
        payload = json.loads(source.read_text(encoding="utf-8"))
        raw_entries = payload.get("units", payload if isinstance(payload, list) else [])
        entries = []
        for item in raw_entries:
            floors = item.get("floors")
            entries.append(
                AnchorEntry(
                    anchor_id=str(item.get("anchor_id") or item.get("id") or item.get("unit", "")),
                    tower=str(item.get("tower", "")),
                    stack=str(item.get("stack", "")).zfill(2),
                    unit=str(item.get("unit", "")),
                    living_area_sf=_float(item.get("living_area_sf")),
                    terrace_sf=_float(item.get("terrace_sf")),
                    floors=(int(floors[0]), int(floors[1])) if floors else None,
                    topology_path=str(item.get("topology", item.get("topology_path", ""))),
                    source=str(item.get("source", "")),
                    notes=str(item.get("notes", "")),
                    penthouse=bool(item.get("penthouse", False)),
                )
            )
        return cls(entries, root=source.parent)

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps({"version": 1, "units": [entry.to_dict() for entry in self.entries]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target

    def topology(self, entry: AnchorEntry, allow_absolute: bool = False) -> Topology:
        """Load the plan of one entry, refusing to leave the library directory.

        A relative path is resolved against the library root and must stay inside
        it; absolute paths are refused unless ``allow_absolute`` is set, because a
        crafted library file would otherwise read any file on the machine.
        """
        path = Path(entry.topology_path)
        if path.is_absolute():
            if not allow_absolute:
                raise ValueError(
                    f"anchor {entry.anchor_id!r} points at an absolute path; "
                    "pass allow_absolute=True to permit it"
                )
        else:
            root = self.root.resolve()
            path = (root / path).resolve()
            if root != path and root not in path.parents:
                raise ValueError(
                    f"anchor {entry.anchor_id!r} escapes the library directory: {entry.topology_path}"
                )
        return Topology.load(path)

    def find(
        self,
        tower: str = "",
        stack: str = "",
        area_sf: float | None = None,
        floor: int | None = None,
        penthouse: bool = False,
        min_score: float = 0.55,
    ) -> AnchorMatch | None:
        matches = [match for match in (self._score(entry, tower, stack, area_sf, floor, penthouse) for entry in self.entries) if match]
        if not matches:
            return None
        best = max(matches, key=lambda match: match.score)
        return best if best.score >= min_score else None

    def _score(
        self,
        entry: AnchorEntry,
        tower: str,
        stack: str,
        area_sf: float | None,
        floor: int | None,
        penthouse: bool,
    ) -> AnchorMatch | None:
        if not stack:
            # Without a stack there is nothing to match: crediting "same stack"
            # here would let any anchor claim any listing.
            return None
        if _stack_key(entry.stack) != _stack_key(stack):
            return None

        score = 0.40
        reasons = ["same stack"]

        if entry.penthouse == penthouse:
            score += 0.08
            reasons.append("penthouse flag matches")
        else:
            score -= 0.40
            reasons.append("penthouse flag differs")

        if tower and entry.tower:
            if tower.upper() == entry.tower.upper():
                score += 0.22
                reasons.append("same tower")
            else:
                score -= 0.10
                reasons.append("different tower")
        else:
            score += 0.11
            reasons.append("tower not stated")

        if area_sf and entry.living_area_sf:
            delta = abs(entry.living_area_sf - area_sf) / area_sf
            points = max(0.0, 0.20 * (1 - delta / 0.12))
            score += points
            reasons.append(f"area delta {delta:.1%} -> +{points:.2f}")

        if entry.covers_floor(floor):
            score += 0.10
            reasons.append(f"floor {floor} is covered by {entry.floors[0]}-{entry.floors[1]}")

        return AnchorMatch(entry=entry, score=min(score, 1.0), reasons=reasons)


def _stack_key(value: str) -> str:
    """Compare stacks without their padding: ``06``, ``6`` and ``006`` are one stack."""
    text = str(value).strip()
    return text.lstrip("0") or "0"


def _float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
